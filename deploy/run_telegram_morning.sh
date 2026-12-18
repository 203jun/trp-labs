#!/usr/bin/env bash
# 텔레그램 아침 요약 보내기 (trp-telegram.timer 가 화~토 08:00 에 부른다, macOS/Linux).
# 점검은 새벽(claude.ai 예약 작업 'TRP 매일 점검')에 끝나 있고, 이건 DB 를 읽어 보내기만 한다. 키움 안 씀.
#   deploy/run_telegram_morning.sh          # 보내기
#   deploy/run_telegram_morning.sh --dry    # 보내지 않고 화면에만
# .env: TRP_TELE_TOKEN·TRP_TELE_CHAT_ID (사람이 넣음)
# 로그: logs/telegram_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/telegram_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 텔레그램 아침 요약: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli telegram-morning "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
