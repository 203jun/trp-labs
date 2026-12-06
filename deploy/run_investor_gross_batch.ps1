# 주체별 매수·매도 금액 배치 (주도섹터 관련 종목만, 종목당 2콜, 약 30~40분, Windows). 이미 있는 데이터는 건너뜀.
#   powershell -File deploy\run_investor_gross_batch.ps1
#   powershell -File deploy\run_investor_gross_batch.ps1 --code 005930 --from 20260901
#   옵션: --code A,B  --from YYYYMMDD  --force  --limit N
# 로그: logs\investor_gross_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$log = "$root\logs\investor_gross_batch_$(Get-Date -Format yyyyMMdd).log"
Get-ChildItem "$root\logs\investor_gross_batch_*.log" -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 주체별 매수·매도 배치 시작: $args =====" | Add-Content $log
& $py -m backend.collector.cli investor-gross-batch @args *>&1 | Tee-Object -FilePath $log -Append
$rc = $LASTEXITCODE
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 종료 코드 $rc =====" | Add-Content $log
exit $rc
