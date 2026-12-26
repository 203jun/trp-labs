#!/usr/bin/env bash
# DB 백업 + 로그 정리 (systemd trp-backup.timer 가 매일 05:00 실행). 서버에서 root 로 실행해도 trp 로 전환.
#   deploy/run_backup.sh            # data/backups/trp_YYYYMMDD_HHMM.db.gz, 최근 2개 보관
# 로그: logs/backup_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/backup_$(date +%Y%m%d).log"
"$PY" -m backend.collector.cli db-backup "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
[ "$rc" -ne 0 ] && "$PY" -m backend.collector.cli telegram-alert "DB 백업" --rc "$rc" --log "$LOG" >> "$LOG" 2>&1   # 실패만 한 통
# 백업 성공 여부와 무관하게 로그 정리
"$(dirname "$0")/clean_logs.sh" 2>&1 | tee -a "$LOG"
exit "$rc"
