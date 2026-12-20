#!/usr/bin/env bash
# 서버 코드 갱신 (Linux 서버 전용, root 로 실행): git pull → 바뀐 것만 반영 → 웹서버 재시작 → 응답 확인.
#   /opt/trp-labs/deploy/update.sh            # 새 커밋이 없으면 아무것도 안 하고 끝
#   /opt/trp-labs/deploy/update.sh --force    # 새 커밋이 없어도 initdb·설정 비교·재시작까지 실행
# 어디서든 짧게 (처음 한 번):  ln -s /opt/trp-labs/deploy/update.sh /usr/local/bin/trp-update
#
# 하는 일 (바뀐 것만):
#   requirements.txt → pip install  |  항상 initdb (이미 적용된 건 건너뜀, trp 계정으로)
#   deploy/systemd/* → /etc/systemd/system 과 다르면 복사 + daemon-reload
#   deploy/caddy/Caddyfile → /etc/caddy/Caddyfile 과 다르면 복사, validate 실패 시 원래대로 되돌림
#   .env.example 이 바뀌면 → .env 에 없는 이름을 알려 줌 (값은 사람이 넣는다)
#   trp-web 재시작 → /login 응답 확인, 실패하면 최근 로그 출력
# 멈추는 경우: root 가 아님 · main 브랜치가 아님 · 서버에서 코드를 직접 고쳐 둠 · fast-forward 불가
# 저녁 배치(trp-batch)는 별도 서비스라 재시작해도 끊기지 않는다.
set -euo pipefail

SELF="$(readlink -f "$0")"
REPO="$(cd "$(dirname "$SELF")/.." && pwd)"
FORCE=0
[ "${1:-}" = "--force" ] && FORCE=1

say()  { printf '\033[1m▶ %s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m! %s\033[0m\n' "$*"; }
die()  { printf '\033[31m✗ %s\033[0m\n' "$*" >&2; exit 1; }
DONE=()

# ---------- 1. 확인 ----------
[ "$(id -u)" -eq 0 ] || die "root 로 실행하세요 (sudo 또는 root 로그인)."
cd "$REPO"
say "저장소: $REPO"
BR="$(git rev-parse --abbrev-ref HEAD)"
[ "$BR" = "main" ] || die "지금 브랜치가 '$BR' 입니다. main 에서만 갱신합니다 (git checkout main)."
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  git status --short --untracked-files=no
  die "서버에서 직접 고친 파일이 있습니다. 날아가지 않게 멈춥니다. (버리려면: git checkout -- <파일>)"
fi

# ---------- 2. 코드 받기 ----------
OLD="$(git rev-parse HEAD)"
git fetch -q origin main
NEW="$(git rev-parse origin/main)"
if [ "$OLD" = "$NEW" ]; then
  ok "이미 최신입니다 ($(git log -1 --format='%h %s'))"
  [ "$FORCE" -eq 1 ] || { echo "  (그래도 재시작까지 하려면 --force)"; exit 0; }
  CHANGED=""
else
  git merge-base --is-ancestor "$OLD" "$NEW" \
    || die "서버 커밋이 origin/main 에 없습니다 (fast-forward 불가). 직접 확인하세요: git log --oneline -5"
  git merge -q --ff-only "$NEW"
  ok "받은 커밋:"
  git log --format='      %h %an  %s' "$OLD..$NEW"
  CHANGED="$(git diff --name-only "$OLD" "$NEW")"
  DONE+=("코드 $(git rev-parse --short "$OLD") → $(git rev-parse --short "$NEW")")
fi
changed() { [ "$FORCE" -eq 1 ] || printf '%s\n' "$CHANGED" | grep -q "$1"; }

# ---------- 3. 패키지 ----------
if printf '%s\n' "$CHANGED" | grep -qx 'requirements.txt'; then
  say "requirements.txt 변경 → pip install"
  "$REPO/.venv/bin/pip" install -q -r requirements.txt
  ok "패키지 설치 완료"; DONE+=("pip install")
fi

# ---------- 4. DB (항상, trp 계정으로) ----------
say "DB 초기화/마이그레이션 (initdb)"
"$REPO/deploy/cli.sh" initdb
DONE+=("initdb")

