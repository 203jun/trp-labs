#!/usr/bin/env bash
# 주도섹터 배치 (macOS/Linux): 키움 테마 스냅숏(조회 전용) + KOSPI·KOSDAQ 지수 + 계산.
#   deploy/run_sector_batch.sh
#   옵션: --no-snapshot (키움 테마 스냅숏 건너뛰기)
# 로그: logs/sector_batch_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/sector_batch_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 주도섹터 배치 시작: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli sector-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
