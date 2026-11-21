#!/usr/bin/env bash
# 더블클릭: 수집기만 실행 (이 창을 닫으면 수집 중단 — 다시 실행하면 이어서 재개)
exec "$(dirname "$0")/deploy/run_collect.sh"
