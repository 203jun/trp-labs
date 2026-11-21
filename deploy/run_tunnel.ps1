# 클라우드플레어 터널 실행 - 외부(인터넷)에서 접속 가능한 임시 URL 발급
# 주의: 이 창을 닫으면 외부 접속이 끊긴다. URL은 실행할 때마다 바뀐다.
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# cloudflared 위치 찾기 (PATH 또는 winget 설치 경로)
$cf = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cf) {
  $cand = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Cloudflare.cloudflared_Microsoft.Winget.Source_8wekyb3d8bbwe\cloudflared.exe"
  if (Test-Path $cand) { $cf = $cand }
}
if (-not $cf) {
  Write-Host "cloudflared 가 설치되어 있지 않습니다. 설치: winget install Cloudflare.cloudflared" -ForegroundColor Red
  pause; exit 1
}

# 웹서버(8777) 확인
$listening = Get-NetTCPConnection -LocalPort 8777 -State Listen -ErrorAction SilentlyContinue
if (-not $listening) {
  Write-Host "[경고] 웹서버(8777)가 꺼져 있습니다. 먼저 '웹서버만.bat' 을 실행하세요." -ForegroundColor Yellow
}

Write-Host "외부 접속 터널을 시작합니다... (URL이 아래에 표시될 때까지 몇 초 기다리세요)"
Write-Host ""

& $cf tunnel --url http://127.0.0.1:8777 2>&1 | ForEach-Object {
  $line = "$_"
  if ($line -match 'https://[a-z0-9-]+\.trycloudflare\.com') {
    $url = $Matches[0]
    Write-Host ""
    Write-Host "==================================================================" -ForegroundColor Green
    Write-Host "  외부 접속 주소:  $url" -ForegroundColor Green
    Write-Host "  (폰 LTE 등 어디서나 접속 가능. 이 창을 닫으면 끊김)" -ForegroundColor Green
    Write-Host "  로그인: .env 의 TRP_SEED_USERS 계정" -ForegroundColor Green
    Write-Host "==================================================================" -ForegroundColor Green
    Write-Host ""
  }
}