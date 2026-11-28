# 웹서버를 독립 실행 (Claude와 무관하게 유지)
# 사용: 우클릭 → PowerShell로 실행, 또는  powershell -File deploy\run_web.ps1
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
# .venv 가 있으면 그 파이썬을, 없으면 PATH 의 python 을 사용 (맥 run_*.sh 와 동일 규칙)
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
# 0.0.0.0 = 이 PC의 모든 IP에서 접속 허용 (같은 공유기의 폰·다른 PC 포함).
# 접속 주소: 이 PC에서 http://127.0.0.1:8777 , 다른 기기에서 http://<이PC_IP>:8777
# (방화벽에서 8777 인바운드 허용 필요. 처음 실행 시 Windows 방화벽 팝업 뜨면 '허용')
$ipList = (Get-NetIPAddress -AddressFamily IPv4 |
  Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
  Select-Object -ExpandProperty IPAddress) -join ', '
Write-Host "웹서버 시작 (host 0.0.0.0:8777)"
Write-Host "  이 PC:      http://127.0.0.1:8777"
Write-Host "  다른 기기:  http://$($ipList):8777   (같은 와이파이/공유기)"
Write-Host "  설정(관리자): http://127.0.0.1:8777/settings"
& $py -m uvicorn backend.web.app:app --host 0.0.0.0 --port 8777 *>> "$root\logs\web.log"
