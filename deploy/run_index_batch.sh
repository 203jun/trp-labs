#!/usr/bin/env bash
# 지수 배치 (저녁 배치 일봉 다음, macOS/Linux). 코스피·코스닥 지수 일봉(네이버, 키 불필요) + 시장별 거래대금 합(우리 일봉). 키움 안 씀.
#   deploy/run_index_batch.sh               # 처음엔 약 10년치, 그 뒤 빠진 날만
#   deploy/run_index_batch.sh --days 600    # 처음 받을 일 수 바꾸기
# 로그: logs/index_batch_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/index_batch_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 지수 배치 시작: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli index-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
