@echo off
REM -- 외부접속용: 웹서버(안 떠있으면) + 클라우드플레어 터널 실행 --
REM 터널 창에 표시되는 https://...trycloudflare.com 주소로 어디서나 접속.
REM 주소는 실행할 때마다 바뀝니다. 창을 닫으면 외부접속이 끊깁니다.
cd /d "%~dp0"

netstat -ano | findstr :8777 | findstr LISTENING >nul
if errorlevel 1 (
  echo 웹서버가 꺼져 있어 먼저 시작합니다...
  start "TRP 웹서버" powershell -NoExit -ExecutionPolicy Bypass -File "%~dp0deploy\run_web.ps1"
  timeout /t 4 >nul
) else (
  echo 웹서버가 이미 실행 중입니다.
)

echo 외부접속 터널을 새 창으로 시작합니다...
start "TRP 외부접속" powershell -NoExit -ExecutionPolicy Bypass -File "%~dp0deploy\run_tunnel.ps1"

echo.
echo "TRP 외부접속" 창에 뜨는 초록색 주소(https://xxxx.trycloudflare.com)로 접속하세요.
echo 이 창은 닫아도 됩니다.
pause