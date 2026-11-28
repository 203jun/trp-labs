# 풀세트 수집기를 독립 실행 (Claude와 무관하게 유지, 중단해도 재개)
# 사용: 우클릭 → PowerShell로 실행, 또는  powershell -File deploy\run_collect.ps1
chcp 65001 > $null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
# .venv 가 있으면 그 파이썬을, 없으면 PATH 의 python 을 사용 (맥 run_*.sh 와 동일 규칙)
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
Write-Host "풀세트 수집 시작 (master→daily→info→investor→foreign). 진행상황: http://127.0.0.1:8777/settings"
& $py -m backend.collector.cli all *>> "$root\logs\collect.log"
if ($LASTEXITCODE -ne 0) {
    Write-Host "수집 실패 (종료 코드: $LASTEXITCODE)." -ForegroundColor Red
    Write-Host "키움 API 키 문제라면 .env에서 현재 사용하는 환경의 앱키/시크릿키를 갱신한 뒤"
    Write-Host "python -m backend.collector.cli token 으로 먼저 인증을 확인하세요."
    Write-Host "상세 로그: logs\collect.log"
    exit $LASTEXITCODE
}
Write-Host "수집 완료. 로그: logs\collect.log"
