# win-ci-slot.ps1 - the one runner slot of a member: runs each pending just-in-time configuration.
# Usage: win-ci-slot.ps1 [-Once] [-CheckOnly] [-MutexName n] [-StateMutexName n]
# The machine mutex allows one slot process per machine (a second one exits 4 with
# machine_slot_running). Under the state lock the slot checks pause.txt and yield-tasks.txt,
# writes starting.txt, deletes the .jit file and starts the runner; the configuration reaches the
# runner only through its environment, never through argv or a log.
# Test seams (environment): WINCI_SLOT_POLL (idle poll seconds), WINCI_SLOT_HOLD (seconds the slot
# holds the state lock after it deletes the .jit file and before the start).
param(
    [string]$MutexName = 'Global\win-ci-machine',
    [string]$StateMutexName = 'Global\win-ci-state',
    [switch]$CheckOnly,
    [switch]$Once
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'win-ci-lib.ps1')

$Root = Split-Path -Parent $PSScriptRoot
$Template = Join-Path $Root 'runner\template'
$Job = Join-Path $Root 'runner\job'
$LogDir = Join-Path $Root 'log'
$StartingFile = Join-Path $Root 'starting.txt'
$RunningFile = Join-Path $Root 'running.txt'

function Write-SlotLog {
    param([string]$Text)
    if (-not (Test-Path -LiteralPath $LogDir)) { $null = New-Item -ItemType Directory -Path $LogDir }
    $stamp = Format-WinCiTime ([datetime]::UtcNow)
    [IO.File]::AppendAllText((Join-Path $LogDir 'slot.log'), ($stamp + ' ' + $Text + "`n"), [Text.Encoding]::ASCII)
}

function Get-SeamSeconds {
    param([string]$Name, [double]$Default)
    $text = [Environment]::GetEnvironmentVariable($Name)
    $parsed = 0.0
    if ($text -and [double]::TryParse($text, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$parsed) -and $parsed -ge 0) {
        return $parsed
    }
    return $Default
}

function Get-IdleReason {
    if (@(Get-WinCiPauseLines -Root $Root -Now (Get-WinCiNow)).Count -gt 0) { return 'paused' }
    if (Test-WinCiYield -Root $Root) { return 'yield' }
    if (@(Get-WinCiJitFiles -Root $Root).Count -eq 0) { return 'no_jit' }
    return ''
}

function Stop-JobLeftovers {
    $prefix = $Job + '\'
    foreach ($proc in @(Get-CimInstance -ClassName Win32_Process -ErrorAction SilentlyContinue)) {
        $path = [string]$proc.ExecutablePath
        if ($path -and $path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
            Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
        }
    }
}

function Start-SlotRunner {
    # Under the state lock: check again, mark the start, consume the .jit file, start the runner.
    # Returns @(<process>, <name>) or @($null, <idle reason or failure token>).
    $reason = Get-IdleReason
    if ($reason) { return @($null, $reason) }
    $file = @(Get-WinCiJitFiles -Root $Root)[0]
    $name = $file.BaseName
    Write-WinCiLines -Path $StartingFile -Lines @($name)
    $config = ([IO.File]::ReadAllText($file.FullName)).Trim()
    Remove-Item -LiteralPath $file.FullName -Force
    $hold = Get-SeamSeconds 'WINCI_SLOT_HOLD' 0
    if ($hold -gt 0) { Start-Sleep -Milliseconds ([int]($hold * 1000)) }
    $env:ACTIONS_RUNNER_INPUT_JITCONFIG = $config
    try {
        $proc = Start-Process -FilePath $env:ComSpec -ArgumentList '/d', '/c', ('"' + (Join-Path $Job 'run.cmd') + '"') -WorkingDirectory $Job `
            -NoNewWindow -PassThru -RedirectStandardOutput (Join-Path $LogDir 'runner.out') `
            -RedirectStandardError (Join-Path $LogDir 'runner.err')
        $null = $proc.Handle
    } catch {
        Remove-Item -LiteralPath $StartingFile -Force -ErrorAction SilentlyContinue
        return @($null, 'start_fail')
    } finally {
        Remove-Item -LiteralPath Env:ACTIONS_RUNNER_INPUT_JITCONFIG -ErrorAction SilentlyContinue
        $config = $null
    }
    return @($proc, $name)
}

