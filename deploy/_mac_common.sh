# macOS/Linux 실행 스크립트 공통부 (source 해서 사용)
# - 프로젝트 루트로 이동, logs/ 생성, 파이썬(.venv 우선, 3.10+) 선택
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1
mkdir -p logs
export PYTHONIOENCODING=utf-8
export PYTHONUNBUFFERED=1   # tee 로 로그를 바로바로 보이게

if [ -x "$ROOT/.venv/bin/python" ]; then
  PY="$ROOT/.venv/bin/python"
else
  PY="$(command -v python3)"
fi
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  echo "Python 3.10 이상이 필요합니다 (현재: $("$PY" --version 2>&1))." >&2
  echo "  brew install python@3.12 && /opt/homebrew/bin/python3.12 -m venv .venv \\" >&2
  echo "    && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi
if [ ! -f "$ROOT/.env" ]; then
  echo ".env 가 없습니다. cp .env.example .env 후 키움 모의키·TRP_SEED_USERS 를 입력하세요." >&2
  exit 1
fi
