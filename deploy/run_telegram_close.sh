#!/usr/bin/env bash
# 텔레그램 마감 점검 보내기 (trp-telegram-close.timer 가 평일 16:10 에 부른다, macOS/Linux).
# 마감 점검은 15:57 claude.ai 예약 작업 'TRP 마감 점검'이 저장해 두고, 이건 DB 를 읽어 보내기만 한다(오늘 것이 없으면 안 보냄). 키움 안 씀.
#   deploy/run_telegram_close.sh          # 보내기
#   deploy/run_telegram_close.sh --dry    # 보내지 않고 화면에만
# .env: TRP_TELE_TOKEN·TRP_TELE_CHAT_ID (사람이 넣음)
# 로그: logs/telegram_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/telegram_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 텔레그램 마감 점검: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli telegram-close "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
