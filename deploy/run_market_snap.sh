#!/usr/bin/env bash
# 마감 뒤 시장 저장 (마감 점검 재료, trp-snap.timer 가 평일 15:50 에 부른다, macOS/Linux).
# 지수 지금(네이버)·시장 수급 지금까지(키움 ka10051)·전 종목 현재가(키움 ka10095) → market_snaps. 일봉은 건드리지 않음. 약 1분.
# 휴장이면 키움 응답 날짜가 달라 저장하지 않고 끝난다. 키움 잠금 같이 씀.
#   deploy/run_market_snap.sh
# 로그: logs/market_snap_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/market_snap_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 마감 뒤 시장 저장 시작 =====" >> "$LOG"
"$PY" -m backend.collector.cli market-snap "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
[ "$rc" -ne 0 ] && "$PY" -m backend.collector.cli telegram-alert "마감 뒤 시장 저장" --rc "$rc" --log "$LOG" >> "$LOG" 2>&1   # 실패만 한 통
exit "$rc"
