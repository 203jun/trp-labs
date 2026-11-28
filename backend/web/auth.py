"""로그인/세션 인증 (관리자·유료·무료회원).

- 비밀번호는 pbkdf2-sha256 해시로 DB(users)에 저장 (평문 저장 안 함).
- 세션은 서명된 쿠키(Starlette SessionMiddleware). 시크릿키는 설치별로
  data/secret_key 에 1회 생성·보관(git 제외 대상).
- 향후 구글 OAuth 연동을 위해 users.google_sub 컬럼을 열어둠.
- 계정 관리는 CLI(`cli user-list / user-set / user-del`). .env 의 TRP_SEED_USERS 는
  계정이 하나도 없을 때 첫 계정을 만드는 용도로만 쓴다(2026-11-28).
- 세션에는 비밀번호 해시에서 딴 버전(sv)을 넣는다 → 비밀번호를 바꾸거나 계정을
  지우면 그 계정의 기존 로그인은 모두 풀린다.
- 로그인 실패가 반복되면 IP·아이디별로 잠시 막는다(무차별 대입 방지).
"""
import time
from collections import defaultdict, deque
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timezone

from .. import db, settings

_PBKDF2_ITER = 200_000

def _seed_users_from_env() -> list[tuple[str, str, str]]:
    """초기 시드 계정은 코드가 아니라 .env 의 TRP_SEED_USERS 에서 읽는다.

    형식: 아이디:비밀번호:역할 을 쉼표로 구분 (역할 = admin / paid / free)
      TRP_SEED_USERS=admin_id:admin_pw:admin,guest:guest_pw:free
    git 에 비밀번호가 남지 않게 하기 위함. 이미 DB(users)에 있는 계정은 건드리지 않는다.
    """
    out = []
    for item in os.getenv("TRP_SEED_USERS", "").split(","):
        parts = [x.strip() for x in item.split(":")]
        if len(parts) == 3 and all(parts):
            out.append((parts[0], parts[1], parts[2]))
    return out


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ITER)
    return f"pbkdf2${_PBKDF2_ITER}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iter_s, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iter_s))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except (ValueError, AttributeError):
        return False


def get_secret_key() -> str:
    """설치별 세션 서명 키. data/secret_key 에 보관, 없으면 생성."""
    path = settings.DB_PATH.parent / "secret_key"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(key, encoding="utf-8")
    return key


ROLES = ("admin", "paid", "free")


