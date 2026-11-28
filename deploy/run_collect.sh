#!/usr/bin/env bash
# 풀세트 수집 실행 (macOS/Linux, 중단해도 재개).  사용: deploy/run_collect.sh [cli 명령]
#   인자 없으면 'all' (master→daily→info→investor→foreign). 예: deploy/run_collect.sh daily
source "$(dirname "$0")/_mac_common.sh"

CMD=("$@"); [ ${#CMD[@]} -eq 0 ] && CMD=(all)
echo "수집 시작: cli ${CMD[*]}   진행상황: http://127.0.0.1:8777/settings   로그: logs/collect.log"
"$PY" -m backend.collector.cli "${CMD[@]}" 2>&1 | tee -a logs/collect.log
rc=${PIPESTATUS[0]}
if [ "$rc" -ne 0 ]; then
  echo "수집 실패 (종료 코드: $rc)." >&2
  echo "키움 API 키 문제라면 .env 의 모의 앱키/시크릿키를 확인한 뒤" >&2
  echo "  $PY -m backend.collector.cli token  으로 먼저 인증을 확인하세요." >&2
  exit "$rc"
fi
echo "수집 완료."
