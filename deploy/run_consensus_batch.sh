#!/usr/bin/env bash
# 컨센서스 배치 (서버 예약 실행용, macOS/Linux). 재무상태 "컨센서스" 토글 on 종목만 (WiseReport, 키 불필요).
#   deploy/run_consensus_batch.sh                       # 토글 on 종목 (오늘 받은 종목은 건너뜀)
#   deploy/run_consensus_batch.sh --code 005930 --force
#   옵션: --code A,B  --force  --limit N
# 로그: logs/consensus_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/consensus_batch_$(date +%Y%m%d).log"
find logs -name 'consensus_batch_*.log' -mtime +30 -delete 2>/dev/null
echo "===== $(date '+%F %T') 컨센서스 배치 시작: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli consensus-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
