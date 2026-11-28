#!/usr/bin/env bash
# 공시 배치 (서버 예약 실행용, macOS/Linux). DART 웹, 키 불필요. 시장 전체를 날짜로 조회(하루 5~10요청).
#   deploy/run_disclosures_batch.sh                    # 마지막 수집일부터 오늘까지 (처음이면 90일)
#   deploy/run_disclosures_batch.sh --from 20261101 --to 20261127
#   옵션: --code A,B  --from YYYYMMDD  --to YYYYMMDD  --force  --limit N
# 로그: logs/disclosures_batch_YYYYMMDD.log (30일 지난 로그 자동 삭제)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/disclosures_batch_$(date +%Y%m%d).log"
find logs -name 'disclosures_batch_*.log' -mtime +30 -delete 2>/dev/null
echo "===== $(date '+%F %T') 공시 배치 시작: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli disclosures-batch "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
