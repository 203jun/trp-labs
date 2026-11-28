#!/usr/bin/env bash
# 웹서버 실행 (macOS/Linux).  사용: deploy/run_web.sh [--lan] [--reload]
#   기본     : 127.0.0.1:8777 (이 맥에서만 접속)
#   --lan    : 0.0.0.0 으로 열어 같은 와이파이의 폰·다른 PC에서도 접속
#   --reload : 코드 수정 시 자동 재시작 (개발용)
source "$(dirname "$0")/_mac_common.sh"

HOST=127.0.0.1
EXTRA=()
for a in "$@"; do
  case "$a" in
    --lan) HOST=0.0.0.0 ;;
    --reload) EXTRA+=(--reload --reload-dir backend) ;;
    *) echo "알 수 없는 옵션: $a" >&2; exit 2 ;;
  esac
done

echo "웹서버 시작 (host $HOST:8777)  — 종료: Ctrl+C"
echo "  이 맥:     http://127.0.0.1:8777"
if [ "$HOST" = 0.0.0.0 ]; then
  IP="$(ipconfig getifaddr en0 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}')"
  echo "  다른 기기: http://${IP:-<이맥_IP>}:8777   (같은 와이파이/공유기)"
fi
echo "  설정(관리자): http://127.0.0.1:8777/settings"
echo "  로그:      logs/web.log"
"$PY" -m uvicorn backend.web.app:app --host "$HOST" --port 8777 "${EXTRA[@]}" 2>&1 | tee -a logs/web.log
