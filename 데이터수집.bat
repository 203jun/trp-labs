@echo off
REM Start the data collector only. For the web site, run the other bat file.
cd /d "%~dp0"
echo Starting data collector in a new window...
start "TRP Collector" powershell -NoExit -ExecutionPolicy Bypass -File "%~dp0deploy\run_collect.ps1"
echo.
echo Collector opened in a new window. Keep that window open.
echo   Progress : http://127.0.0.1:8777/status  ( when web server is running )
echo.
echo You can close THIS window.
pause
