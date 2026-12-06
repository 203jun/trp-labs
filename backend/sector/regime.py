"""시장 국면 D (명세서 7.6). 판단 층 — 순수 계산. 매일, 모든 판단보다 먼저.

D1 테마 중 지수 종가 < MA20 비율 ≥ 70%, D2 KOSPI < MA50, D3 시장 MA50 위 종목 비율 < 30%
켜짐: 3개 중 2개 이상이 2거래일 연속 / 꺼짐: 성립 1개 이하인 날이 5거래일 연속
"""
from dataclasses import dataclass


@dataclass
class RegimeState:
    on: bool = False
    on_streak: int = 0     # 성립 2개 이상 연속일
    off_streak: int = 0    # 성립 1개 이하 연속일
    since: str | None = None


def conditions(d1_ratio, kospi_close, kospi_ma50, above50, cfg: dict) -> dict:
    d1 = d1_ratio is not None and d1_ratio >= cfg["d1"]
    d2 = kospi_close is not None and kospi_ma50 is not None and kospi_close < kospi_ma50
    d3 = above50 is not None and above50 < cfg["d3"]
    return {"D1": d1, "D2": d2, "D3": d3, "cnt": int(d1) + int(d2) + int(d3)}


def step(st: RegimeState, cnt: int, cfg: dict, date: str) -> RegimeState:
    ns = RegimeState(st.on, st.on_streak, st.off_streak, st.since)
    ns.on_streak = st.on_streak + 1 if cnt >= cfg["on"]["count"] else 0
    ns.off_streak = st.off_streak + 1 if cnt <= cfg["off"]["max_count"] else 0
    if not st.on and ns.on_streak >= cfg["on"]["days"]:
        ns.on, ns.since = True, date
    elif st.on and ns.off_streak >= cfg["off"]["days"]:
        ns.on, ns.since = False, date
    return ns
