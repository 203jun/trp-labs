#!/usr/bin/env bash
# 시장 수급 배치 (저녁 배치 지수 다음, macOS/Linux). 코스피·코스닥 투자자별 순매수(키움 ka10051, 읽기 전용). 키움 잠금 같이 씀.
#   deploy/run_index_flow_batch.sh               # 처음엔 약 10년치(20~30분), 그 뒤 빠진 날만
#   deploy/run_index_flow_batch.sh --days 600    # 처음 받을 일 수 바꾸기
# 로그: logs/index_flow_batch_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/index_flow_batch_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 시장 수급 배치 시작: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli index-flow-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
