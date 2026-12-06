"""테마 지수 (명세서 4장). 판단 층 — 순수 계산.

I_t = I_{t-1} × (1 + Σ w_{i,t-1} × r_{i,t}),  I_0 = base
비중 = 전일 시가총액 × 순수도 (상한 cap, 넘치는 비중은 나머지에 비례 배분, 반복).
종목 수 × cap < 1 이면 동일가중.
"""


def cap_weights(raw: dict, cap: float) -> dict:
    """raw = {종목: 시총×순수도}. 상한 cap 을 반복 적용한 비중 (합 1)."""
    items = {k: float(v) for k, v in raw.items() if v and v > 0}
    n = len(items)
    if n == 0:
        return {}
    if n * cap < 1 - 1e-12:
        return {k: 1.0 / n for k in items}
    fixed: set = set()
    while True:
        rest = [k for k in items if k not in fixed]
        remain = 1.0 - cap * len(fixed)
        base = sum(items[k] for k in rest)
        w = {k: cap for k in fixed}
        w.update({k: remain * items[k] / base for k in rest})
        over = [k for k in rest if w[k] > cap + 1e-12]
        if not over:
            return w
        fixed.update(over)


def build_index(dates: list, close: dict, high: dict, low: dict, weight_base: dict,
                cap: float, base: float = 1000.0, equal: bool = False) -> list:
    """테마 지수 시계열.

    close/high/low = {code: {date: 값}}, weight_base = {code: {date: 시총×순수도}}
    반환: [(date, I, H, L, n_members)] — 그날 전일·당일 가격이 모두 있는 종목만 (거래정지 종목은 그날 빠지고
    나머지 비중을 다시 맞춘다. 재개일 수익률은 정지 전 마지막 종가 대비).
    고가·저가는 각 종목 고가/전일종가·저가/전일종가의 같은 비중 가중평균 (근사, 4.5).
    """
    out = []
    level = base
    last_close: dict = {}   # 종목별 마지막으로 거래된 종가 (정지 후 재개 대비)
    for i, d in enumerate(dates):
        if i == 0:
            for c, s in close.items():
                if d in s:
                    last_close[c] = s[d]
            out.append((d, level, level, level, len(last_close)))
            continue
        raw = {}
        for c, s in close.items():
            if d in s and c in last_close and last_close[c] > 0:
                if equal:
                    raw[c] = 1.0
                else:
                    wb = weight_base.get(c, {})
                    prev_d = dates[i - 1]
                    v = wb.get(prev_d)
                    if v is None:   # 전일 정지 → 마지막 거래일 시총
                        v = last_close[c] * (wb.get(d, 0) / s[d] if s[d] else 0)
                    raw[c] = v
        w = cap_weights(raw, cap) if not equal else ({k: 1.0 / len(raw) for k in raw} if raw else {})
        if not w:
            out.append((d, level, level, level, 0))
        else:
            r = sum(w[c] * (close[c][d] / last_close[c] - 1) for c in w)
            hi = sum(w[c] * (high[c].get(d, close[c][d]) / last_close[c]) for c in w)
            lo = sum(w[c] * (low[c].get(d, close[c][d]) / last_close[c]) for c in w)
            prev = level
            level = prev * (1 + r)
            out.append((d, level, max(prev * hi, level), min(prev * lo, level), len(w)))
        for c, s in close.items():
            if d in s:
                last_close[c] = s[d]
    return out
