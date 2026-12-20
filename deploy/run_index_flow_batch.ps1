# 시장 수급 배치 (Windows). 코스피·코스닥 투자자별 순매수(키움 ka10051, 읽기 전용).
#   powershell -File deploy\run_index_flow_batch.ps1
#   powershell -File deploy\run_index_flow_batch.ps1 --days 600
# 로그: logs\index_flow_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$log = "$root\logs\index_flow_batch_$(Get-Date -Format yyyyMMdd).log"
Get-ChildItem "$root\logs\index_flow_batch_*.log" -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 시장 수급 배치 시작: $args =====" | Add-Content $log
& $py -m backend.collector.cli index-flow-batch @args *>&1 | Tee-Object -FilePath $log -Append
$rc = $LASTEXITCODE
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 종료 코드 $rc =====" | Add-Content $log
exit $rc
