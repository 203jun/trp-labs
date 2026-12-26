# 마감 뒤 시장 저장 (Windows, 마감 점검 재료). 지수 지금·시장 수급 지금까지·전 종목 현재가 → market_snaps (일봉 안 건드림).
#   powershell -File deploy\run_market_snap.ps1
# 로그: logs\market_snap_YYYYMMDD.log (30일 지난 로그 자동 삭제)
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$log = "$root\logs\market_snap_$(Get-Date -Format yyyyMMdd).log"
Get-ChildItem "$root\logs\market_snap_*.log" -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 마감 뒤 시장 저장 시작: $args =====" | Add-Content $log
& $py -m backend.collector.cli market-snap @args *>&1 | Tee-Object -FilePath $log -Append
$rc = $LASTEXITCODE
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 종료 코드 $rc =====" | Add-Content $log
if ($rc -ne 0) { & $py -m backend.collector.cli telegram-alert "마감 뒤 시장 저장" --rc $rc --log $log *>&1 | Add-Content $log }   # 실패만 한 통
exit $rc
