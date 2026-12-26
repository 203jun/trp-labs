#!/usr/bin/env bash
# 텔레그램 주간 요약 보내기 (trp-telegram-weekly.timer 가 일 11:00 에 부른다, macOS/Linux).
# 카드 주간 갱신(일 08:00 claude.ai 예약 작업) 뒤 '카드 다시 볼 종목' + 한 주 요약을 DB 에서 읽어 보내기만 한다. 키움 안 씀.
#   deploy/run_telegram_weekly.sh          # 보내기
#   deploy/run_telegram_weekly.sh --dry    # 보내지 않고 화면에만
# .env: TRP_TELE_TOKEN·TRP_TELE_CHAT_ID (사람이 넣음)
# 로그: logs/telegram_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/telegram_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 텔레그램 주간 요약: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli telegram-weekly "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
