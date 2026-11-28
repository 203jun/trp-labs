#!/usr/bin/env bash
# 서버의 최신 DB 백업을 이 PC(맥/리눅스)로 내려받아 로컬 data/trp.db 로 교체한다.
#   deploy/pull_db.sh                       # 기본 서버 root@175.126.73.5
#   TRP_SERVER=user@host deploy/pull_db.sh
# - 기존 로컬 DB 는 data/trp.db.bak 으로 보관. 로컬 웹서버는 끄고 실행할 것.
# - 서버 밖에도 백업이 한 벌 생기는 효과(서버 디스크 고장 대비).
set -e
SERVER="${TRP_SERVER:-root@175.126.73.5}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/data/backups"
LATEST=$(ssh "$SERVER" 'ls -1 /opt/trp-labs/data/backups/trp_*.db.gz 2>/dev/null | tail -1')
[ -z "$LATEST" ] && { echo "서버에 백업이 없습니다. 서버에서 deploy/run_backup.sh 를 먼저 실행하세요." >&2; exit 1; }
NAME=$(basename "$LATEST")
echo "내려받는 중: $NAME"
scp "$SERVER:$LATEST" "$ROOT/data/backups/$NAME"
[ -f "$ROOT/data/trp.db" ] && mv "$ROOT/data/trp.db" "$ROOT/data/trp.db.bak"
rm -f "$ROOT/data/trp.db-wal" "$ROOT/data/trp.db-shm"
gunzip -c "$ROOT/data/backups/$NAME" > "$ROOT/data/trp.db"
echo "완료: data/trp.db ← $NAME (이전 DB: data/trp.db.bak)"
