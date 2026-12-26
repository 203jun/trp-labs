# 저녁 배치 묶음 (Windows). 순서대로 돌고, 하나가 실패해도 다음 단계는 계속. 하나라도 실패하면 종료코드 1.
# 새 배치(공시 등)는 아래 $steps 에 한 줄 추가.
$steps = @(
  "$PSScriptRoot\run_master_batch.ps1",     # 종목마스터 (신규상장·상폐 반영) — 가장 먼저
  "$PSScriptRoot\run_conditions_batch.ps1", # 조건검색식 목록 (몇 초)
  "$PSScriptRoot\run_daily_batch.ps1",      # 일봉 + 주봉·월봉
  "$PSScriptRoot\run_index_batch.ps1",      # 코스피·코스닥 지수 일봉(네이버) + 시장별 거래대금 합
  "$PSScriptRoot\run_index_flow_batch.ps1", # 코스피·코스닥 시장 수급 (키움 ka10051) — 지수 다음
  "$PSScriptRoot\run_disclosures_batch.ps1", # 공시 (DART, 1~2분)
  "$PSScriptRoot\run_reports_batch.ps1",     # 증권사 리포트 (토글 on 종목만)
  "$PSScriptRoot\run_consensus_batch.ps1",   # 컨센서스 (토글 on 종목만)
  "$PSScriptRoot\run_investor_batch.ps1",    # 투자자별 매매동향 (약 1시간)
  # 주도섹터·주체별 매수·매도 금액(주도섹터 전용)은 2026-12-19 뺌 — 주도섹터 안 씀 (run_evening_batch.sh 참고)
  "$PSScriptRoot\run_short_batch.ps1",       # 공매도 (약 1시간)
  "$PSScriptRoot\run_info_batch.ps1",        # 기본정보 (5일에 한 바퀴)
  "$PSScriptRoot\run_plan_realign_batch.ps1"       # 카드 계획 선: 넘은 선만 다시 고름 (DB만, 마지막)
)
# 끝나면 문제 있을 때만 텔레그램 한 통 (cli telegram-batch, 2026-12-26 — 완료 알림은 안 보냄)
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
& $py -m backend.collector.cli batch-begin *> $null   # 시작 기록 (아침 메시지 '어제 배치 안 끝남')
$rc = 0
$failed = @()
foreach ($s in $steps) {
  & powershell -ExecutionPolicy Bypass -File $s
  if ($LASTEXITCODE -ne 0) {
    $rc = 1
    $failed += ([IO.Path]::GetFileNameWithoutExtension($s) -replace '^run_', '' -replace '_batch$', '')   # run_short_batch → short
  }
}
$tlog = "$root\logs\telegram_$(Get-Date -Format yyyyMMdd).log"
"===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 저녁 배치 알림 (종료 코드 오류: $($failed -join ',')) =====" | Add-Content $tlog
& $py -m backend.collector.cli telegram-batch --failed ($failed -join ',') *>&1 | Add-Content $tlog
exit $rc
