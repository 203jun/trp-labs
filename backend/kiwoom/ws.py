"""키움 WebSocket 헬퍼 (조건검색 + 실시간 시세 조회. 매매 없음).

흐름: connect → LOGIN(token) → CNSRLST / CNSRREQ (조건검색)
                             → REG / REMOVE (실시간 체결 구독)
서버가 보내는 PING 은 그대로 echo 해야 연결이 유지된다.
"""
import asyncio
import contextlib
import json

import websockets

from .. import settings
from . import tr
from .client import fresh_token, is_token_invalid

# 조건검색 결과 종목의 FID 필드
FID_CODE = "9001"   # 종목코드 (앞에 A/J 등 시장구분 문자)
FID_NAME = "302"    # 종목명
FID_PRICE = "10"    # 현재가 (조건검색 결과, 부호 없는 0채움 문자열)


def clean_code(raw: str) -> str:
    """'A013120' → '013120' (앞 시장구분 문자 제거, 끝 6자리). '005930_AL'·'005930_NX' → '005930'."""
    s = str(raw or "").strip().split("_")[0]
    return s[-6:] if len(s) >= 6 else s


class KiwoomWS:
    def __init__(self, token: str):
        self._token = token
        self._ws = None

    async def __aenter__(self):
        for attempt in range(2):
            self._ws = await websockets.connect(
                settings.KIWOOM_WS_URL, ping_interval=None, open_timeout=10)
            await self._ws.send(json.dumps({"trnm": "LOGIN", "token": self._token}))
            msg = await self._recv_until("LOGIN")
            if str(msg.get("return_code")) in ("0", "None"):
                return self
            await self._ws.close()
            if attempt == 0 and is_token_invalid(msg.get("return_msg")):
                # 토큰 무효(8005) → 새 토큰으로 1회 재접속
                self._token = await asyncio.to_thread(fresh_token, self._token)
                continue
            raise RuntimeError(f"WS LOGIN 실패: {msg.get('return_msg')}")

    async def __aexit__(self, *exc):
        if self._ws:
            await self._ws.close()

    async def _recv_until(self, trnm: str, timeout: float = 15) -> dict:
        """지정 trnm 응답이 올 때까지 수신. PING 은 echo."""
        loop_deadline = asyncio.get_event_loop().time() + timeout
        while True:
            remaining = loop_deadline - asyncio.get_event_loop().time()
            if remaining <= 0:
                raise asyncio.TimeoutError(f"{trnm} 응답 시간초과")
            raw = await asyncio.wait_for(self._ws.recv(), timeout=remaining)
            msg = json.loads(raw)
            if msg.get("trnm") == "PING":
                await self._ws.send(raw)
                continue
            if msg.get("trnm") == trnm:
                return msg

    async def condition_list(self) -> list[tuple[str, str]]:
        """[(seq, name), ...] 반환."""
        await self._ws.send(json.dumps({"trnm": "CNSRLST"}))
        msg = await self._recv_until("CNSRLST")
        return [(str(item[0]), item[1]) for item in msg.get("data", [])]

    async def condition_results(self, seq: str) -> list[dict]:
        """조건식 결과 종목 [{code, name, price}, ...] (스냅샷). price = 현재가(원, 없으면 None).

        키움은 CNSRREQ 요청마다 빈 ACK(seq=None)를 먼저 보내고 실제 데이터를
        seq 를 담아 뒤에 보낸다. 응답 seq 가 요청 seq 와 일치할 때까지 읽는다.
        """
        seq = str(seq)
        await self._ws.send(json.dumps({
            "trnm": "CNSRREQ", "seq": seq,
            "search_type": "0", "stex_tp": "K"}))
        msg = None
        for _ in range(6):  # ACK 등 앞선 메시지 건너뛰기
            m = await self._recv_until("CNSRREQ")
            if str(m.get("seq")) == seq:
                msg = m
                break
        # 실패를 '종목 없음(빈 목록)'으로 돌려주지 않는다 — 화면이 '포착 없음'으로 오인했다
        if msg is None:
            raise RuntimeError(f"조건식 {seq} 응답을 받지 못했습니다")
        if str(msg.get("return_code")) not in ("0", "None"):
            raise RuntimeError(f"조건식 {seq} 조회 실패: {msg.get('return_msg')}")
        out = []
        for row in (msg.get("data") or []):
            code = clean_code(row.get(FID_CODE))
            if code:
                p = str(row.get(FID_PRICE) or "").lstrip("+-").lstrip("0")
                out.append({"code": code, "name": row.get(FID_NAME, ""),
                            "price": int(p) if p.isdigit() else None})
        return out


