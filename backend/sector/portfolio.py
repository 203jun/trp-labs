"""보유 종목 점검 (명세서 8장, 1단계 웹 구현).

입력은 아이디별 수동 입력 3가지(종목·매수가·매수일)뿐 — 수량이 없으므로
'1/3 매도'는 지시 문구로만 보여 주고, 집중도·D 비중 상한(8.7)은 계산하지 않는다.
매수일부터 오늘까지 하루씩 되짚어(8.0 순서) 손절선·진단·오늘 할 일을 만든다.
관리 테마 = 엔진이 이 종목을 배정한 테마 (없으면 '테마 밖', k=3 + 매도 원칙만).
"""
import json

from . import hard_rules, load_config
from .diagnosis import diagnose
from .indicators import atr, ema, sma
from .scoring import rank_ok
from .stops import k_for, ratchet


def _load_theme_series(conn, theme_id):
    out = {}
    if theme_id is None:
        return out
    for r in conn.execute("SELECT date, data FROM sector_daily WHERE theme_id=? ORDER BY date", (theme_id,)):
        out[r["date"]] = json.loads(r["data"])
    return out


def analyze(conn, holding: dict, assign: dict, themes: dict, regime: dict, cfg=None) -> dict:
    cfg = cfg or load_config()
    code, bp, bd = holding["code"], holding["buy_price"], holding["buy_date"]
    bars = conn.execute("SELECT date, high, low, close FROM daily_bars WHERE code=? AND date>=? "
                        "ORDER BY date", (code, _warm_start(conn, code, bd))).fetchall()
    res = {"id": holding["id"], "username": holding["username"], "code": code,
           "name": holding.get("name"), "buy_price": bp, "buy_date": bd}
    if not bars:
        return {**res, "error": "일봉 데이터 없음"}
    dates = [b["date"] for b in bars]
    close = [b["close"] for b in bars]
    a20 = atr([b["high"] for b in bars], [b["low"] for b in bars], close, cfg["indicators"]["atr"])
    tid = assign.get(code)
    tser = _load_theme_series(conn, tid)
    # 종목/테마 지수 상대선과 그 20일 EMA (A2)
    rel = [close[i] / tser[d]["I"] if d in tser and tser[d].get("I") else None for i, d in enumerate(dates)]
    rel_e = ema(rel, cfg["diagnosis"]["A"]["rs_ema"])
    start = next((i for i, d in enumerate(dates) if d >= bd), None)
    if start is None:
        return {**res, "error": "매수일 이후 일봉 없음"}
    H = None
    theme_peak = None
    k_today, k_prev, stop = None, None, None
    a_left = unclear_left = 0
    review = {}
    events = []
    first_sell = None
    st_prev = None
    last = {}
    release = cfg["stops"]["overlay"]["release_days"]
    for i in range(start, len(dates)):
        d, c = dates[i], close[i]
        H = c if H is None else max(H, c)
        td = tser.get(d, {})
        st = td.get("state") if tid is not None else None
        rg = regime.get(d, {})
        d_on = bool(rg.get("on"))
        if td.get("I"):
            theme_peak = td["I"] if theme_peak is None else max(theme_peak, td["I"])
        theme_dd = (1 - td["I"] / theme_peak) if td.get("I") and theme_peak else None
        # 오늘 적용 k = 어제 정한 k (오늘 바뀐 k 는 다음 거래일부터, 8.0)
        if k_today is None:
            k_today, k_src = k_for(st, d_on, False, False, cfg["stops"])
        stop = ratchet(stop, k_prev, k_today, H, a20[i])
        actions = []
        # 1) 사용자 매도 원칙 (방식 1)
        hr = hard_rules.check_mode1(c, H)
        if hr:
            actions.append(("전량 매도", hr))
        # 2) 관리 테마 이탈
        if st == "이탈":
            why = "매수일에 이미 관리 테마가 이탈(쿨다운) 상태" if i == start else \
                "관리 테마 이탈" + (" (주도 교체 C)" if "X6" in (td.get("X") or []) else "")
            actions.append(("전량 매도", why))
        # 3) 오늘 약화로 바뀜 → 1/3 매도 (손절 판정보다 먼저)
        if st == "약화" and st_prev not in (None, "약화"):
            actions.append(("1/3 매도", "관리 테마가 오늘 약화로 바뀜"))
        # 4) ATR 추적 손절
        if stop is not None and c < stop:
            actions.append(("남은 물량 매도", f"종가 < ATR 손절선 (k={k_today})"))
        # 5) 하락 원인 진단 A/B
        dg = diagnose(c, H, a20[i], theme_dd=theme_dd,
                      rel_below_ema=(rel[i] is not None and rel_e[i] is not None and rel[i] < rel_e[i]),
                      theme_state=st,
                      # B: 관리 테마 순위 3위 이내 (N ≥ 15 면 상위 20%) — 신호등의 '주도' 순위 기준과 같음
                      theme_rank_ok=td.get("rank") is not None and rank_ok(
                          td["rank"], td.get("N") or 0, cfg["states"], "leading"),
                      tvs_keep_ok=(td.get("tvs_hi") or 0) >= cfg["diagnosis"]["B"]["tvs_keep"],
                      theme_above_ma50=td.get("I") is not None and td.get("ma50") is not None and td["I"] >= td["ma50"],
                      d_on=d_on, cfg=cfg["diagnosis"]) if tid is not None else None
        a_left = release if dg == "A" else max(0, a_left - 1)
        unclear_left = 0 if dg == "B" else (release if dg == "불명" else max(0, unclear_left - 1))
        # 방식 2 (shadow, 기록용)
        m2, review = hard_rules.check_mode2(c, H, dg, d_on, st == "이탈", review)
        strongest = _strongest(actions)
        if strongest and first_sell is None:
            first_sell = {"date": d, "action": strongest[0], "why": strongest[1]}
        if strongest:
            events.append({"date": d, "action": strongest[0], "why": strongest[1]})
        k_next, k_src_next = k_for(st, d_on, a_left > 0, unclear_left > 0, cfg["stops"])
        last = {"date": d, "close": c, "H": H, "atr": a20[i], "k": k_today, "k_src": k_src,
                "stop": stop, "diag": dg, "state": st, "actions": actions, "mode2": m2,
                "k_next": k_next, "k_src_next": k_src_next, "theme_dd": theme_dd, "d_on": d_on,
                "ref": bool(td.get("ref"))}
        k_prev, k_today, k_src = k_today, k_next, k_src_next
        st_prev = st
    # 저녁 손절 계획 (내일용): 실제 기준선 = max(-10% 선, 내일 k 로 계산한 ATR 손절선)
    stop_tmr = ratchet(last["stop"], last["k"], last["k_next"], last["H"], last["atr"])
    trail = hard_rules.trail_line(last["H"])
    line = max(trail, stop_tmr) if stop_tmr is not None else trail
    act = _strongest(last["actions"])
    return {**res, "theme_id": tid, "theme": themes.get(tid, {}).get("name") if tid else None,
            "date": last["date"], "close": last["close"], "ret": last["close"] / bp - 1,
            "H": last["H"], "from_high": last["close"] / last["H"] - 1, "trail": trail,
            "abs_line": hard_rules.abs_line(last["H"]), "atr": last["atr"], "k": last["k"],
            "k_src": last["k_src"], "k_next": last["k_next"], "k_src_next": last["k_src_next"],
            "stop": last["stop"], "stop_tomorrow": stop_tmr, "line_tomorrow": line,
            "line_dist": line / last["close"] - 1, "diag": last["diag"], "state": last["state"],
            "d_on": last["d_on"], "ref": last["ref"], "today": act[0] if act else "보유",
            "today_why": act[1] if act else "", "actions": last["actions"], "mode2": last["mode2"],
            "first_signal": first_sell, "events": events[-10:]}


_RANK = {"전량 매도": 3, "남은 물량 매도": 3, "1/3 매도": 2}


def _strongest(actions):
    """행동 결합 (8.5): 매도는 가장 강한 쪽이 이긴다 (전량 > 1/3 > 유지)."""
    return max(actions, key=lambda a: _RANK.get(a[0], 0)) if actions else None


def _warm_start(conn, code, bd):
    r = conn.execute("SELECT date FROM daily_bars WHERE code=? AND date<? ORDER BY date DESC "
                     "LIMIT 1 OFFSET 59", (code, bd)).fetchone()
    return r[0] if r else "19000101"
