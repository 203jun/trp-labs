#!/usr/bin/env bash
# 종목마스터 배치 (서버 예약 실행용, macOS/Linux). 저녁 묶음의 첫 단계.
#   deploy/run_master_batch.sh
#   키움 ka10099 로 최신 종목 목록을 받아 신규상장 추가·거래정지/관리 갱신·상장폐지 삭제
#   (응답이 비정상이면 삭제 생략). 1분 이내.
# 로그: logs/master_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/master_batch_$(date +%Y%m%d).log"
find logs -name 'master_batch_*.log' -mtime +30 -delete 2>/dev/null
echo "===== $(date '+%F %T') 종목마스터 배치 시작 =====" >> "$LOG"
"$PY" -m backend.collector.cli master-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
