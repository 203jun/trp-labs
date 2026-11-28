#!/usr/bin/env bash
# 증권사 리포트 배치 (서버 예약 실행용, macOS/Linux). 종목상세 "매일 수집" 토글 on 종목만.
#   deploy/run_reports_batch.sh                       # 토글 on 종목 (오늘 받은 종목은 건너뜀)
#   deploy/run_reports_batch.sh --code 005930 --force
#   옵션: --code A,B  --force  --limit N
# 로그: logs/reports_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/reports_batch_$(date +%Y%m%d).log"
find logs -name 'reports_batch_*.log' -mtime +30 -delete 2>/dev/null
echo "===== $(date '+%F %T') 리포트 배치 시작: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli reports-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
