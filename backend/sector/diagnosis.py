"""하락 원인 진단 A/B (명세서 8.4). 판단 층 — 순수 계산.

C(주도 교체)·D(시장 하락)는 7장에서 매일 계산돼 있고, 여기서는 종목 단위 A·B 만 판정한다.
"""


def triggered(close: float, h: float, atr: float | None, cfg: dict) -> bool:
    t = cfg["trigger"]
    by_atr = atr is not None and close <= h - t["atr_mult"] * atr
    return by_atr or close <= h * (1 - t["pct"])


def diagnose(close: float, h: float, atr: float | None, *, theme_dd: float | None,
             rel_below_ema: bool | None, theme_state: str | None, theme_rank_ok: bool,
             tvs_keep_ok: bool, theme_above_ma50: bool, d_on: bool, cfg: dict) -> str | None:
    """발동 기준 미달이면 None, 아니면 'A' / 'B' / '불명'."""
    if not triggered(close, h, atr, cfg):
        return None
    a = cfg["A"]
    stock_dd = 1 - close / h
    tdd = max(theme_dd if theme_dd is not None else 0.0, a["min_theme_dd"])
    is_a = (stock_dd >= a["relative_dd_mult"] * tdd
            and bool(rel_below_ema)
            and theme_state in ("주도", "후보"))
    if is_a:
        return "A"
    is_b = (theme_state is not None and theme_rank_ok and tvs_keep_ok and theme_above_ma50
            and not d_on and theme_state != "이탈")
    return "B" if is_b else "불명"
