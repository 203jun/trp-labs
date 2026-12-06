"""주도점수 (명세서 6장). 판단 층 — 순수 계산."""


def percentiles(values: dict) -> dict:
    """{테마: 값} → {테마: 백분위 0~100}. 값이 클수록 1위. 동점은 평균 순위.
    백분위 = (N − 순위) / (N − 1) × 100. N < 2 면 빈 dict."""
    vals = {k: v for k, v in values.items() if v is not None}
    n = len(vals)
    if n < 2:
        return {}
    order = sorted(vals.items(), key=lambda kv: -kv[1])
    ranks = {}
    i = 0
    while i < n:
        j = i
        while j + 1 < n and order[j + 1][1] == order[i][1]:
            j += 1
        avg = (i + 1 + j + 1) / 2
        for k in range(i, j + 1):
            ranks[order[k][0]] = avg
        i = j + 1
    return {k: (n - r) / (n - 1) * 100 for k, r in ranks.items()}


def raw_score(pcts: dict, weights: dict) -> float:
    """원점수 = Σ(가중치 × 백분위) / 100. 이 날 계산 못 한 구성요소(데이터 부족)는 50(중간)으로 둔다."""
    return sum(w * (pcts.get(k) if pcts.get(k) is not None else 50.0)
               for k, w in weights.items()) / 100.0


def gated(score: float, gate_ok: bool, cap: float) -> float:
    """추세 게이트 (6.3): 진입 판정용 점수. 이탈·경고에는 쓰지 않는다."""
    return score if gate_ok else min(score, cap)


def rank_ok(rank: int, n: int, cfg_states: dict, kind: str) -> bool:
    """순위 기준. N ≥ large_n 이면 '5위 이내'→상위 1/3, '3위 이내'→상위 20% (7.1)."""
    rm = cfg_states["rank_mode"]
    if n >= rm["large_n"]:
        import math
        pct = rm["candidate_pct"] if kind == "candidate" else rm["leading_pct"]
        return rank <= max(1, math.ceil(n * pct))
    return rank <= (cfg_states["candidate"]["rank"] if kind == "candidate"
                    else cfg_states["leading"]["rank"])
