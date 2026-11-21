"""파생 지표 증분 계산.

원칙(사양): 한 번 계산한 값은 저장하고, 신규 봉만 계산한다.

- ATR14: Wilder 방식. TR = max(H-L, |H-prevC|, |L-prevC|),
  최초 ATR = 14개 TR 단순평균, 이후 ATR = (prevATR*13 + TR) / 14
- trend110: 최근 110봉 기준 추세 판정 (M4에서 사용).
  라인1 = 첫봉 시가↔끝봉 종가, 라인2 = 최고점↔최저점, 라인3 = 두 라인의 평균.
  라인3의 끝값 > 시작값이면 상승(1), 아니면 하락(-1).
"""
import sqlite3

ATR_PERIOD = 14
TREND_WINDOW = 110


def _true_range(h: int, l: int, prev_close: int | None) -> float:
    if prev_close is None:
        return float(h - l)
    return float(max(h - l, abs(h - prev_close), abs(l - prev_close)))


def update_daily_indicators(conn: sqlite3.Connection, code: str) -> int:
    """확정 봉(is_final=1)만으로 계산한다.

    장중 잠정 봉으로 계산하면 그 값이 done 집합에 들어가 확정 후에도
    재계산되지 않는다(아래 `k not in done` 가드). 잠정 구간은 지표 없이
    두고, 확정된 뒤에 계산한다.
    """
    return _update_indicators(
        conn, code,
        bars_sql="SELECT date AS k, open, high, low, close FROM daily_bars "
                 "WHERE code=? AND is_final=1 ORDER BY date",
        ind_table="indicators_daily", key_col="date")


def update_minute_indicators(conn: sqlite3.Connection, code: str) -> int:
    return _update_indicators(
        conn, code,
        bars_sql="SELECT dt AS k, open, high, low, close FROM minute_bars "
                 "WHERE code=? ORDER BY dt",
        ind_table="indicators_minute", key_col="dt")


def _update_indicators(conn: sqlite3.Connection, code: str,
                       bars_sql: str, ind_table: str, key_col: str) -> int:
    bars = conn.execute(bars_sql, (code,)).fetchall()
    if not bars:
        return 0

    done = {r[0] for r in conn.execute(
        f"SELECT {key_col} FROM {ind_table} WHERE code=?", (code,))}

    # 마지막 저장된 ATR 이어받기 (증분 계산)
    last = conn.execute(
        f"SELECT {key_col} AS k, atr14 FROM {ind_table} "
        f"WHERE code=? AND atr14 IS NOT NULL ORDER BY {key_col} DESC LIMIT 1",
        (code,)).fetchone()
    prev_atr = last["atr14"] if last else None
    resume_key = last["k"] if last else ""

    inserted = 0
    prev_close: int | None = None
    tr_buffer: list[float] = []  # 최초 ATR(단순평균)용

    for i, b in enumerate(bars):
        k = b["k"]
        if k <= resume_key:
            prev_close = b["close"]
            continue
        trv = _true_range(b["high"], b["low"], prev_close)
        atr: float | None = None
        if prev_atr is not None:
            atr = (prev_atr * (ATR_PERIOD - 1) + trv) / ATR_PERIOD
        else:
            tr_buffer.append(trv)
            if len(tr_buffer) >= ATR_PERIOD:
                atr = sum(tr_buffer[-ATR_PERIOD:]) / ATR_PERIOD
        if atr is not None:
            prev_atr = atr

        trend = _trend110(bars, i) if i + 1 >= TREND_WINDOW else None

        if k not in done:
            conn.execute(
                f"INSERT OR REPLACE INTO {ind_table}(code,{key_col},atr14,trend110) "
                "VALUES(?,?,?,?)",
                (code, k, atr, trend))
            inserted += 1
        prev_close = b["close"]

    if inserted:
        conn.commit()
    return inserted


def _trend110(bars, end_idx: int) -> int:
    """end_idx 봉 기준 직전 110봉의 추세 판정 (1=상승, -1=하락)."""
    window = bars[end_idx - TREND_WINDOW + 1: end_idx + 1]
    first, last_b = window[0], window[-1]
    # 라인1: 첫봉 시가 → 끝봉 종가
    l1_s, l1_e = first["open"], last_b["close"]
    # 라인2: 최고점 → 최저점 (시간순 위치 기준으로 시작/끝 값 결정)
    hi_i = max(range(len(window)), key=lambda j: window[j]["high"])
    lo_i = min(range(len(window)), key=lambda j: window[j]["low"])
    hi_v, lo_v = window[hi_i]["high"], window[lo_i]["low"]
    if hi_i <= lo_i:
        l2_s, l2_e = hi_v, lo_v
    else:
        l2_s, l2_e = lo_v, hi_v
    # 라인3: 평균점 연결 → 기울기 판정
    start = (l1_s + l2_s) / 2
    end = (l1_e + l2_e) / 2
    return 1 if end > start else -1