function Invoke-Job {
    # Runs one job. Returns the runner exit code, or $null when the slot is idle.
    param([ref]$Reason)
    $null = & robocopy.exe $Template $Job /MIR /R:1 /W:1 /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -ge 8) { $Reason.Value = 'copy_fail'; return $null }
    $lock = Enter-WinCiStateLock -Name $StateMutexName -Seconds (Get-WinCiLockSeconds)
    if ($null -eq $lock) { $Reason.Value = 'state_lock_timeout'; return $null }
    try {
        $started = Start-SlotRunner
    } finally {
        Exit-WinCiStateLock $lock
    }
    $proc = $started[0]
    $name = [string]$started[1]
    if ($null -eq $proc) { $Reason.Value = $name; return $null }
    Write-SlotLog ('job_start ' + $name + ' pid=' + $proc.Id)
    $deadline = [datetime]::UtcNow.AddSeconds(60)
    while (-not $proc.HasExited -and [datetime]::UtcNow -lt $deadline) {
        if (@(Get-WinCiRunnerProcesses -Root $Root -Kind 'Listener').Count -gt 0) { break }
        Start-Sleep -Milliseconds 200
    }
    $lock = $null
    for ($try = 0; $try -lt 3 -and $null -eq $lock; $try++) {
        $lock = Enter-WinCiStateLock -Name $StateMutexName -Seconds (Get-WinCiLockSeconds)
    }
    try {
        if (-not $proc.HasExited) { Write-WinCiLines -Path $RunningFile -Lines @($name) }
        Remove-Item -LiteralPath $StartingFile -Force -ErrorAction SilentlyContinue
    } finally {
        Exit-WinCiStateLock $lock
    }
    $proc.WaitForExit()
    $exitCode = $proc.ExitCode
    Stop-JobLeftovers
    Remove-Item -LiteralPath $RunningFile -Force -ErrorAction SilentlyContinue
    Write-SlotLog ('job_exit ' + $exitCode + ' ' + $name)
    return $exitCode
}

if ($CheckOnly) {
    if (Test-Path -LiteralPath (Join-Path $Template 'run.cmd')) {
        'slot_check_ok'
        exit 0
    }
    'slot_check_fail:no_template'
    exit 1
}

foreach ($dir in @((Join-Path $env:ProgramFiles 'PowerShell\7'), (Join-Path $env:ProgramFiles 'Git\bin'))) {
    if ((Test-Path -LiteralPath $dir) -and ($env:PATH -split ';') -notcontains $dir) { $env:PATH = $dir + ';' + $env:PATH }
}

$machine = Open-WinCiMutex -Name $MutexName
$owned = $false
try {
    $owned = $machine.WaitOne(0)
} catch {
    if (Test-WinCiAbandoned $_) { $owned = $true } else { throw }
}
if (-not $owned) {
    Write-SlotLog 'machine_slot_running'
    'machine_slot_running'
    exit 4
}

$code = 0
$poll = Get-SeamSeconds 'WINCI_SLOT_POLL' 5
$lastIdle = ''
try {
    Write-SlotLog ('slot_start pid=' + $PID)
    while ($true) {
        $reason = Get-IdleReason
        if (-not $reason) {
            $why = ''
            $exitCode = Invoke-Job -Reason ([ref]$why)
            if ($null -ne $exitCode) {
                $lastIdle = ''
                if ($Once) { 'slot_job_exit ' + $exitCode; break }
                continue
            }
            $reason = $why
        }
        if ($reason -ne $lastIdle) { Write-SlotLog ('idle ' + $reason); $lastIdle = $reason }
        if ($Once) {
            if ($reason -eq 'state_lock_timeout') { $code = 5 } elseif ($reason -in @('copy_fail', 'start_fail')) { $code = 1 }
            'slot_idle:' + $reason
            break
        }
        Start-Sleep -Milliseconds ([int]($poll * 1000))
    }
} finally {
    Remove-Item -LiteralPath $StartingFile -Force -ErrorAction SilentlyContinue
    try { $machine.ReleaseMutex() } catch { $null = $_ }
    $machine.Dispose()
}
exit $code
