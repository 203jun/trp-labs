#!/usr/bin/env bash
# '터틀' 조건검색식 포착 기록 (trp-turtle.timer 가 평일 장중 매분 부른다, macOS/Linux).
# 조건식 '터틀' 스냅숏 → 그날 처음 나타난 종목만 turtle_captures 에 저장 (포착 시각·가격·거래대금·프로그램 순매수·시총).
# 키움 조회 전용(CNSRLST·CNSRREQ·ka10095·ka90008). 주문·계좌 TR 없음. 장중이 아니거나 휴장이면 바로 끝남.
#   deploy/run_turtle_watch.sh           (시간 밖이면 아무것도 안 함)
#   deploy/run_turtle_watch.sh --force     (시간 밖이어도 지금 한 번, 휴장이면 저장 안 함)
#   deploy/run_turtle_watch.sh --dry-run   (받아서 출력만, DB 안 씀 — 휴장일 점검용)
# 로그: logs/turtle_YYYYMMDD.log — 새 포착·오류만 남는다 (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/turtle_$(date +%Y%m%d).log"
out=$("$PY" -m backend.collector.cli turtle-watch "$@" 2>&1)
rc=$?
if [ -n "$out" ] || [ "$rc" -ne 0 ]; then
  { echo "----- $(date '+%F %T') (종료 코드 $rc)"; echo "$out"; } >> "$LOG"
  [ -n "$out" ] && echo "$out"
fi
exit "$rc"