class RealtimeQuotes:
    """실시간 체결(0B) 구독. 조회 전용 — 주문/매매 trnm 은 쓰지 않는다.

    한 연결을 계속 유지하면서 구독 종목만 REG/REMOVE 로 갈아끼운다.
    끊기면 지수 백오프로 재접속하고 구독 목록을 그대로 복구한다.

    on_tick(code, dict) 콜백으로 값을 넘긴다. 값은 문자열이며 부호(+/-)가
    붙어 있어 소비하는 쪽에서 정규화한다.
    """

    GRP_NO = "1"
    RECONNECT_MAX = 30.0

    def __init__(self, token_provider, on_tick):
        self._token_provider = token_provider  # () -> str (만료 시 재발급 포함)
        self._on_tick = on_tick
        self._codes: set[str] = set()
        self._ws = None
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._stop = False
        self.connected = False
        self.last_error: str | None = None
        self._bad_token: str | None = None  # 8005 로 거부된 토큰

    # ---------- 수명주기 ----------

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop = False
            self._task = asyncio.create_task(self._run(), name="kiwoom-realtime")

    async def stop(self) -> None:
        self._stop = True
        if self._ws:
            with contextlib.suppress(Exception):
                await self._ws.close()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        self.connected = False

    async def _run(self) -> None:
        delay = 1.0
        while not self._stop:
            try:
                await self._session()
                delay = 1.0  # 정상 종료 → 백오프 초기화
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {e}"
                self.connected = False
                print(f"[realtime] 연결 끊김({self.last_error}), "
                      f"{delay:.0f}s 후 재시도")
                await asyncio.sleep(delay)
                delay = min(delay * 2, self.RECONNECT_MAX)

    async def _session(self) -> None:
        if self._bad_token:
            token = await asyncio.to_thread(fresh_token, self._bad_token)
            self._bad_token = None
        else:
            token = await asyncio.to_thread(self._token_provider)
        async with websockets.connect(settings.KIWOOM_WS_URL,
                                     ping_interval=None,
                                     open_timeout=10) as ws:
            self._ws = ws
            await ws.send(json.dumps({"trnm": "LOGIN", "token": token}))
            # LOGIN 응답을 받기 전에 REG 를 보내면 거부된다 → 먼저 대기
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=15)
                msg = json.loads(raw)
                if msg.get("trnm") == "PING":
                    await ws.send(raw)
                    continue
                if msg.get("trnm") == "LOGIN":
                    if str(msg.get("return_code")) not in ("0", "None"):
                        if is_token_invalid(msg.get("return_msg")):
                            self._bad_token = token  # 다음 재접속은 새 토큰으로
                        raise RuntimeError(
                            f"WS LOGIN 실패: {msg.get('return_msg')}")
                    break
            self.connected = True
            self.last_error = None
            print("[realtime] 키움 WS 연결됨")
            # 재접속이면 기존 구독 복구
            if self._codes:
                await self._send_reg(sorted(self._codes), refresh="1")
            async for raw in ws:
                msg = json.loads(raw)
                trnm = msg.get("trnm")
                if trnm == "PING":
                    await ws.send(raw)
                    continue
                if trnm == "REAL":
                    self._dispatch(msg)
        self._ws = None
        self.connected = False

    def _dispatch(self, msg: dict) -> None:
        for item in (msg.get("data") or []):
            if item.get("type") != tr.REALTIME_TYPE_TRADE:
                continue
            code = clean_code(item.get("item"))
            values = item.get("values") or {}
            if code and values:
                try:
                    self._on_tick(code, values)
                except Exception as e:
                    print(f"[realtime] tick 처리 실패 {code}: {e}")

    # ---------- 구독 ----------

    async def _send_reg(self, codes: list[str], refresh: str) -> None:
        """refresh='1' = 기존 등록 유지하며 추가, '0' = 이 목록으로 교체."""
        if not codes or not self._ws:
            return
        await self._ws.send(json.dumps({
            "trnm": "REG", "grp_no": self.GRP_NO, "refresh": refresh,
            "data": [{"item": [c + tr.LIVE_SUFFIX for c in codes], "type": [tr.REALTIME_TYPE_TRADE]}]}))

    async def subscribe(self, code: str) -> None:
        async with self._lock:
            if code in self._codes:
                return
            self._codes.add(code)
            if self.connected:
                await self._send_reg([code], refresh="1")

    async def unsubscribe(self, code: str) -> None:
        async with self._lock:
            if code not in self._codes:
                return
            self._codes.discard(code)
            if self.connected and self._ws:
                await self._ws.send(json.dumps({
                    "trnm": "REMOVE", "grp_no": self.GRP_NO,
                    "data": [{"item": [code + tr.LIVE_SUFFIX],
                              "type": [tr.REALTIME_TYPE_TRADE]}]}))

    @property
    def codes(self) -> set[str]:
        return set(self._codes)
