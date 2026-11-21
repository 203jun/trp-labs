#!/usr/bin/env bash
# 더블클릭: 웹서버 + 수집기를 각각 새 터미널 창으로 실행
D="$(cd "$(dirname "$0")" && pwd)"
open -a Terminal "$D/deploy/run_web.sh"
open -a Terminal "$D/deploy/run_collect.sh"
