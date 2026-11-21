#!/usr/bin/env bash
# 더블클릭: 웹서버만 실행 (이 창을 닫으면 서버도 종료)
exec "$(dirname "$0")/deploy/run_web.sh"
