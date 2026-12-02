# win-ci-jit.ps1 - the member helper of the Windows CI slot (called by the hub feeder over ssh).
# Usage: win-ci-jit.ps1 need | status | put <name> (configuration on stdin) | drain <owner> [-Hours h]
#        | resume <owner> | gone-ack <name>[,<name>...]
# The last output line is the result token. Exit codes: 0 done, 2 bad input, 3 refused (busy or
# paused), 5 state_lock_timeout. put, drain, resume and gone-ack hold the state lock; the
# configuration text is never printed or logged.
# drain checks for a job twice: before it writes the pause line, and again after the stopped
# listeners have exited (a listener can accept a job between the first check and its stop). A job
# found at the second check restores the earlier pause lines and returns busy_job.
# Test seam (environment): WINCI_DRAIN_GATE (a file path; while that file exists, drain waits, at
# most 30 s, between its first check and the listener stop).
param(
    [Parameter(Position = 0)][string]$Verb = '',
    [Parameter(Position = 1)][string]$Arg = '',
    [double]$Hours = 4,
    [string]$StateMutexName = 'Global\win-ci-state',
    [string]$SlotTask = '\Fleet\WinCiSlot'
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'win-ci-lib.ps1')

$Root = Split-Path -Parent $PSScriptRoot
$JitDir = Join-Path $Root 'jit'
$PauseFile = Join-Path $Root 'pause.txt'
$GoneFile = Join-Path $Root 'gone.txt'
$StartingFile = Join-Path $Root 'starting.txt'
$RunningFile = Join-Path $Root 'running.txt'
$OwnerRe = '^[a-z0-9]{1,16}$'
$ConfigRe = '^[A-Za-z0-9+/=]+$'

function Invoke-Locked {
    # Runs the script block under the state lock. Returns @(<exit code>, <output lines>).
    param([scriptblock]$Body)
    $lock = Enter-WinCiStateLock -Name $StateMutexName -Seconds (Get-WinCiLockSeconds)
    if ($null -eq $lock) { return @(5, @('state_lock_timeout')) }
    try {
        return (& $Body)
    } finally {
        Exit-WinCiStateLock $lock
    }
}

function Get-JitNames {
    return @(Get-WinCiJitFiles -Root $Root | ForEach-Object { $_.BaseName })
}

function Invoke-Put {
    param([string]$Name, [string]$Config)
    if ((Test-Path -LiteralPath $StartingFile) -or (@(Get-JitNames).Count -gt 0) -or
        @(Get-WinCiRunnerProcesses -Root $Root -Kind 'Listener').Count -gt 0 -or
        @(Get-WinCiRunnerProcesses -Root $Root -Kind 'Worker').Count -gt 0) {
        return @(3, @('busy_machine'))
    }
    if (@(Get-WinCiPauseLines -Root $Root -Now (Get-WinCiNow)).Count -gt 0) { return @(3, @('paused')) }
    if (-not (Test-Path -LiteralPath $JitDir)) { $null = New-Item -ItemType Directory -Path $JitDir }
    $target = Join-Path $JitDir ($Name + '.jit')
    $tmp = Join-Path $JitDir ($Name + '.part')
    [IO.File]::WriteAllText($tmp, $Config, [Text.Encoding]::ASCII)
    [IO.File]::Move($tmp, $target)
    return @(0, @('put_ok'))
}

function Test-JobBusy {
    return ((Test-Path -LiteralPath $StartingFile) -or @(Get-WinCiRunnerProcesses -Root $Root -Kind 'Worker').Count -gt 0)
}

