@echo off
REM Start BOTH the web server and the data collector (minimized windows).
REM Registered in Windows Startup to run automatically on login/boot.
REM The two separate launcher bats still work independently.
cd /d "%~dp0"
start "TRP Web" /MIN powershell -NoExit -ExecutionPolicy Bypass -File "%~dp0deploy\run_web.ps1"
start "TRP Collector" /MIN powershell -NoExit -ExecutionPolicy Bypass -File "%~dp0deploy\run_collect.ps1"
