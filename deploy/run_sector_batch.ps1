# 주도섹터 배치 (Windows): 키움 테마 스냅숏(조회 전용) + KOSPI·KOSDAQ 지수 + 계산.
#   powershell -File deploy\run_sector_batch.ps1
#   옵션: --no-snapshot (키움 테마 스냅숏 건너뛰기)
# 로그: logs\sector_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$log = "$root\logs\sector_batch_$(Get-Date -Format yyyyMMdd).log"
Get-ChildItem "$root\logs\sector_batch_*.log" -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 주도섹터 배치 시작: $args =====" | Add-Content $log
& $py -m backend.collector.cli sector-batch @args *>&1 | Tee-Object -FilePath $log -Append
$rc = $LASTEXITCODE
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 종료 코드 $rc =====" | Add-Content $log
exit $rc
