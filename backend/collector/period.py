"""주봉·월봉 = 일봉을 묶어 계산 (키움 호출 없음).

- 시가=첫 거래일 시가, 고가=최고, 저가=최저, 종가=마지막 거래일 종가,
  거래량·거래대금=합계.
- date = 그 주(월)의 첫 거래일 (차트 시간축 키).
- is_final = 구성 일봉이 전부 확정 + 그 주(월)가 이미 끝남.
- 종목 단위로 전체를 다시 만든다(10년치 주봉 ~520행이라 빠르고, 수정주가·
  과거 보충도 자동 반영). 지표(ATR14·trend110)도 같이 계산.
"""
from datetime import datetime, timedelta

from . import session
from .indicators import ATR_PERIOD, TREND_WINDOW, _trend110, _true_range

TFS = ("W", "M")


def _key_end(tf: str, d: str) -> tuple[str, str]:
    """일봉 날짜 → (기간 키, 기간 마지막 달력일 YYYYMMDD)."""
    dt = datetime.strptime(d, "%Y%m%d")
    if tf == "W":
        mon = dt - timedelta(days=dt.weekday())
        return mon.strftime("%Y%m%d"), (mon + timedelta(days=4)).strftime("%Y%m%d")
    nxt = (dt.replace(day=28) + timedelta(days=4)).replace(day=1)
    return d[:6], (nxt - timedelta(days=1)).strftime("%Y%m%d")


def aggregate(daily: list, tf: str, confirmable: str) -> list[dict]:
    """daily: 날짜순 일봉 행(date,open,high,low,close,volume,trade_value,is_final)."""
    out: list[dict] = []
    cur_key = None
    for b in daily:
        key, end = _key_end(tf, b["date"])
        if key != cur_key:
            cur_key = key
            out.append({"date": b["date"], "open": b["open"], "high": b["high"],
                        "low": b["low"], "close": b["close"], "volume": 0,
                        "trade_value": 0, "_final": True, "_end": end})
        p = out[-1]
        p["high"] = max(p["high"], b["high"])
        p["low"] = min(p["low"], b["low"])
        p["close"] = b["close"]
        p["volume"] += b["volume"] or 0
        p["trade_value"] += b["trade_value"] or 0
        p["_final"] = p["_final"] and bool(b["is_final"])
    for p in out:
        p["is_final"] = 1 if p.pop("_final") and p.pop("_end") <= confirmable else 0
        p.pop("_end", None)
    _indicators(out)
    return out


def _indicators(bars: list[dict]) -> None:
    prev_close, prev_atr, buf = None, None, []
    for i, b in enumerate(bars):
        trv = _true_range(b["high"], b["low"], prev_close)
        atr = None
        if prev_atr is not None:
            atr = (prev_atr * (ATR_PERIOD - 1) + trv) / ATR_PERIOD
        else:
            buf.append(trv)
            if len(buf) >= ATR_PERIOD:
                atr = sum(buf[-ATR_PERIOD:]) / ATR_PERIOD
        if atr is not None:
            prev_atr = atr
        b["atr14"] = atr
        b["trend110"] = _trend110(bars, i) if i + 1 >= TREND_WINDOW else None
        prev_close = b["close"]


def rebuild_period_bars(conn, code: str) -> int:
    """한 종목의 주봉·월봉을 일봉에서 다시 만든다. 저장 행 수 반환."""
    daily = [dict(r) for r in conn.execute(
        "SELECT date,open,high,low,close,volume,trade_value,is_final "
        "FROM daily_bars WHERE code=? ORDER BY date", (code,))]
    conn.execute("DELETE FROM period_bars WHERE code=?", (code,))
    confirmable = session.confirmable_through()
    n = 0
    for tf in TFS:
        rows = aggregate(daily, tf, confirmable)
        conn.executemany(
            "INSERT INTO period_bars(code,tf,date,open,high,low,close,volume,"
            "trade_value,is_final,atr14,trend110) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            [(code, tf, p["date"], p["open"], p["high"], p["low"], p["close"],
              p["volume"], p["trade_value"], p["is_final"], p["atr14"],
              p["trend110"]) for p in rows])
        n += len(rows)
    conn.commit()
    return n


def rebuild_all(conn, codes: list[str] | None = None) -> int:
    if codes is None:
        codes = [r[0] for r in conn.execute("SELECT DISTINCT code FROM daily_bars")]
    total = len(codes)
    for i, code in enumerate(codes, 1):
        rebuild_period_bars(conn, code)
        if i % 500 == 0 or i == total:
            print(f"[period] 주봉·월봉 {i}/{total}종목")
    return total
