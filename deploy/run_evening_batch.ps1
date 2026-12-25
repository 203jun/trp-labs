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
$rc = 0
foreach ($s in $steps) {
  & powershell -ExecutionPolicy Bypass -File $s
  if ($LASTEXITCODE -ne 0) { $rc = 1 }
}
exit $rc
