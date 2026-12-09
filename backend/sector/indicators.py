"""지표 계산 도구 (명세서 1·5장). 판단 층 — 순수 계산. 기간은 '봉 개수'.

모든 함수는 같은 길이의 리스트를 돌려주고, 계산할 수 없는 자리는 None.
"""


def sma(xs: list, n: int) -> list:
    out, s, q = [], 0.0, []
    for x in xs:
        if x is None:
            out.append(None); continue
        q.append(x); s += x
        if len(q) > n:
            s -= q.pop(0)
        out.append(s / n if len(q) == n else None)
    return out


def ema(xs: list, n: int) -> list:
    """α = 2/(n+1), 시작값 = 처음 n개(None 제외)의 단순평균."""
    a = 2.0 / (n + 1)
    out, seed, cur = [], [], None
    for x in xs:
        if x is None:
            out.append(cur if cur is not None else None)
            continue
        if cur is None:
            seed.append(x)
            if len(seed) == n:
                cur = sum(seed) / n
            out.append(cur)
        else:
            cur = a * x + (1 - a) * cur
            out.append(cur)
    return out


def true_range(high: list, low: list, close: list) -> list:
    out = []
    for i in range(len(close)):
        h, l = high[i], low[i]
        if h is None or l is None:
            out.append(None); continue
        if i == 0 or close[i - 1] is None:
            out.append(h - l)
        else:
            pc = close[i - 1]
            out.append(max(h - l, abs(h - pc), abs(l - pc)))
    return out


def atr(high: list, low: list, close: list, n: int) -> list:
    """TR 의 최근 n일 단순평균. n일 미만이면 None (판정에 쓰지 않음)."""
    return sma(true_range(high, low, close), n)


def lag(xs: list, k: int) -> list:
    return [None] * k + xs[:-k] if k > 0 else list(xs)


def rolling_sum(xs: list, n: int) -> list:
    out = []
    for i in range(len(xs)):
        win = xs[max(0, i - n + 1): i + 1]
        out.append(sum(win) if len(win) == n and all(v is not None for v in win) else None)
    return out


def rolling_max(xs: list, n: int) -> list:
    out = []
    for i in range(len(xs)):
        win = [v for v in xs[max(0, i - n + 1): i + 1] if v is not None]
        out.append(max(win) if len(win) == n else None)
    return out


def streak(flags: list) -> list:
    """연속으로 참인 날 수."""
    out, c = [], 0
    for f in flags:
        c = c + 1 if f else 0
        out.append(c)
    return out


def ratio(a, b):
    return a / b if a is not None and b not in (None, 0) else None


def returns(xs: list) -> list:
    return [None] + [ratio(xs[i], xs[i - 1]) - 1 if ratio(xs[i], xs[i - 1]) is not None else None
                     for i in range(1, len(xs))]


def corr_beta(a: list, b: list) -> tuple:
    """같은 길이 수익률 두 줄의 (피어슨 상관, 베타 = cov(a,b)/var(b)). None 쌍은 버림."""
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    n = len(pairs)
    if n < 20:
        return None, None
    ma = sum(p[0] for p in pairs) / n
    mb = sum(p[1] for p in pairs) / n
    cov = sum((x - ma) * (y - mb) for x, y in pairs) / n
    va = sum((x - ma) ** 2 for x, _ in pairs) / n
    vb = sum((y - mb) ** 2 for _, y in pairs) / n
    if va <= 0 or vb <= 0:
        return None, None
    return cov / (va ** 0.5 * vb ** 0.5), cov / vb
