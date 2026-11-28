#!/usr/bin/env bash
# 로그 정리 (매일 05:00 DB 백업 직후 run_backup.sh 가 부른다). 서버에서 root 로 실행해도 trp 로 전환.
#   - 날짜가 붙은 로그(*_YYYYMMDD.log)는 2일 지나면 gzip 압축 (크기 약 1/10)
#   - 압축본·로그 모두 30일 지나면 삭제
#   - 한 파일에 계속 붙는 로그(collect.log, web.log 등)는 20MB 를 넘으면 잘라서 압축 보관
#   deploy/clean_logs.sh
source "$(dirname "$0")/_mac_common.sh"

KEEP_DAYS=30
MAX_MB=20

# 1) 날짜별 로그: 2일 지난 것 압축
find logs -maxdepth 1 -name '*_[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9].log' -mtime +1 -exec gzip -f {} \;

# 2) 계속 붙는 로그: 크기 초과 시 잘라내기 (쓰는 중인 파일도 안전하게 비움)
for f in logs/*.log; do
  [ -f "$f" ] || continue
  case "$(basename "$f")" in *_[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9].log) continue ;; esac
  size_mb=$(( $(wc -c < "$f") / 1024 / 1024 ))
  if [ "$size_mb" -ge "$MAX_MB" ]; then
    gzip -c "$f" > "${f%.log}_$(date +%Y%m%d).log.gz" && : > "$f"
    echo "[logs] $f ${size_mb}MB → 압축 보관 후 비움"
  fi
done

# 3) 오래된 것 삭제
find logs -maxdepth 1 \( -name '*.log.gz' -o -name '*_[0-9]*.log' \) -mtime +"$KEEP_DAYS" -delete

echo "[logs] 정리 완료 — logs/ $(du -sh logs | cut -f1)"