# ---------- 5. systemd ----------
if changed '^deploy/systemd/'; then
  RELOAD=0
  for f in deploy/systemd/*.service deploy/systemd/*.timer; do
    [ -f "$f" ] || continue
    dst="/etc/systemd/system/$(basename "$f")"
    if [ ! -f "$dst" ]; then
      b="$(basename "$f")"
      if [ "${b%.service}" != "$b" ] && [ -f "deploy/systemd/${b%.service}.timer" ]; then
        # 타이머가 부르는 서비스 = 복사만 (enable --now 하면 지금 바로 한 번 돌아감)
        warn "$b 는 아직 설치 안 됨 — 필요하면: cp $REPO/$f /etc/systemd/system/ (타이머가 부름 — enable 안 함)"
      else
        warn "$b 는 아직 설치 안 됨 — 필요하면: cp $REPO/$f /etc/systemd/system/ && systemctl daemon-reload && systemctl enable --now $b"
      fi
    elif ! cmp -s "$f" "$dst"; then
      cp "$f" "$dst"; RELOAD=1; ok "$(basename "$f") 갱신"
    fi
  done
  if [ "$RELOAD" -eq 1 ]; then
    systemctl daemon-reload; ok "systemctl daemon-reload"; DONE+=("systemd 갱신")
  fi
fi

# ---------- 6. Caddy ----------
CF=/etc/caddy/Caddyfile
if command -v caddy >/dev/null 2>&1 && [ -f "$CF" ] && ! cmp -s deploy/caddy/Caddyfile "$CF"; then
  say "Caddyfile 변경 → 적용"
  BAK="$CF.bak.$(date +%Y%m%d%H%M%S)"
  cp "$CF" "$BAK"
  cp deploy/caddy/Caddyfile "$CF"
  if caddy validate --config "$CF" >/dev/null 2>&1; then
    systemctl reload caddy; ok "caddy reload (이전 설정: $BAK)"; DONE+=("Caddy 갱신")
  else
    cp "$BAK" "$CF"
    caddy validate --config deploy/caddy/Caddyfile 2>&1 | tail -5 || true
    warn "새 Caddyfile 검사 실패 → 원래 설정으로 되돌림 (Caddy 는 그대로 동작 중)"
  fi
fi

# ---------- 7. .env 새 항목 ----------
# (.env.example 이 이번에 바뀌었을 때만 — 일부러 비워 둔 키(실계좌 키 등)를 매번 알리지 않게)
if printf '%s\n' "$CHANGED" | grep -qx '.env.example' && [ -f .env ]; then
  MISSING="$(comm -23 <(grep -oE '^[A-Z_][A-Z0-9_]*=' .env.example | sort -u) \
                      <(grep -oE '^[A-Z_][A-Z0-9_]*=' .env | sort -u) | tr -d '=' | tr '\n' ' ')"
  [ -n "$MISSING" ] && warn ".env 에 없는 항목 (.env.example 참고, 필요하면 직접 추가): $MISSING"
fi

# ---------- 8. 재시작 + 확인 ----------
say "웹서버 재시작 (trp-web)"
systemctl restart trp-web
CODE=000
for _ in $(seq 1 20); do
  sleep 1
  CODE="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8777/login || true)"
  [ "$CODE" = "200" ] && break
done
if [ "$CODE" != "200" ]; then
  journalctl -u trp-web -n 30 --no-pager || true
  echo
  echo "되돌리기: cd $REPO && git reset --hard $(git rev-parse --short "$OLD") && deploy/cli.sh initdb && systemctl restart trp-web"
  die "웹서버가 응답하지 않습니다 (HTTP $CODE). 위 로그를 확인하세요."
fi
ok "응답 확인 (HTTP 200)"; DONE+=("trp-web 재시작")

echo
say "완료: ${DONE[*]}"
[ "$OLD" != "$NEW" ] && echo "  문제가 생기면 되돌리기: cd $REPO && git reset --hard $(git rev-parse --short "$OLD") && deploy/cli.sh initdb && systemctl restart trp-web"
exit 0
