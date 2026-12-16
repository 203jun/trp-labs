#!/usr/bin/env bash
# 네이버 기업개요 배치 (종목 분류 재료, 매달 첫 토요일 trp-overview.timer, macOS/Linux). 키 불필요, 키움 안 씀.
#   deploy/run_overview_batch.sh              # 25일 안에 받은 종목은 건너뜀
#   deploy/run_overview_batch.sh --force      # 전부 다시
#   옵션: --code A,B  --force  --limit N
# 로그: logs/overview_batch_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/overview_batch_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 기업개요 배치 시작: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli overview-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
