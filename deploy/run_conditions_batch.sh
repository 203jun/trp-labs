#!/usr/bin/env bash
# 조건검색식 목록 배치 (서버 예약 실행용, macOS/Linux). 저녁 묶음에서 종목마스터 다음.
#   deploy/run_conditions_batch.sh
#   키움 WebSocket(CNSRLST)으로 HTS 에 저장된 조건검색식 목록을 받아 갱신
#   (화면에서 체크한 조건식은 유지). 몇 초.
# 로그: logs/conditions_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/conditions_batch_$(date +%Y%m%d).log"
find logs -name 'conditions_batch_*.log' -mtime +30 -delete 2>/dev/null
echo "===== $(date '+%F %T') 조건검색식 목록 배치 시작 =====" >> "$LOG"
"$PY" -m backend.collector.cli conditions-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
