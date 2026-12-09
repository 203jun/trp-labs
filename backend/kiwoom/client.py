"""키움 REST API 클라이언트 (동기).

- 접근토큰 발급/캐시/만료 자동갱신 (meta 테이블에 캐시)
- TR 요청 + 연속조회(cont-yn / next-key) 페이지네이션
- 유량 제한(초당 요청 수) + 429 백오프 재시도
"""
import json
import threading
import time
from datetime import datetime

import httpx

from .. import db, settings

TOKEN_URL = "/oauth2/token"
TOKEN_META_KEY = "kiwoom_token_mock" if settings.USE_MOCK else "kiwoom_token"

# 유량 제한: 초당 4회 (429 발생 시 백오프 재시도가 있어 안전)
# 프로세스 전체 공용 — 웹서버는 요청마다 KiwoomClient 를 새로 만들기 때문에
# 인스턴스별로 세면 동시 요청 수만큼 한도를 넘는다. (수집기 프로세스와는 별개)
MIN_INTERVAL = 1.0 / 4
_throttle_lock = threading.Lock()
_last_req_at = 0.0


class KiwoomError(RuntimeError):
    pass


def is_token_invalid(msg) -> bool:
    """키움 응답 메시지가 '토큰 무효(8005)' 인지."""
    return "8005" in str(msg or "")


def fresh_token(bad_token: str | None = None) -> str:
    """무효 판정된 토큰 대신 쓸 토큰 (블로킹 — async 에서는 to_thread 로)."""
    client = KiwoomClient()
    try:
        return client.refresh_token(bad_token)
    finally:
        client.close()


