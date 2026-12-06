"""ATR 추적 손절 (명세서 8.3). 판단 층 — 순수 계산."""

_STATE_K = {"주도": "leading", "후보": "candidate", "중립": "neutral", "약화": "weakening"}


def k_for(theme_state: str | None, d_on: bool, a_on: bool, unclear_on: bool,
          cfg_stops: dict) -> tuple:
    """최종 k = 해당하는 값 중 최솟값 (8.3.1). (k, 출처 목록) 반환.
    관리 테마가 없거나(테마 밖) 이탈 상태면 테마 밖 값(3)을 쓴다 — 이탈은 어차피 전량 매도 신호."""
    ks = cfg_stops["k"]
    ov = cfg_stops["overlay"]
    key = _STATE_K.get(theme_state or "", "out_of_theme")
    cands = [(ks[key], f"테마 {theme_state or '밖'}")]
    if d_on:
        cands.append((ov["D"], "D 켜짐"))
    if a_on:
        cands.append((ov["A"], "A 판정"))
    if unclear_on:
        cands.append((ov["unclear"], "불명 판정"))
    k = min(c[0] for c in cands)
    return k, [c[1] for c in cands if c[0] == k]


def ratchet(stop_prev: float | None, k_prev: float | None, k: float, h: float,
            atr: float | None) -> float | None:
    """손절선 래칫 (8.3.2): 같은 k 동안은 올라가기만, k 가 바뀐 날은 새 k 로 다시 계산."""
    if atr is None:
        return stop_prev
    cand = h - k * atr
    if stop_prev is not None and k == k_prev:
        return max(stop_prev, cand)
    return cand
