#!/usr/bin/env bash
# 저녁 배치 묶음 (systemd trp-batch.timer 가 평일 20:05 에 실행).
# 순서대로 돌고, 하나가 실패해도 다음 단계는 계속한다. 하나라도 실패하면 종료코드 1.
# 새 배치(공시 등)는 아래 STEPS 에 한 줄 추가.
# 끝나면 문제 있을 때만 텔레그램 한 통 (cli telegram-batch, 2026-12-26 — 완료 알림은 안 보냄).
D="$(cd "$(dirname "$0")" && pwd)"
source "$D/_mac_common.sh"
"$PY" -m backend.collector.cli batch-begin >/dev/null 2>&1   # 시작 기록 (아침 메시지가 '어제 배치 안 끝남'을 알리는 데 씀)
STEPS=(
  "$D/run_master_batch.sh"      # 종목마스터 (신규상장·상폐 반영, 1분 이내) — 가장 먼저
  "$D/run_conditions_batch.sh"  # 조건검색식 목록 (몇 초)
  "$D/run_daily_batch.sh"       # 일봉 + 주봉·월봉
  "$D/run_index_batch.sh"       # 코스피·코스닥 지수 일봉(네이버) + 시장별 거래대금 합 (몇 초, 처음만 1분)
  "$D/run_index_flow_batch.sh"  # 코스피·코스닥 시장 수급 (키움 ka10051, 몇 초, 처음만 20~30분) — 지수 다음(거래일 목록을 씀)
  "$D/run_disclosures_batch.sh" # 공시 (DART, 1~2분)
  "$D/run_reports_batch.sh"     # 증권사 리포트 (토글 on 종목만)
  "$D/run_consensus_batch.sh"   # 컨센서스 (토글 on 종목만)
  "$D/run_investor_batch.sh"    # 투자자별 매매동향 (약 1시간)
  # 주도섹터·주체별 매수·매도 금액(주도섹터 전용)은 2026-12-19 뺌 — 주도섹터 안 씀, 스크립트도 지움.
  #   다시 쓰려면 cli sector-batch / investor-gross-batch 를 부르는 run_*_batch 스크립트를 만들어 이 자리(투자자동향 다음)에 넣고
  #   backend/web/app.py EVENING_STEPS·RERUN_SCRIPTS·STEP_LOCK 에 sector 를 되돌린다.
  "$D/run_short_batch.sh"       # 공매도 (약 1시간)
  "$D/run_info_batch.sh"        # 기본정보 (5일에 한 바퀴, 매일 약 15분)
  "$D/run_plan_realign_batch.sh"      # 카드 계획 선: 오늘 종가가 넘은 선만 다시 고름 (DB만, 몇 초, 마지막)
)
rc=0
failed=()
for s in "${STEPS[@]}"; do
  if ! "$s"; then
    rc=1
    j="$(basename "$s" .sh)"; j="${j#run_}"; j="${j%_batch}"   # run_short_batch.sh → short
    failed+=("$j")
  fi
done
TLOG="logs/telegram_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 저녁 배치 알림 (종료 코드 오류: ${failed[*]:-없음}) =====" >> "$TLOG"
"$PY" -m backend.collector.cli telegram-batch --failed "$(IFS=,; echo "${failed[*]}")" >> "$TLOG" 2>&1
exit "$rc"