class KiwoomClient:
    def __init__(self):
        appkey = settings.KIWOOM_APPKEY.strip()
        secretkey = settings.KIWOOM_SECRETKEY.strip()
        # 키움 키는 일반적으로 수십 글자다. "**" 같은 배포용 placeholder를
        # 실제 키로 오인하면 HTTP 요청까지 간 뒤 수집기가 매번 첫 단계에서
        # 중단된다. 키 값은 절대 로그에 남기지 않는다.
        invalid_key = (
            not appkey or not secretkey
            or len(appkey) < 16 or len(secretkey) < 16
            or appkey.startswith("여기에_") or secretkey.startswith("여기에_")
        )
        if invalid_key:
            mode = "모의" if settings.USE_MOCK else "실전"
            raise KiwoomError(
                f".env의 키움 {mode} 앱키/시크릿키가 비어 있거나 placeholder입니다. "
                ".env에 키움 Open API에서 발급한 두 키를 입력한 뒤 "
                "`python -m backend.collector.cli token`으로 인증을 확인하세요."
            )
        self._http = httpx.Client(base_url=settings.KIWOOM_HOST, timeout=15)
        self._token: str | None = None
        self._token_expires: str = ""  # YYYYMMDDHHMMSS

    # ---------- 토큰 ----------

    def _load_cached_token(self) -> None:
        conn = db.connect()
        try:
            raw = db.meta_get(conn, TOKEN_META_KEY)
        finally:
            conn.close()
        if raw:
            cached = json.loads(raw)
            self._token = cached.get("token")
            self._token_expires = cached.get("expires_dt", "")

    def _save_token(self) -> None:
        conn = db.connect()
        try:
            db.meta_set(conn, TOKEN_META_KEY, json.dumps(
                {"token": self._token, "expires_dt": self._token_expires}))
            conn.commit()
        finally:
            conn.close()

    def _token_valid(self) -> bool:
        if not self._token or not self._token_expires:
            return False
        # 만료 10분 전부터 갱신
        now = datetime.now().strftime("%Y%m%d%H%M%S")
        return now < self._token_expires and (
            int(self._token_expires) - int(now) > 1000)

    def _issue_token(self) -> None:
        resp = self._http.post(TOKEN_URL, json={
            "grant_type": "client_credentials",
            "appkey": settings.KIWOOM_APPKEY,
            "secretkey": settings.KIWOOM_SECRETKEY,
        })
        data = resp.json()
        self._dump("token", {**data, "token": "***masked***"} if "token" in data else data)
        if resp.status_code != 200 or not data.get("token"):
            # 키움은 인증 오류도 HTTP 200 + return_code 3으로 돌려준다.
            # 원문만 남기면 실행자는 네트워크 성공으로 오해하기 쉽다.
            if "8001" in str(data.get("return_msg", "")):
                mode = "모의" if settings.USE_MOCK else "실전"
                key_names = (
                    "KIWOOM_MOCK_APPKEY / KIWOOM_MOCK_SECRETKEY"
                    if settings.USE_MOCK else
                    "KIWOOM_APPKEY / KIWOOM_SECRETKEY"
                )
                raise KiwoomError(
                    f"키움 {mode} API 인증 실패(8001): .env의 {key_names}가 "
                    "만료·폐기되었거나 서로 맞지 않습니다. 키움 Open API에서 "
                    "해당 환경의 키 쌍을 재발급/확인한 뒤 다시 입력하세요."
                )
            raise KiwoomError(f"토큰 발급 실패: HTTP {resp.status_code} {data}")
        self._token = data["token"]
        self._token_expires = str(data.get("expires_dt", ""))
        self._save_token()

    def ensure_token(self) -> str:
        if not self._token:
            self._load_cached_token()
        if not self._token_valid():
            self._issue_token()
        return self._token  # type: ignore[return-value]

    def refresh_token(self, bad_token: str | None = None) -> str:
        """키움이 토큰을 무효(8005) 처리했을 때 호출.

        같은 앱키로 다른 곳(서버·다른 PC·다른 프로세스)에서 토큰을 새로 받으면
        만료 전이라도 기존 토큰이 무효가 된다. 이 PC의 다른 프로세스가 이미
        새로 받아 DB에 저장해 뒀으면 그걸 쓰고, 아니면 새로 발급한다.
        """
        self._load_cached_token()
        if self._token and self._token != bad_token and self._token_valid():
            return self._token
        self._issue_token()
        return self._token  # type: ignore[return-value]

    # ---------- 요청 ----------

    def _throttle(self) -> None:
        global _last_req_at
        with _throttle_lock:
            wait = MIN_INTERVAL - (time.monotonic() - _last_req_at)
            if wait > 0:
                time.sleep(wait)
            _last_req_at = time.monotonic()

    def request(self, path: str, api_id: str, body: dict,
                cont_yn: str = "N", next_key: str = "") -> tuple[dict, str, str]:
        """TR 1회 호출. (payload, cont_yn, next_key) 반환."""
        token = self.ensure_token()
        headers = {
            "authorization": f"Bearer {token}",
            "api-id": api_id,
            "cont-yn": cont_yn,
            "next-key": next_key,
        }
        token_refreshed = False
        for attempt in range(5):
            self._throttle()
            resp = self._http.post(path, json=body, headers=headers)
            if resp.status_code == 429:
                time.sleep(1.5 * (attempt + 1))
                continue
            if resp.status_code == 401:
                # 토큰 만료 → 재발급 후 1회 재시도
                self._issue_token()
                headers["authorization"] = f"Bearer {self._token}"
                continue
            if resp.status_code != 200:
                raise KiwoomError(
                    f"{api_id} 실패: HTTP {resp.status_code} {resp.text[:300]}")
            payload = resp.json()
            self._dump(api_id, payload)
            rc = payload.get("return_code")
            if (rc not in (None, 0, "0") and not token_refreshed
                    and is_token_invalid(payload.get("return_msg"))):
                # 키움은 토큰 무효(8005)를 HTTP 200 + return_code 3 으로 준다
                token_refreshed = True
                token = self.refresh_token(token)
                headers["authorization"] = f"Bearer {token}"
                continue
            if rc not in (None, 0, "0"):
                raise KiwoomError(
                    f"{api_id} 오류: return_code={rc} {payload.get('return_msg')}")
            return (payload,
                    resp.headers.get("cont-yn", "N"),
                    resp.headers.get("next-key", ""))
        raise KiwoomError(f"{api_id} 재시도 초과 (rate limit)")

    def request_all(self, path: str, api_id: str, body: dict,
                    list_keys: tuple, max_pages: int = 200,
                    stop_fn=None) -> list[dict]:
        """연속조회로 전체 페이지 수집.

        stop_fn(rows_of_page) -> True 면 이후 페이지 중단 (증분 수집용).
        """
        from . import tr as trmod
        all_rows: list[dict] = []
        cont, nkey = "N", ""
        for _ in range(max_pages):
            payload, cont, nkey = self.request(path, api_id, body, cont, nkey)
            rows = trmod.pick_list(payload, list_keys)
            all_rows.extend(rows)
            if stop_fn and rows and stop_fn(rows):
                break
            if cont != "Y" or not nkey:
                break
        return all_rows

    # ---------- 디버그 ----------

    def _dump(self, name: str, payload: dict) -> None:
        if not settings.DEBUG_DUMP:
            return
        settings.DEBUG_DUMP_DIR.mkdir(exist_ok=True)
        ts = datetime.now().strftime("%H%M%S_%f")
        p = settings.DEBUG_DUMP_DIR / f"{name}_{ts}.json"
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2)[:200_000],
                     encoding="utf-8")

    def close(self) -> None:
        self._http.close()
