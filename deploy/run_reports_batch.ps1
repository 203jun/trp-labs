# 증권사 리포트 배치 (서버 예약 실행용, Windows). "매일 수집" 토글 on 종목만.
#   powershell -File deploy\run_reports_batch.ps1
#   powershell -File deploy\run_reports_batch.ps1 --code 005930 --force
#   옵션: --code A,B  --force  --limit N
# 로그: logs\reports_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$log = "$root\logs\reports_batch_$(Get-Date -Format yyyyMMdd).log"
Get-ChildItem "$root\logs\reports_batch_*.log" -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 리포트 배치 시작: $args =====" | Add-Content $log
& $py -m backend.collector.cli reports-batch @args *>&1 | Tee-Object -FilePath $log -Append
$rc = $LASTEXITCODE
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 종료 코드 $rc =====" | Add-Content $log
exit $rc
