# Registers "\Fleet\CI feeder watchdog": runs feeder_watchdog.sh every 5 minutes, with no window,
# for the current user. The watchdog restarts a CI feeder task whose loop died or hung.
# Disable: Disable-ScheduledTask -TaskPath '\Fleet\' -TaskName 'CI feeder watchdog'.
$bash = 'C:\Program Files\Git\bin\bash.exe'
$watchdog = (Join-Path $PSScriptRoot 'feeder_watchdog.sh') -replace '\\', '/'
$action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless `"$bash`" -l `"$watchdog`""
$repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$logon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$logon.Repetition = $repeat.Repetition
# The time limit ends only the conhost host. The script then goes on without a console: its child
# programs can open windows, and IgnoreNew no longer holds back the next run. So the limit stays
# far above the longest run seen (31 minutes, under heavy load).
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskPath '\Fleet\' -TaskName 'CI feeder watchdog' -Action $action -Trigger @($repeat, $logon) -Settings $settings -Force | Out-Null
(Get-ScheduledTask -TaskPath '\Fleet\' -TaskName 'CI feeder watchdog').State
