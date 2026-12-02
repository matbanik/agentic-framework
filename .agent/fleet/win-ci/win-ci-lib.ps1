# win-ci-lib.ps1 - shared functions of the Windows CI slot kit (dot-source only).
# Runs under Windows PowerShell 5.1 and PowerShell 7. It defines functions and changes nothing.
# Test seams (environment): WINCI_NOW (fixed UTC clock), WINCI_LOCK_SECONDS (lock wait),
# WINCI_TASK_STATES (a file of "<task path> <state>" lines in place of the Task Scheduler).

$WinCiTimeFormat = "yyyy-MM-dd'T'HH:mm:ss'Z'"
$WinCiNameRe = '^[a-z0-9-]{1,64}$'

function Get-WinCiNow {
    $text = $env:WINCI_NOW
    if ($text) {
        $styles = [Globalization.DateTimeStyles]::AssumeUniversal -bor [Globalization.DateTimeStyles]::AdjustToUniversal
        return [datetime]::ParseExact($text, $WinCiTimeFormat, [Globalization.CultureInfo]::InvariantCulture, $styles)
    }
    return [datetime]::UtcNow
}

function Format-WinCiTime {
    param([datetime]$Time)
    return $Time.ToUniversalTime().ToString($WinCiTimeFormat, [Globalization.CultureInfo]::InvariantCulture)
}

function ConvertFrom-WinCiTime {
    # Returns the UTC time of an ISO text, or $null when the text is not one.
    param([string]$Text)
    $styles = [Globalization.DateTimeStyles]::AssumeUniversal -bor [Globalization.DateTimeStyles]::AdjustToUniversal
    $value = [datetime]::MinValue
    $ok = [datetime]::TryParseExact($Text, $WinCiTimeFormat, [Globalization.CultureInfo]::InvariantCulture, $styles, [ref]$value)
    if ($ok) { return $value }
    return $null
}

function Get-WinCiLockSeconds {
    $value = 30.0
    $text = $env:WINCI_LOCK_SECONDS
    if ($text) {
        $parsed = 0.0
        if ([double]::TryParse($text, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$parsed) -and $parsed -gt 0) {
            $value = $parsed
        }
    }
    return $value
}

function Open-WinCiMutex {
    param([string]$Name)
    try {
        return New-Object System.Threading.Mutex($false, $Name)
    } catch {
        return [System.Threading.Mutex]::OpenExisting($Name)
    }
}

function Test-WinCiAbandoned {
    param($ErrorRecord)
    $e = $ErrorRecord.Exception
    while ($e) {
        if ($e -is [System.Threading.AbandonedMutexException]) { return $true }
        $e = $e.InnerException
    }
    return $false
}

function Enter-WinCiStateLock {
    # Waits for the named mutex. Returns the owned mutex, or $null after the wait runs out.
    # An abandoned mutex (its owner died) counts as taken.
    param([string]$Name, [double]$Seconds)
    $mutex = Open-WinCiMutex -Name $Name
    $owned = $false
    try {
        $owned = $mutex.WaitOne([TimeSpan]::FromSeconds($Seconds))
    } catch {
        if (Test-WinCiAbandoned $_) { $owned = $true } else { $mutex.Dispose(); throw }
    }
    if (-not $owned) {
        $mutex.Dispose()
        return $null
    }
    return $mutex
}

function Exit-WinCiStateLock {
    param($Mutex)
    if ($null -eq $Mutex) { return }
    try { $Mutex.ReleaseMutex() } catch { $null = $_ }
    $Mutex.Dispose()
}

function Get-WinCiTaskState {
    # Returns the state of a scheduled task ("Ready", "Running", "Disabled", ...) or "Absent".
    param([string]$Path)
    if ($env:WINCI_TASK_STATES) {
        $state = 'Absent'
        if (Test-Path -LiteralPath $env:WINCI_TASK_STATES) {
            foreach ($line in @(Get-Content -LiteralPath $env:WINCI_TASK_STATES)) {
                $parts = @(([string]$line).Trim() -split '\s+')
                if ($parts.Count -eq 2 -and $parts[0] -eq $Path) { $state = $parts[1] }
            }
        }
        return $state
    }
    $cut = $Path.LastIndexOf('\')
    $taskPath = $Path.Substring(0, $cut + 1)
    $taskName = $Path.Substring($cut + 1)
    $task = Get-ScheduledTask -TaskPath $taskPath -TaskName $taskName -ErrorAction SilentlyContinue
    if ($null -eq $task) { return 'Absent' }
    return [string]$task.State
}

function Read-WinCiLines {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return @() }
    $result = @()
    foreach ($line in @(Get-Content -LiteralPath $Path)) {
        $text = ([string]$line).Trim()
        if ($text) { $result += $text }
    }
    return $result
}

