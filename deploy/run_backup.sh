#!/usr/bin/env bash
# DB 백업 (systemd trp-backup.timer 가 매일 05:00 실행). 서버에서 root 로 실행해도 trp 로 전환.
#   deploy/run_backup.sh            # data/backups/trp_YYYYMMDD_HHMM.db.gz, 최근 2개 보관
# 로그: logs/backup_YYYYMMDD.log (30일 지난 로그 자동 삭제)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/backup_$(date +%Y%m%d).log"
find logs -name 'backup_*.log' -mtime +30 -delete 2>/dev/null
"$PY" -m backend.collector.cli db-backup "$@" 2>&1 | tee -a "$LOG"
exit "${PIPESTATUS[0]}"
