# 조건검색식 목록 배치 (서버 예약 실행용, Windows). 저녁 묶음에서 종목마스터 다음.
#   powershell -File deploy\run_conditions_batch.ps1
#   키움 WebSocket 으로 조건검색식 목록 갱신(체크 상태 유지).
# 로그: logs\conditions_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$log = "$root\logs\conditions_batch_$(Get-Date -Format yyyyMMdd).log"
Get-ChildItem "$root\logs\conditions_batch_*.log" -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 조건검색식 목록 배치 시작 =====" | Add-Content $log
& $py -m backend.collector.cli conditions-batch @args *>&1 | Tee-Object -FilePath $log -Append
$rc = $LASTEXITCODE
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 종료 코드 $rc =====" | Add-Content $log
exit $rc