function Write-WinCiLines {
    # Replaces a state file in one step (ASCII, LF). No lines removes the file.
    param([string]$Path, [string[]]$Lines)
    $kept = @($Lines | Where-Object { $_ })
    if ($kept.Count -eq 0) {
        if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Force }
        return
    }
    $tmp = $Path + '.part'
    [IO.File]::WriteAllText($tmp, (($kept -join "`n") + "`n"), [Text.Encoding]::ASCII)
    if (Test-Path -LiteralPath $Path) {
        [IO.File]::Replace($tmp, $Path, [NullString]::Value)
    } else {
        [IO.File]::Move($tmp, $Path)
    }
}

function Get-WinCiPauseLines {
    # Returns the unexpired "<owner> <expiry>" lines of pause.txt.
    param([string]$Root, [datetime]$Now)
    $result = @()
    foreach ($line in @(Read-WinCiLines (Join-Path $Root 'pause.txt'))) {
        $parts = @($line -split '\s+')
        if ($parts.Count -ne 2) { continue }
        $until = ConvertFrom-WinCiTime $parts[1]
        if ($null -ne $until -and $until -gt $Now) { $result += ($parts[0] + ' ' + $parts[1]) }
    }
    return $result
}

function Test-WinCiYield {
    # True while a task of yield-tasks.txt runs.
    param([string]$Root)
    foreach ($task in @(Read-WinCiLines (Join-Path $Root 'yield-tasks.txt'))) {
        if ((Get-WinCiTaskState $task) -eq 'Running') { return $true }
    }
    return $false
}

function Get-WinCiRunnerProcesses {
    # Returns the processes named *<Kind>.exe that run from a file under <Root>\runner\.
    param([string]$Root, [string]$Kind)
    $prefix = (Join-Path $Root 'runner') + '\'
    $found = @(Get-CimInstance -ClassName Win32_Process -Filter "Name LIKE '%$Kind.exe'" -ErrorAction SilentlyContinue)
    return @($found | Where-Object { $_.ExecutablePath -and ([string]$_.ExecutablePath).StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) })
}

function Get-WinCiJitFiles {
    param([string]$Root)
    $dir = Join-Path $Root 'jit'
    if (-not (Test-Path -LiteralPath $dir)) { return @() }
    return @(Get-ChildItem -LiteralPath $dir -File | Where-Object { $_.Extension -eq '.jit' } | Sort-Object Name)
}

function Test-WinCiBusy {
    # True while a runner starts (starting.txt) or a runner process runs.
    param([string]$Root)
    if (Test-Path -LiteralPath (Join-Path $Root 'starting.txt')) { return $true }
    if (@(Get-WinCiRunnerProcesses -Root $Root -Kind 'Listener').Count -gt 0) { return $true }
    if (@(Get-WinCiRunnerProcesses -Root $Root -Kind 'Worker').Count -gt 0) { return $true }
    return $false
}

function Get-WinCiNeed {
    # Returns one token: slot_down, busy, paused, yield, pending or need.
    param([string]$Root, [string]$SlotTask, [datetime]$Now)
    $slot = Get-WinCiTaskState $SlotTask
    if ($slot -eq 'Absent' -or $slot -eq 'Disabled') { return 'slot_down' }
    if (Test-WinCiBusy -Root $Root) { return 'busy' }
    if (@(Get-WinCiPauseLines -Root $Root -Now $Now).Count -gt 0) { return 'paused' }
    if (Test-WinCiYield -Root $Root) { return 'yield' }
    if (@(Get-WinCiJitFiles -Root $Root).Count -gt 0) { return 'pending' }
    return 'need'
}

function Get-WinCiSetupRefusal {
    # Returns the first refusal token for a setup state, or '' when setup may run.
    param([hashtable]$State)
    if (-not $State.IsAdmin) { return 'not_admin' }
    if (-not $State.ConsoleUser) { return 'no_console_user' }
    if (-not $State.ConsoleIsAdmin) { return 'console_not_admin' }
    if ($State.SlotExists) { return 'slot_exists' }
    if (-not $State.RunnerShaOk) { return 'runner_sha_bad' }
    if (-not $State.PwshPath) { return 'pwsh_missing' }
    if (-not $State.GitPath) { return 'git_missing' }
    if ($State.LongPaths -ne 1) { return 'longpaths_off' }
    if ($State.SacState -eq 1 -or $State.SacState -eq 2) { return 'sac_on' }
    return ''
}

