#!/usr/bin/env bash
# 기본정보 배치 (서버 예약 실행용, macOS/Linux). 시총·PER·EPS 등, 5일에 한 바퀴 분산.
#   deploy/run_info_batch.sh                       # 미수집 + 5일 지난 종목(하루 상한 전체÷5)
#   deploy/run_info_batch.sh --code 005930 --force
#   옵션: --code A,B  --force  --limit N
# 로그: logs/info_batch_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/info_batch_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 기본정보 배치 시작: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli info-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
