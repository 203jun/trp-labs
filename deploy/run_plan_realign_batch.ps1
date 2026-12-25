# 카드 계획 선 다시 맞춤 (저녁 배치 마지막, Windows). 카드가 있는 모든 종목: 오늘 종가가 선을 넘었으면 지금 후보로 다시 고름.
#   넘기 전 선은 카드에 남겨 두어(plan.before) 다음 새벽 매일 점검이 그날 이탈·돌파를 그대로 알림. 키움 안 씀, DB만.
#   powershell -File deploy\run_plan_realign_batch.ps1
#   powershell -File deploy\run_plan_realign_batch.ps1 --dry
# 로그: logs\plan_realign_YYYYMMDD.log (30일 지난 로그 자동 삭제)
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$log = "$root\logs\plan_realign_$(Get-Date -Format yyyyMMdd).log"
Get-ChildItem "$root\logs\plan_realign_*.log" -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 계획 선 다시 맞춤 시작: $args =====" | Add-Content $log
& $py -m backend.collector.cli plan-realign --crossed @args *>&1 | Tee-Object -FilePath $log -Append
$rc = $LASTEXITCODE
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 종료 코드 $rc =====" | Add-Content $log
exit $rc