function Test-WinCiRunnerZip {
    param([string]$Path, [string]$Sha)
    if (-not $Path -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    $hash = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
    return [string]::Equals($hash, $Sha, [StringComparison]::OrdinalIgnoreCase)
}

function Write-WinCiRunnerEnv {
    # Writes the runner .env file: one KEY=value line per variable, CRLF, ASCII. Each item is
    # in parentheses, because the comma binds tighter than + and would join the items into
    # one line.
    param([string]$Path, [string]$Cache)
    if (-not $Path -or -not $Cache) { throw 'runner_env_args' }
    $envLines = @(
        ('RUNNER_TOOL_CACHE=' + (Join-Path $Cache 'toolcache')),
        ('DOTNET_INSTALL_DIR=' + (Join-Path $Cache 'dotnet')),
        ('PLAYWRIGHT_BROWSERS_PATH=' + (Join-Path $Cache 'ms-playwright'))
    )
    if ($envLines.Count -ne 3) { throw 'runner_env_lines' }
    [IO.File]::WriteAllText($Path, (($envLines -join "`r`n") + "`r`n"), [Text.Encoding]::ASCII)
}

function Get-WinCiPythonVersion {
    # Returns "<major>.<minor>.<micro>" of one python.exe, else ''. Windows PowerShell 5.1 strips
    # the double quotes inside a native argument, so the code has none. A native stderr line or a
    # failed run gives '' and never throws, whatever ErrorActionPreference the caller set.
    param([string]$Python)
    if (-not $Python -or -not (Test-Path -LiteralPath $Python -PathType Leaf)) { return '' }
    $ErrorActionPreference = 'Continue'
    try {
        $out = @(& $Python -c 'import sys; print(*sys.version_info[:3], sep=chr(46))' 2>$null)
    } catch {
        return ''
    }
    if ($LASTEXITCODE -ne 0 -or $out.Count -eq 0) { return '' }
    $text = ([string]$out[-1]).Trim()
    if ($text -notmatch '^\d+\.\d+\.\d+$') { return '' }
    return $text
}

function Get-WinCiRegistryValue {
    param([string]$Key, [string]$Name)
    try {
        $item = Get-ItemProperty -LiteralPath $Key -Name $Name -ErrorAction Stop
        return $item.$Name
    } catch {
        return $null
    }
}

function Test-WinCiLocalAdmin {
    # True when the account is a direct member of the local Administrators group (S-1-5-32-544).
    param([string]$User)
    try {
        $sid = (New-Object Security.Principal.NTAccount($User)).Translate([Security.Principal.SecurityIdentifier]).Value
        $adminSid = New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')
        $groupName = $adminSid.Translate([Security.Principal.NTAccount]).Value.Split('\')[-1]
        $group = [ADSI]("WinNT://" + $env:COMPUTERNAME + "/" + $groupName + ",group")
        foreach ($member in @($group.Invoke('Members'))) {
            $bytes = $member.GetType().InvokeMember('objectSid', 'GetProperty', $null, $member, $null)
            $memberSid = (New-Object Security.Principal.SecurityIdentifier($bytes, 0)).Value
            if ($memberSid -eq $sid) { return $true }
        }
    } catch {
        return $false
    }
    return $false
}

function Get-WinCiSetupState {
    # Reads the machine state that Get-WinCiSetupRefusal checks. It changes nothing.
    param([string]$Root, [string]$RunnerZip, [string]$Sha, [string]$SlotTask)
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    $console = ''
    $system = Get-CimInstance -ClassName Win32_ComputerSystem -ErrorAction SilentlyContinue
    if ($null -ne $system -and $system.UserName) { $console = [string]$system.UserName }
    $consoleAdmin = $false
    if ($console) { $consoleAdmin = Test-WinCiLocalAdmin -User $console }
    $pwsh = Join-Path $env:ProgramFiles 'PowerShell\7\pwsh.exe'
    if (-not (Test-Path -LiteralPath $pwsh)) { $pwsh = '' }
    $git = Join-Path $env:ProgramFiles 'Git\bin\bash.exe'
    if (-not (Test-Path -LiteralPath $git)) { $git = '' }
    $longPaths = Get-WinCiRegistryValue 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' 'LongPathsEnabled'
    $sac = Get-WinCiRegistryValue 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' 'VerifiedAndReputablePolicyState'
    if ($null -eq $sac) { $sac = 0 }
    return @{
        IsAdmin        = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
        ConsoleUser    = $console
        ConsoleIsAdmin = $consoleAdmin
        SlotExists     = ((Get-WinCiTaskState $SlotTask) -ne 'Absent') -or (Test-Path -LiteralPath $Root)
        RunnerShaOk    = (Test-WinCiRunnerZip -Path $RunnerZip -Sha $Sha)
        PwshPath       = $pwsh
        GitPath        = $git
        LongPaths      = $longPaths
        SacState       = $sac
    }
}
