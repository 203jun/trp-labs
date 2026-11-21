@echo off
REM Start the web server only. For the collector, run the other bat file.
cd /d "%~dp0"
echo Starting web server in a new window...
start "TRP Web" powershell -NoExit -ExecutionPolicy Bypass -File "%~dp0deploy\run_web.ps1"
echo.
echo Web server opened in a new window. Keep that window open.
echo   Site   : http://127.0.0.1:8777   ( login: account in .env TRP_SEED_USERS )
echo   Status : http://127.0.0.1:8777/status
echo.
echo You can close THIS window.
pause
