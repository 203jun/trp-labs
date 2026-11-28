#!/usr/bin/env bash
# 투자자별 매매동향 배치 (서버 예약 실행용, macOS/Linux). 이미 있는 데이터는 건너뜀.
#   deploy/run_investor_batch.sh                       # 전종목 증분 (신규 종목은 90일치)
#   deploy/run_investor_batch.sh --code 005930 --from 20260901
#   옵션: --code A,B  --from YYYYMMDD  --force  --limit N
# 로그: logs/investor_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/investor_batch_$(date +%Y%m%d).log"
find logs -name 'investor_batch_*.log' -mtime +30 -delete 2>/dev/null
echo "===== $(date '+%F %T') 투자자 매매동향 배치 시작: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli investor-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
