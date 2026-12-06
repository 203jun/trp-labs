"""테마 신호등 (명세서 7.1~7.5). 판단 층 — 순수 계산.

상태: 중립 / 후보 / 주도 / 약화 / 이탈
- 하루 점수로 바로 오르내리지 않고 기준을 다르게 둔다(히스테리시스).
- 급락(X4)을 빼고는 이탈 조건마다 확인 기간이 있다(조건 안의 연속일수는 엔진이 세서 넘긴다).
- 같은 날 여러 전이가 가능하면 이탈 → 약화 → 복귀 → 진입 순으로 먼저 성립한 하나만.
"""
from dataclasses import dataclass, field

NEUTRAL, CANDIDATE, LEADING, WEAK, EXIT = "중립", "후보", "주도", "약화", "이탈"


@dataclass
class ThemeState:
    state: str = NEUTRAL
    lead_streak: int = 0      # 후보 → 주도: 세 조건 연속일
    calm_days: int = 0        # 약화 중 경고 0개 연속일
    cooldown: int = 0         # 이탈 후 경과 거래일
    since: str | None = None  # 현재 상태 시작일


@dataclass
class DayInput:
    score: float              # 주도점수 (EMA)
    entry_score: float        # 게이트 적용 점수 (진입 판정용)
    gate_ok: bool
    cand_rank_ok: bool        # 순위 5위 이내 (또는 상위 1/3)
    lead_rank_ok: bool        # 순위 3위 이내 (또는 상위 20%)
    entry_threshold: float    # 70 (약세장 80)
    W: list = field(default_factory=list)   # 그날 성립한 경고 코드
    X: list = field(default_factory=list)   # 그날 성립한 이탈 코드 (X6 포함)
    rs_high20: bool = False   # RS선 20일 신고가 (약화 → 주도 복귀)


def step(st: ThemeState, d: DayInput, cfg_states: dict, date: str) -> tuple:
    """하루 전이. (새 ThemeState, 전이 이유 문자열 또는 None) 반환. st 는 바꾸지 않는다."""
    ns = ThemeState(st.state, st.lead_streak, st.calm_days, st.cooldown, st.since)
    s = st.state
    wcount = cfg_states["W"]["count"]
    reason = None

    def go(new, why):
        nonlocal reason
        ns.state, ns.since, reason = new, date, why
        ns.lead_streak = 0
        ns.calm_days = 0
        ns.cooldown = 0

    if s == EXIT:
        ns.cooldown = st.cooldown + 1
        if ns.cooldown >= cfg_states["cooldown_days"]:
            go(NEUTRAL, f"쿨다운 {cfg_states['cooldown_days']}일 경과")
        return ns, reason

    # 1) 이탈 (주도·약화에서만)
    if s in (LEADING, WEAK) and d.X:
        go(EXIT, ", ".join(d.X))
        return ns, reason
    # 2) 약화 (주도 → 약화: 경고 2개 이상)
    if s == LEADING and len(d.W) >= wcount:
        go(WEAK, ", ".join(d.W))
        return ns, reason
    # 3) 복귀 (약화 → 주도)
    if s == WEAK:
        if d.entry_score >= d.entry_threshold and d.rs_high20:
            go(LEADING, "복귀: 진입점수·RS 20일 신고가")
            return ns, reason
        ns.calm_days = st.calm_days + 1 if not d.W else 0
        if ns.calm_days >= cfg_states["weakening_to_neutral_days"]:
            go(NEUTRAL, f"경고 0개 {cfg_states['weakening_to_neutral_days']}일")
        return ns, reason
    # 4) 진입
    if s == CANDIDATE:
        if d.score < cfg_states["candidate"]["drop_score"]:
            go(NEUTRAL, f"주도점수 {d.score:.1f} < {cfg_states['candidate']['drop_score']}")
            return ns, reason
        ok = d.entry_score >= d.entry_threshold and d.lead_rank_ok and d.gate_ok
        ns.lead_streak = st.lead_streak + 1 if ok else 0
        if ns.lead_streak >= cfg_states["leading"]["confirm_days"]:
            go(LEADING, f"진입 조건 {cfg_states['leading']['confirm_days']}일 연속")
        return ns, reason
    if s == NEUTRAL:
        if d.entry_score >= d.entry_threshold and d.cand_rank_ok:
            go(CANDIDATE, f"진입점수 {d.entry_score:.1f}")
        return ns, reason
    return ns, reason


def warnings(v: dict, cfg_states: dict) -> list:
    """경고 W1~W6 (7.2). v = 그날 지표 + 연속일수."""
    W = cfg_states["W"]
    out = []
    if v.get("rsm_lt100_streak", 0) >= W["w1_days"]:
        out.append("W1")
    if v.get("score") is not None and v["score"] < W["w2"]:
        out.append("W2")
    if v.get("br50") is not None and v["br50"] < W["w3"]:
        out.append("W3")
    if v.get("tvs_hi") is not None and v["tvs_hi"] <= 1 - W["w4"]:
        out.append("W4")
    if v.get("below_ma20_streak", 0) >= W["w5_days"]:
        out.append("W5")
    if v.get("lh") is not None and v["lh"] <= W["w6"]:
        out.append("W6")
    return out


def exits(v: dict, cfg_states: dict) -> list:
    """이탈 X1~X5 (7.3). X6(주도 교체)은 rotation() 결과로 엔진이 덧붙인다."""
    X = cfg_states["X"]
    out = []
    if v.get("x1_streak", 0) >= X["x1_days"]:
        out.append("X1")
    if v.get("lagging_streak", 0) >= X["x2_days"]:
        out.append("X2")
    if v.get("score_lt45_streak", 0) >= X["x3_days"]:
        out.append("X3")
    if v.get("x4"):
        out.append("X4")
    if v.get("x5_streak", 0) >= X["x5_days"]:
        out.append("X5")
    return out


def rotation(me: str, tvs_now: dict, tvs_20ago: dict, tvs_hi: dict, prev_state: dict,
             score_win_streak: dict, cfg_rot: dict) -> list:
    """주도 교체 C (7.5). 성립하면 돈이 옮겨 간 테마 목록, 아니면 [].

    score_win_streak[(j, me)] = 테마 j 의 주도점수 > 내 점수 연속일
    prev_state = 전일 상태 (C3 는 전일까지 확정된 상태로 본다 — 같은 날 순환 의존 방지)
    """
    t, t20, hi = tvs_now.get(me), tvs_20ago.get(me), tvs_hi.get(me)
    if None in (t, t20, hi) or hi <= 0:
        return []
    if t / hi > 1 - cfg_rot["c1"]:          # C1: 60일 최고 대비 30% 이상 감소
        return []
    drop = t20 - t
    if drop <= 0:                            # C2: 감소분 > 0
        return []
    to, gain = [], 0.0
    for j in tvs_now:
        if j == me:
            continue
        if prev_state.get(j) not in (CANDIDATE, LEADING):                     # C3
            continue
        if score_win_streak.get((j, me), 0) < cfg_rot["c4_days"]:            # C4
            continue
        if tvs_now.get(j) is None or tvs_20ago.get(j) is None:
            continue
        inc = tvs_now[j] - tvs_20ago[j]
        if inc > 0:
            gain += inc
            to.append(j)
    return to if to and gain >= drop * cfg_rot["c2_ratio"] else []