function Wait-DrainGate {
    $gate = $env:WINCI_DRAIN_GATE
    if (-not $gate) { return }
    $deadline = [datetime]::UtcNow.AddSeconds(30)
    while ((Test-Path -LiteralPath $gate) -and [datetime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 100 }
}

function Invoke-Drain {
    param([string]$Owner, [double]$For)
    # The first check: a drain during a job changes nothing, so the job's listener keeps running.
    if (Test-JobBusy) { return @(3, @('busy_job')) }
    $prior = @(Read-WinCiLines $PauseFile)
    $now = Get-WinCiNow
    $lines = @(Get-WinCiPauseLines -Root $Root -Now $now | Where-Object { ($_ -split '\s+')[0] -ne $Owner })
    $lines += ($Owner + ' ' + (Format-WinCiTime $now.AddHours($For)))
    Write-WinCiLines -Path $PauseFile -Lines $lines
    $gone = @(Read-WinCiLines $GoneFile)
    foreach ($file in @(Get-WinCiJitFiles -Root $Root)) {
        $gone += $file.BaseName
        Remove-Item -LiteralPath $file.FullName -Force
    }
    Wait-DrainGate
    $out = @()
    $listeners = @(Get-WinCiRunnerProcesses -Root $Root -Kind 'Listener')
    if ($listeners.Count -gt 0) {
        foreach ($proc in $listeners) { Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue }
        foreach ($proc in $listeners) { Wait-Process -Id $proc.ProcessId -Timeout 15 -ErrorAction SilentlyContinue }
        $gone += @(Read-WinCiLines $RunningFile)
        $out += 'stopped_idle'
    }
    Write-WinCiLines -Path $GoneFile -Lines @($gone | Select-Object -Unique)
    # The second check, after the listeners exited: a job that a listener accepted before its stop,
    # or a listener that did not exit, keeps the machine busy. The earlier pause lines come back.
    if ((Test-JobBusy) -or @(Get-WinCiRunnerProcesses -Root $Root -Kind 'Listener').Count -gt 0) {
        Write-WinCiLines -Path $PauseFile -Lines $prior
        return @(3, @('busy_job'))
    }
    $out += 'drained'
    return @(0, $out)
}

function Invoke-Resume {
    param([string]$Owner)
    $lines = @(Get-WinCiPauseLines -Root $Root -Now (Get-WinCiNow) | Where-Object { ($_ -split '\s+')[0] -ne $Owner })
    Write-WinCiLines -Path $PauseFile -Lines $lines
    return @(0, @('resumed'))
}

function Invoke-GoneAck {
    param([string[]]$Names)
    $left = @(Read-WinCiLines $GoneFile | Where-Object { $Names -notcontains $_ })
    Write-WinCiLines -Path $GoneFile -Lines $left
    return @(0, @('gone_ack_ok'))
}

function Get-Status {
    $out = @()
    $out += 'need=' + (Get-WinCiNeed -Root $Root -SlotTask $SlotTask -Now (Get-WinCiNow))
    $pending = @(Get-JitNames)
    if ($pending.Count -gt 0) { $out += 'pending=' + $pending[0] } else { $out += 'pending=-' }
    $current = @(Read-WinCiLines $StartingFile)
    if ($current.Count -eq 0) { $current = @(Read-WinCiLines $RunningFile) }
    if ($current.Count -gt 0) { $out += 'current=' + $current[0] } else { $out += 'current=-' }
    foreach ($name in @(Read-WinCiLines $GoneFile)) { $out += 'gone=' + $name }
    $out += 'status_ok'
    return $out
}

$code = 0
$lines = @()
switch ($Verb) {
    'need' {
        $lines = @(Get-WinCiNeed -Root $Root -SlotTask $SlotTask -Now (Get-WinCiNow))
    }
    'status' {
        $lines = @(Get-Status)
    }
    'put' {
        if ($Arg -cnotmatch $WinCiNameRe) { $code = 2; $lines = @('put_bad:name'); break }
        $config = ([Console]::In.ReadToEnd()).Trim()
        if (-not $config) { $code = 2; $lines = @('put_bad:empty'); break }
        if ($config.Length -gt 65536 -or $config -cnotmatch $ConfigRe) { $code = 2; $lines = @('put_bad:config'); break }
        $result = Invoke-Locked { Invoke-Put -Name $Arg -Config $config }
        $config = $null
        $code = $result[0]; $lines = @($result[1])
    }
    'drain' {
        if ($Arg -cnotmatch $OwnerRe) { $code = 2; $lines = @('drain_bad:owner'); break }
        if ($Hours -le 0 -or $Hours -gt 72) { $code = 2; $lines = @('drain_bad:hours'); break }
        $result = Invoke-Locked { Invoke-Drain -Owner $Arg -For $Hours }
        $code = $result[0]; $lines = @($result[1])
    }
    'resume' {
        if ($Arg -cnotmatch $OwnerRe) { $code = 2; $lines = @('resume_bad:owner'); break }
        $result = Invoke-Locked { Invoke-Resume -Owner $Arg }
        $code = $result[0]; $lines = @($result[1])
    }
    'gone-ack' {
        $names = @($Arg -split '[, ]+' | Where-Object { $_ })
        $bad = @($names | Where-Object { $_ -cnotmatch $WinCiNameRe })
        if ($names.Count -eq 0 -or $bad.Count -gt 0) { $code = 2; $lines = @('gone_ack_bad'); break }
        $result = Invoke-Locked { Invoke-GoneAck -Names $names }
        $code = $result[0]; $lines = @($result[1])
    }
    default {
        $code = 2
        $lines = @('jit_usage: need | status | put <name> | drain <owner> [-Hours h] | resume <owner> | gone-ack <names>')
    }
}
foreach ($line in $lines) { $line }
exit $code