def _ensure_table(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS users ("
        "username TEXT PRIMARY KEY, pw_hash TEXT NOT NULL, role TEXT NOT NULL, "
        "google_sub TEXT, created_at TEXT)")


def seed_users() -> None:
    """계정이 하나도 없을 때만 .env 시드로 첫 계정 생성 (부트스트랩).

    예전에는 시드에 있는 아이디가 DB에 없으면 매번 만들었다 → CLI 로 지운 계정이
    재시작 때 되살아났다. 이제는 users 가 비어 있을 때만 쓴다.
    """
    conn = db.connect()
    try:
        _ensure_table(conn)
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            return
        now = datetime.now(timezone.utc).isoformat()
        for username, pw, role in _seed_users_from_env():
            exists = conn.execute(
                "SELECT 1 FROM users WHERE username=?", (username,)).fetchone()
            if not exists:
                conn.execute(
                    "INSERT INTO users(username,pw_hash,role,created_at) "
                    "VALUES(?,?,?,?)", (username, hash_password(pw), role, now))
        conn.commit()
    finally:
        conn.close()


def _session_version(pw_hash: str) -> str:
    """비밀번호 해시가 바뀌면 달라지는 짧은 값 (세션 무효화용, 해시 자체는 넣지 않음)."""
    return hashlib.sha256(pw_hash.encode()).hexdigest()[:16]


def authenticate(username: str, password: str) -> dict | None:
    """자격 검증 성공 시 세션에 넣을 {username, role, sv} 반환, 실패 시 None."""
    conn = db.connect(readonly=True)
    try:
        row = conn.execute(
            "SELECT username, pw_hash, role FROM users WHERE username=?",
            (username,)).fetchone()
    finally:
        conn.close()
    if row and verify_password(password, row["pw_hash"]):
        return {"username": row["username"], "role": row["role"],
                "sv": _session_version(row["pw_hash"])}
    return None


def session_user(sess: dict | None) -> dict | None:
    """세션 쿠키의 사용자를 DB 와 대조. 지워졌거나 비밀번호가 바뀐 계정이면 None.
    역할은 DB 값을 쓴다(역할을 바꾸면 바로 반영)."""
    if not sess or not sess.get("username"):
        return None
    conn = db.connect(readonly=True)
    try:
        row = conn.execute("SELECT username, pw_hash, role FROM users WHERE username=?",
                           (sess["username"],)).fetchone()
    finally:
        conn.close()
    if not row or sess.get("sv") != _session_version(row["pw_hash"]):
        return None
    return {"username": row["username"], "role": row["role"]}


# ---------- 계정 관리 (CLI 에서 사용) ----------

def list_users() -> list[dict]:
    conn = db.connect(readonly=True)
    try:
        return [dict(r) for r in conn.execute(
            "SELECT username, role, created_at FROM users ORDER BY username")]
    finally:
        conn.close()


def set_user(username: str, password: str, role: str) -> bool:
    """계정 생성 또는 비밀번호·역할 변경. 새로 만들었으면 True."""
    if role not in ROLES:
        raise ValueError(f"역할은 {', '.join(ROLES)} 중 하나")
    conn = db.connect()
    try:
        _ensure_table(conn)
        exists = conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone()
        if exists:
            conn.execute("UPDATE users SET pw_hash=?, role=? WHERE username=?",
                         (hash_password(password), role, username))
        else:
            conn.execute("INSERT INTO users(username,pw_hash,role,created_at) VALUES(?,?,?,?)",
                         (username, hash_password(password), role,
                          datetime.now(timezone.utc).isoformat()))
        conn.commit()
        return not exists
    finally:
        conn.close()


def delete_user(username: str) -> None:
    """계정 삭제. 마지막 관리자는 지우지 않는다(잠김 방지)."""
    conn = db.connect()
    try:
        row = conn.execute("SELECT role FROM users WHERE username=?", (username,)).fetchone()
        if not row:
            raise ValueError(f"계정 없음: {username}")
        if row["role"] == "admin" and conn.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0] <= 1:
            raise ValueError("마지막 관리자 계정은 지울 수 없습니다 (먼저 다른 관리자를 만드세요)")
        conn.execute("DELETE FROM users WHERE username=?", (username,))
        conn.commit()
    finally:
        conn.close()


# ---------- 로그인 시도 제한 (메모리, 프로세스 단위) ----------
FAIL_LIMIT = 5            # 이 횟수만큼 틀리면
FAIL_WINDOW = 10 * 60     # (최근 10분 안에)
LOCK_SECONDS = 10 * 60    # 10분 동안 막는다
_fails: dict[str, deque] = defaultdict(deque)


def _recent(key: str) -> deque:
    q, now = _fails[key], time.time()
    while q and now - q[0] > FAIL_WINDOW:
        q.popleft()
    return q


def login_blocked(keys: list[str]) -> int:
    """막혀 있으면 남은 초, 아니면 0."""
    now = time.time()
    left = 0
    for k in keys:
        q = _recent(k)
        if len(q) >= FAIL_LIMIT:
            left = max(left, int(LOCK_SECONDS - (now - q[-1])))
    return max(left, 0)


def login_failed(keys: list[str]) -> None:
    for k in keys:
        _recent(k).append(time.time())


def login_succeeded(keys: list[str]) -> None:
    for k in keys:
        _fails.pop(k, None)
