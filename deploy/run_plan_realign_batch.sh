#!/usr/bin/env bash
# 카드 계획 선 다시 맞춤 (저녁 배치 마지막, macOS/Linux). 카드가 있는 모든 종목: 오늘 종가가 선을 넘었으면 지금 후보로 다시 고름.
#   넘기 전 선은 카드에 남겨 두어(plan.before) 다음 새벽 매일 점검이 그날 이탈·돌파를 그대로 알림. 키움 안 씀, DB만.
#   deploy/run_plan_realign_batch.sh            # 넘은 선만 (매일)
#   deploy/run_plan_realign_batch.sh --dry      # 바뀔 것만 보기
# 로그: logs/plan_realign_YYYYMMDD.log (정리: deploy/clean_logs.sh)
source "$(dirname "$0")/_mac_common.sh"

LOG="logs/plan_realign_$(date +%Y%m%d).log"
echo "===== $(date '+%F %T') 계획 선 다시 맞춤 시작: $* =====" >> "$LOG"
"$PY" -m backend.collector.cli plan-realign --crossed "$@" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "===== $(date '+%F %T') 종료 코드 $rc =====" >> "$LOG"
exit "$rc"
