# 종목마스터 배치 (서버 예약 실행용, Windows). 저녁 묶음의 첫 단계.
#   powershell -File deploy\run_master_batch.ps1
#   키움 ka10099 로 신규상장 추가·거래정지/관리 갱신·상장폐지 삭제(응답 비정상이면 삭제 생략).
# 로그: logs\master_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$log = "$root\logs\master_batch_$(Get-Date -Format yyyyMMdd).log"
Get-ChildItem "$root\logs\master_batch_*.log" -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 종목마스터 배치 시작 =====" | Add-Content $log
& $py -m backend.collector.cli master-batch @args *>&1 | Tee-Object -FilePath $log -Append
$rc = $LASTEXITCODE
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 종료 코드 $rc =====" | Add-Content $log
exit $rc
