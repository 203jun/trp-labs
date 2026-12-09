#!/usr/bin/env bash
# 주체별 매수·매도 금액 배치 (주도섹터 관련 종목만, 종목당 2콜, 약 30~40분). 이미 있는 데이터는 건너뜀.
#   deploy/run_investor_gross_batch.sh                       # 테마 관련 종목 증분 (신규 종목은 90일치)
#   deploy/run_investor_gross_batch.sh --code 005930 --from 20260901
#   옵션: --code A,B  --from YYYYMMDD  --force  --limit N
# 로그: logs/investor_gross_batch_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/investor_gross_batch_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 주체별 매수·매도 배치 시작: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli investor-gross-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
