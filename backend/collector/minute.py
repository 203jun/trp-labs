"""분봉 수집 — TR ka10080 (1분봉).

일봉과 달리 전 종목 일괄 수집이 아니라, 사양대로 '조회 시점에 과거분 수집 후
캐시, 이후 증분'으로 동작한다. 최초 조회는 최근 며칠치만 받아오고(과도한
이력 방지), 이후 재조회 시 이미 저장된 마지막 분 이후만 증분 저장한다.
"""
from .. import db
from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient
from .indicators import update_minute_indicators

TIC_SCOPE = "1"          # 1분봉 고정 (schema PK(code,dt)에 tic_scope 구분 없음)
INITIAL_MAX_PAGES = 5     # 최초 수집 시 페이지 제한 (약 900행/페이지, 과거 며칠치)


def _price(v) -> int:
    return abs(tr.to_int(v))


def collect_minute_one(client: KiwoomClient, conn, code: str) -> int:
    """한 종목의 1분봉을 수집해 신규분/미완성분을 저장. 저장 건수 반환.

    마지막으로 저장된 1분은 '진행 중'이었을 수 있다(10:23:10에 조회하면 10:23봉은
    10초치뿐). 그 분을 건너뛰면 반쪽 봉이 영구히 남으므로, last_dt 이상은
    다시 받아 UPSERT 로 덮어쓴다.
    """
    row = conn.execute(
        "SELECT MAX(dt) AS d FROM minute_bars WHERE code=?", (code,)).fetchone()
    last_dt = row["d"] or ""

    def stop_fn(page_rows: list) -> bool:
        if not last_dt:
            return False
        oldest = tr.pick(page_rows[-1], tr.BAR_FIELDS["dt"])
        oldest12 = str(oldest)[:12] if oldest else None
        # last_dt 자체는 다시 받아야 하므로 '<' 로 비교 (기존 '<=' 는 그 분을 영구 고착)
        return bool(oldest12) and oldest12 < last_dt

    body = {"stk_cd": code, "tic_scope": TIC_SCOPE, "upd_stkpc_tp": "1"}
    # 최초 수집(캐시 없음)은 과거 이력을 무한정 받지 않도록 페이지 제한
    max_pages = 200 if last_dt else INITIAL_MAX_PAGES
    rows = client.request_all(tr.PATH_CHART, tr.TR_MINUTE_CHART, body,
                              tr.MINUTE_LIST_KEYS, max_pages=max_pages,
                              stop_fn=stop_fn)
    saved = 0
    for r in rows:
        dtv = tr.pick(r, tr.BAR_FIELDS["dt"])
        if not dtv:
            continue
        dtv = str(dtv)[:12]  # YYYYMMDDHHMMSS → YYYYMMDDHHMM
        if last_dt and dtv < last_dt:
            continue
        conn.execute(
            "INSERT INTO minute_bars"
            "(code,dt,open,high,low,close,volume,trade_value) "
            "VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(code,dt) DO UPDATE SET "
            "open=excluded.open, high=excluded.high, low=excluded.low, "
            "close=excluded.close, volume=excluded.volume, "
            "trade_value=excluded.trade_value",
            (code, dtv,
             _price(tr.pick(r, tr.BAR_FIELDS["open"])),
             _price(tr.pick(r, tr.BAR_FIELDS["high"])),
             _price(tr.pick(r, tr.BAR_FIELDS["low"])),
             _price(tr.pick(r, tr.BAR_FIELDS["close"])),
             tr.to_int(tr.pick(r, tr.BAR_FIELDS["volume"])),
             tr.to_int(tr.pick(r, tr.BAR_FIELDS["trade_value"])) * 1_000_000))
        saved += 1
    if saved:
        if last_dt:
            # 덮어쓴 분(last_dt)의 지표는 지워야 재계산된다
            # (_update_indicators 는 마지막 저장 키 이하를 건너뛴다)
            conn.execute("DELETE FROM indicators_minute WHERE code=? AND dt>=?",
                         (code, last_dt))
        conn.commit()
        update_minute_indicators(conn, code)
    return saved
