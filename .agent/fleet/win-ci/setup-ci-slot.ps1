# setup-ci-slot.ps1 - installs the Windows CI runner slot on one member (run elevated).
# Usage: setup-ci-slot.ps1 -Role <a-z> -Root <absolute folder> [-RunnerZip <zip>] [-Plan]
# It refuses with one token and changes nothing when a check fails (see Get-WinCiSetupRefusal).
# On success it unpacks the pinned runner, sets the folder ACL (SYSTEM, Administrators and the
# console account), registers the task \Fleet\WinCiSlot (console account, highest privileges, at
# logon and every minute) and prints "setup_ok <role>". -Plan prints the steps and changes nothing.
# A failure after the folder exists removes the new folder and the task, then prints setup_fail.
param(
    [string]$Role = '',
    [string]$Root = '',
    [string]$RunnerZip = '',
    [switch]$Plan
)
$ErrorActionPreference = 'Stop'
$RUNNER_SHA = 'a1f17aa987fc8158bc7521d284912267a0d01b7c2c4684b33c86783b5e8221cc'  # pragma: allowlist secret
$RunnerVersion = '2.338.2'
$TaskFolder = '\Fleet\'
$TaskName = 'WinCiSlot'
$MemberFiles = @('win-ci-lib.ps1', 'win-ci-jit.ps1', 'win-ci-slot.ps1', 'win-ci-slot.cmd')

if ($Role -cnotmatch '^[a-z]$') { 'setup_bad:role'; exit 1 }
if ($Root -cnotmatch '^[A-Za-z]:\\[A-Za-z0-9_.\\-]+$' -or $Root.EndsWith('\')) { 'setup_bad:root'; exit 1 }
if (-not $RunnerZip) { $RunnerZip = Join-Path $PSScriptRoot ('actions-runner-win-x64-' + $RunnerVersion + '.zip') }

. (Join-Path $PSScriptRoot 'win-ci-lib.ps1')

$state = Get-WinCiSetupState -Root $Root -RunnerZip $RunnerZip -Sha $RUNNER_SHA -SlotTask ($TaskFolder + $TaskName)
$refusal = Get-WinCiSetupRefusal -State $state
$console = [string]$state.ConsoleUser
$bin = Join-Path $Root 'bin'
$template = Join-Path $Root 'runner\template'
$cache = Join-Path $Root 'cache'
$folders = @('bin', 'runner\template', 'jit', 'log', 'cache\toolcache', 'cache\dotnet', 'cache\ms-playwright')

if ($Plan) {
    if ($refusal) { 'plan_refusal=' + $refusal } else { 'plan_refusal=none' }
    'plan_step mkdir ' + $Root + ' (' + ($folders -join ', ') + ')'
    'plan_step copy_kit ' + ($MemberFiles -join ', ') + ' to ' + $bin
    'plan_step unpack_runner ' + $RunnerZip + ' (sha256 checked) to ' + $template
    'plan_step runner_env ' + (Join-Path $template '.env')
    'plan_step toolcache_python ' + (Join-Path $cache 'toolcache\Python')
    'plan_step acl ' + $Root + ' SYSTEM, Administrators, console account'
    'plan_step check_slot win-ci-slot.ps1 -CheckOnly'
    'plan_step register_task ' + $TaskFolder + $TaskName + ' (at logon and every minute, highest privileges)'
    'plan_step start_task ' + $TaskFolder + $TaskName
    'setup_plan_ok'
    exit 0
}
if ($refusal) { $refusal; exit 1 }

$step = 'mkdir'
$created = $false
$code = 0
try {
    $null = New-Item -ItemType Directory -Path $Root
    $created = $true
    foreach ($sub in $folders) { $null = New-Item -ItemType Directory -Force -Path (Join-Path $Root $sub) }

    $step = 'copy_kit'
    foreach ($name in $MemberFiles) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $bin }

    $step = 'unpack_runner'
    if (-not (Test-WinCiRunnerZip -Path $RunnerZip -Sha $RUNNER_SHA)) { throw 'runner_sha_bad' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($RunnerZip, $template)

    $step = 'runner_env'
    Write-WinCiRunnerEnv -Path (Join-Path $template '.env') -Cache $cache

    $step = 'toolcache_python'
    foreach ($dir in @(Get-ChildItem -LiteralPath $env:ProgramFiles -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue)) {
        $py = Join-Path $dir.FullName 'python.exe'
        if (-not (Test-Path -LiteralPath $py)) { continue }
        $version = Get-WinCiPythonVersion -Python $py
        if (-not $version) { continue }
        $dst = Join-Path $cache ('toolcache\Python\' + $version + '\x64')
        $null = & robocopy.exe $dir.FullName $dst /E /R:1 /W:1 /NFL /NDL /NJH /NJS /NP
        if ($LASTEXITCODE -ge 8) { throw 'robocopy' }
        [IO.File]::WriteAllText($dst + '.complete', '', [Text.Encoding]::ASCII)
    }

    $step = 'acl'
    $null = & icacls.exe $Root /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' ($console + ':(OI)(CI)F')
    if ($LASTEXITCODE -ne 0) { throw 'icacls' }

    $step = 'check_slot'
    $shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $check = @(& $shell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $bin 'win-ci-slot.ps1') -CheckOnly)
    if ($check.Count -eq 0 -or ([string]$check[-1]).Trim() -ne 'slot_check_ok') { throw 'check' }

    $step = 'register_task'
    $conhost = Join-Path $env:SystemRoot 'System32\conhost.exe'
    $action = New-ScheduledTaskAction -Execute $conhost -Argument ('--headless "' + $env:ComSpec + '" /d /c "' + (Join-Path $bin 'win-ci-slot.cmd') + '"') -WorkingDirectory $Root
    $atLogOn = New-ScheduledTaskTrigger -AtLogOn -User $console
    $every = New-ScheduledTaskTrigger -Once -At ([datetime]::Now.AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 1)
    $principal = New-ScheduledTaskPrincipal -UserId $console -LogonType Interactive -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -StartWhenAvailable
    $null = Register-ScheduledTask -TaskPath $TaskFolder -TaskName $TaskName -Action $action `
        -Trigger @($atLogOn, $every) -Principal $principal -Settings $settings

    $step = 'start_task'
    Start-ScheduledTask -TaskPath $TaskFolder -TaskName $TaskName
    'setup_ok ' + $Role
} catch {
    if ($step -eq 'register_task' -or $step -eq 'start_task') {
        Unregister-ScheduledTask -TaskPath $TaskFolder -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    }
    if ($created) { Remove-Item -LiteralPath $Root -Recurse -Force -ErrorAction SilentlyContinue }
    'setup_fail:' + $step
    $code = 1
}
exit $code
