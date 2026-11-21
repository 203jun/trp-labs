"""실시간 시세 허브 (조회 전용).

웹서버 프로세스가 키움 WebSocket 한 개를 유지하고, 브라우저가 보고 있는
종목만 구독한다. 키움 실시간 등록은 종목 수 제한이 있어 전종목 구독은 불가.

- 브라우저 ↔ 서버: SSE (프론트가 빌드 없는 순수 JS이므로 EventSource가 가장 단순)
- 서버 ↔ 키움: WebSocket REG/REMOVE, 참조 카운트로 구독 관리
- 받은 체결은 메모리에 최신값으로 두고, 5초마다 오늘 일봉을 잠정(is_final=0)으로
  기록한다. 확정은 마감 후 수집기가 담당한다.
"""
import asyncio
from collections import defaultdict

from .. import db
from ..collector import session
from ..kiwoom import tr
from ..kiwoom.ws import RealtimeQuotes

# 오늘 봉 잠정 기록 주기(초). 매 체결마다 쓰면 SQLite 쓰기가 폭주한다.
FLUSH_INTERVAL = 5.0

# SSE 큐 최대 길이. 느린 클라이언트 때문에 메모리가 늘지 않게 오래된 것을 버린다.
QUEUE_MAX = 20


def _num(v) -> int:
    """'+1,234' → 1234 (부호 제거, 가격은 절대값)."""
    return abs(tr.to_int(v))


class RealtimeHub:
    def __init__(self):
        self._ws = RealtimeQuotes(self._token, self._on_tick)
        self._listeners: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._latest: dict[str, dict] = {}
        self._dirty: set[str] = set()
        self._flusher: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    # ---------- 내부 ----------

    @staticmethod
    def _token() -> str:
        """수집기와 동일한 토큰 캐시를 쓴다 (블로킹이라 to_thread 로 호출됨)."""
        from ..kiwoom.client import KiwoomClient
        client = KiwoomClient()
        try:
            return client.ensure_token()
        finally:
            client.close()

    def _on_tick(self, code: str, values: dict) -> None:
        """WS 수신 콜백 (이벤트 루프 안에서 호출됨). 절대 블로킹하지 않는다."""
        f = tr.RT_FIDS
        tick = {
            "code": code,
            # 체결 FID 에는 날짜가 없다. 프론트가 어느 봉을 갱신할지 알아야 하므로
            # 서버(KST) 날짜를 같이 실어 보낸다.
            "date": session.today_kst(),
            "time": str(values.get(f["time"], "")),
            "price": _num(values.get(f["price"])),
            "open": _num(values.get(f["open"])),
            "high": _num(values.get(f["high"])),
            "low": _num(values.get(f["low"])),
            "volume": _num(values.get(f["volume"])),
            "amount": _num(values.get(f["amount"])),
            "rate": str(values.get(f["rate"], "")).strip(),
            "change": str(values.get(f["change"], "")).strip(),
        }
        if not tick["price"]:
            return
        prev = self._latest.get(code)
        if prev:
            # 일부 체결에는 시/고/저가 비어 오므로 직전 값을 이어받는다
            for k in ("open", "high", "low"):
                if not tick[k]:
                    tick[k] = prev[k]
            tick["high"] = max(tick["high"], tick["price"])
            tick["low"] = min(tick["low"] or tick["price"], tick["price"])
        self._latest[code] = tick
        self._dirty.add(code)
        for q in list(self._listeners.get(code, ())):
            if q.full():
                try:
                    q.get_nowait()  # 가장 오래된 것 버리기
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(tick)

    # ---------- 잠정 봉 기록 ----------

    def _write_provisional(self, ticks: list[dict]) -> int:
        """블로킹 DB 쓰기 (to_thread 에서 실행)."""
        from ..collector.daily import _save_bar
        conn = db.connect()
        try:
            if not session.in_session(conn):
                return 0
            today = session.today_kst()
            n = 0
            for t in ticks:
                o = t["open"] or t["price"]
                h = max(t["high"] or t["price"], t["price"])
                l = min(t["low"] or t["price"], t["price"])
                n += _save_bar(conn, t["code"], today, o, h, l, t["price"],
                               t["volume"], t["amount"], is_final=False)
            conn.commit()
            return n
        finally:
            conn.close()

    async def _flush_loop(self) -> None:
        while True:
            await asyncio.sleep(FLUSH_INTERVAL)
            if not self._dirty:
                continue
            codes = list(self._dirty)
            self._dirty.clear()
            ticks = [self._latest[c] for c in codes if c in self._latest]
            try:
                await asyncio.to_thread(self._write_provisional, ticks)
            except Exception as e:
                print(f"[realtime] 잠정 봉 기록 실패: {e}")

    # ---------- 공개 API ----------

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._ws.start()
        if self._flusher is None or self._flusher.done():
            self._flusher = asyncio.create_task(self._flush_loop(),
                                                name="realtime-flush")

    async def stop(self) -> None:
        if self._flusher:
            self._flusher.cancel()
            self._flusher = None
        await self._ws.stop()

    async def listen(self, code: str) -> asyncio.Queue:
        """구독 시작 + 이 클라이언트용 큐 반환."""
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_MAX)
        first = not self._listeners[code]
        self._listeners[code].add(q)
        if first:
            await self._ws.subscribe(code)
        return q

    async def unlisten(self, code: str, q: asyncio.Queue) -> None:
        self._listeners[code].discard(q)
        if not self._listeners[code]:
            self._listeners.pop(code, None)
            await self._ws.unsubscribe(code)

    def snapshot(self, code: str) -> dict | None:
        return self._latest.get(code)

    def status(self) -> dict:
        return {
            "connected": self._ws.connected,
            "error": self._ws.last_error,
            "subscribed": sorted(self._ws.codes),
            "listeners": {c: len(v) for c, v in self._listeners.items()},
        }


hub = RealtimeHub()
