#!/usr/bin/env bash
# 수집기 CLI 실행 (서버에서 root 로 실행해도 전용 계정 trp 로 바꿔 실행).
#   deploy/cli.sh user-list
#   deploy/cli.sh user-set junyoung --role admin
#   deploy/cli.sh initdb
source "$(dirname "$0")/_mac_common.sh"
exec "$PY" -m backend.collector.cli "$@"
