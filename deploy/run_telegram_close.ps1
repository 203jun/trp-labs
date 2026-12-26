# 텔레그램 마감 점검 보내기 (Windows). 마감 점검은 15:57 claude.ai 예약 작업 'TRP 마감 점검'이 저장해 두고, 이건 DB 를 읽어 보내기만 한다(오늘 것이 없으면 안 보냄). 키움 안 씀.
#   powershell -File deploy\run_telegram_close.ps1
#   powershell -File deploy\run_telegram_close.ps1 --dry
# .env: TRP_TELE_TOKEN·TRP_TELE_CHAT_ID (사람이 넣음)
# 로그: logs\telegram_YYYYMMDD.log (30일 지난 로그 자동 삭제)
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$log = "$root\logs\telegram_$(Get-Date -Format yyyyMMdd).log"
Get-ChildItem "$root\logs\telegram_*.log" -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 텔레그램 마감 점검: $args =====" | Add-Content $log
& $py -m backend.collector.cli telegram-close @args *>&1 | Tee-Object -FilePath $log -Append
$rc = $LASTEXITCODE
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 종료 코드 $rc =====" | Add-Content $log
exit $rc
