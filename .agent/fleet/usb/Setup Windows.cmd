@echo off
rem Double-click to set up this Windows machine. It runs setup-windows.ps1 from this drive in this window, signed in
rem as the account the agent will use. The script asks for administrator rights itself, so the drive gets a record
rem even when the prompt is cancelled. The window stays open until a key is pressed. Before the pause it prints
rem SUCCESS or FAILED from the script's exit code, so a run that closed early cannot pass for a finished one.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-windows.ps1"
if %ERRORLEVEL% EQU 0 (echo SUCCESS: setup finished.) else (echo FAILED: setup did not finish. Read the lines above.)
echo.
pause
