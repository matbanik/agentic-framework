@echo off
rem win-ci-slot.cmd - starts the runner slot of this member (the scheduled task action).
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0win-ci-slot.ps1" %*
