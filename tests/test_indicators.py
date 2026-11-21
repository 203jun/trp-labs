"""ATR14 / trend110 증분 계산 검증 (API 키 불필요).

실행: python -m tests.test_indicators
"""
import random
import sqlite3
from pathlib import Path

from backend.collector.indicators import (ATR_PERIOD, TREND_WINDOW,
                                          update_daily_indicators)

SCHEMA = Path(__file__).resolve().parent.parent / "db" / "schema.sql"


def make_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    return conn


def gen_bars(n: int, seed: int = 42) -> list[tuple]:
    rng = random.Random(seed)
    bars, close = [], 10000
    for i in range(n):
        date = f"2025{(i // 28) % 12 + 1:02d}{i % 28 + 1:02d}"
        o = close + rng.randint(-200, 200)
        h = max(o, close) + rng.randint(0, 300)
        l = min(o, close) - rng.randint(0, 300)
        c = rng.randint(l, h)
        bars.append((date, o, h, l, c, rng.randint(1000, 99999)))
        close = c
    bars.sort(key=lambda b: b[0])
    # 날짜 중복 제거 (테스트용이라 단순화)
    seen, out = set(), []
    for b in bars:
        if b[0] not in seen:
            seen.add(b[0])
            out.append(b)
    return out


def reference_atr(bars) -> dict:
    """전체 재계산 방식의 기준 ATR (증분 계산과 비교용)."""
    ref, prev_close, prev_atr, buf = {}, None, None, []
    for b in bars:
        h, l, c = b[2], b[3], b[4]
        trv = float(h - l) if prev_close is None else float(
            max(h - l, abs(h - prev_close), abs(l - prev_close)))
        if prev_atr is not None:
            prev_atr = (prev_atr * (ATR_PERIOD - 1) + trv) / ATR_PERIOD
            ref[b[0]] = prev_atr
        else:
            buf.append(trv)
            if len(buf) >= ATR_PERIOD:
                prev_atr = sum(buf) / ATR_PERIOD
                ref[b[0]] = prev_atr
        prev_close = c
    return ref


def insert(conn, code, bars):
    conn.executemany(
        "INSERT INTO daily_bars(code,date,open,high,low,close,volume,trade_value) "
        "VALUES(?,?,?,?,?,?,?,0)",
        [(code, *b) for b in bars])
    conn.commit()


def main():
    bars = gen_bars(200)
    ref = reference_atr(bars)

    # 1) 한 번에 전체 계산
    conn = make_db()
    insert(conn, "TEST", bars)
    update_daily_indicators(conn, "TEST")
    full = {r["date"]: r["atr14"] for r in conn.execute(
        "SELECT date, atr14 FROM indicators_daily WHERE code='TEST' "
        "AND atr14 IS NOT NULL")}

    # 2) 증분: 150개 먼저 → 50개 추가
    conn2 = make_db()
    insert(conn2, "TEST", bars[:150])
    update_daily_indicators(conn2, "TEST")
    conn2.executemany(
        "INSERT INTO daily_bars(code,date,open,high,low,close,volume,trade_value) "
        "VALUES(?,?,?,?,?,?,?,0)",
        [("TEST", *b) for b in bars[150:]])
    conn2.commit()
    update_daily_indicators(conn2, "TEST")
    incr = {r["date"]: r["atr14"] for r in conn2.execute(
        "SELECT date, atr14 FROM indicators_daily WHERE code='TEST' "
        "AND atr14 IS NOT NULL")}

    assert len(full) == len(ref), f"전체계산 개수 불일치: {len(full)} != {len(ref)}"
    for d, v in ref.items():
        assert abs(full[d] - v) < 1e-6, f"전체계산 ATR 불일치 @{d}"
        assert abs(incr[d] - v) < 1e-6, f"증분계산 ATR 불일치 @{d}: {incr[d]} != {v}"

    # trend110: 110번째 봉부터 존재해야 함
    trends = conn.execute(
        "SELECT date, trend110 FROM indicators_daily WHERE code='TEST' "
        "AND trend110 IS NOT NULL ORDER BY date").fetchall()
    assert len(trends) == len(bars) - TREND_WINDOW + 1, \
        f"trend110 개수: {len(trends)} != {len(bars) - TREND_WINDOW + 1}"
    assert all(r["trend110"] in (1, -1) for r in trends)

    print(f"OK - ATR {len(full)}건 전체/증분 일치, trend110 {len(trends)}건")


if __name__ == "__main__":
    main()
