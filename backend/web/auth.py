"""로그인/세션 인증 (관리자·유료·무료회원).

- 비밀번호는 pbkdf2-sha256 해시로 DB(users)에 저장 (평문 저장 안 함).
- 세션은 서명된 쿠키(Starlette SessionMiddleware). 시크릿키는 설치별로
  data/secret_key 에 1회 생성·보관(git 제외 대상).
- 향후 구글 OAuth 연동을 위해 users.google_sub 컬럼을 열어둠.
"""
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


def seed_users() -> None:
    """시드 계정이 하나도 없으면 생성 (초기 부트스트랩)."""
    conn = db.connect()
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            "username TEXT PRIMARY KEY, pw_hash TEXT NOT NULL, role TEXT NOT NULL, "
            "google_sub TEXT, created_at TEXT)")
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


def authenticate(username: str, password: str) -> dict | None:
    """자격 검증 성공 시 {username, role} 반환, 실패 시 None."""
    conn = db.connect(readonly=True)
    try:
        row = conn.execute(
            "SELECT username, pw_hash, role FROM users WHERE username=?",
            (username,)).fetchone()
    finally:
        conn.close()
    if row and verify_password(password, row["pw_hash"]):
        return {"username": row["username"], "role": row["role"]}
    return None
