"""주도섹터 계산 코어 테스트 (명세서 v1.5 13.1 단계 2, API 키·DB 불필요).

실행: python -m tests.test_sector
"""
import ast
from pathlib import Path

from backend.sector import hard_rules, load_config
from backend.sector.regime import RegimeState, step as regime_step
from backend.sector.scoring import gated, percentiles, raw_score
from backend.sector.state_machine import DayInput, ThemeState, rotation, step
from backend.sector.stops import k_for, ratchet
from backend.sector.theme_index import build_index, cap_weights

CFG = load_config()
S = CFG["states"]
OK = []


def check(name, cond):
    assert cond, name
    OK.append(name)


def close(a, b, tol=1e-9):
    return abs(a - b) < tol


# ---- 테마 지수 (4장) ----
def test_cap_weights():
    w = cap_weights({"가": 600, "나": 300, "다": 100}, 0.5)
    check("4.4 상한 50% 비중", close(w["가"], .5) and close(w["나"], .375) and close(w["다"], .125))
    w = cap_weights({"a": 40, "b": 30, "c": 20, "d": 6, "e": 4}, 0.25)
    check("상한 반복 40·30·20·6·4 → 25·25·25·15·10",
          all(close(w[k], v) for k, v in zip("abcde", (.25, .25, .25, .15, .10))))
    w = cap_weights({"a": 5, "b": 3, "c": 1}, 0.25)
    check("종목 수 × 상한 < 1 → 동일가중", all(close(v, 1 / 3) for v in w.values()))


def test_index():
    dates = ["d0", "d1"]
    cl = {"가": {"d0": 100, "d1": 102}, "나": {"d0": 100, "d1": 99}, "다": {"d0": 100, "d1": 104}}
    wb = {"가": {"d0": 600, "d1": 612}, "나": {"d0": 300, "d1": 297}, "다": {"d0": 100, "d1": 104}}
    idx = build_index(dates, cl, cl, cl, wb, 0.5)
    check("4.4 예시 재현 1,011.25", close(idx[1][1], 1011.25, 1e-6))
    one = build_index(dates, {"x": {"d0": 50, "d1": 55}}, {"x": {}}, {"x": {}}, {"x": {"d0": 1, "d1": 1}}, 0.25)
    check("1종목 테마 = 종목 수익률", close(one[1][1], 1100))
    # 미래 데이터 금지: d2 가격을 바꿔도 d1 결과 불변
    d3 = ["d0", "d1", "d2"]
    a = build_index(d3, {k: {**v, "d2": 120} for k, v in cl.items()}, cl, cl, wb, 0.5)
    b = build_index(d3, {k: {**v, "d2": 80} for k, v in cl.items()}, cl, cl, wb, 0.5)
    check("미래 가격이 바뀌어도 t일 지수 불변", close(a[1][1], b[1][1]))


# ---- 점수 (6장) ----
def test_percentile():
    p = percentiles({"조선": .20, "반도체": .14, "방산": .05, "바이오": -.02, "2차전지": -.10})
    check("6.1 백분위 예시", [round(p[k]) for k in ("조선", "반도체", "방산", "바이오", "2차전지")] == [100, 75, 50, 25, 0])
    p = percentiles({"a": 3, "b": 2, "c": 2, "d": 1})
    check("동점 평균 순위", close(p["b"], p["c"]) and close(p["b"], (4 - 2.5) / 3 * 100))
    check("N<2 계산 안 함", percentiles({"a": 1}) == {})
    r = raw_score({"M": 75, "RSR": 75, "RSM": 25, "TVS": 100, "dTVS": 0, "BR50": 50, "NH60": 50, "FLOW": 25, "LH": 75},
                  CFG["score"]["weights"])
    check("6.2 원점수 예시 57.5", close(r, 57.5))
    check("추세 게이트: 진입 점수 40 제한", gated(85, False, 40) == 40 and gated(85, True, 40) == 85)


# ---- 신호등 (7장) ----
def di(score, W=(), X=(), entry=None, rank_c=True, rank_l=True, gate=True, rs_high=False):
    return DayInput(score=score, entry_score=score if entry is None else entry, gate_ok=gate,
                    cand_rank_ok=rank_c, lead_rank_ok=rank_l, entry_threshold=70,
                    W=list(W), X=list(X), rs_high20=rs_high)


def test_timeline_7_4():
    st = ThemeState(state="주도")
    seq = [("D", di(82)), ("D+5", di(74, ["W1"])), ("D+8", di(66, ["W1", "W4"])),
           ("D+12", di(58, ["W1", "W2", "W3"])), ("D+14", di(52, ["W1", "W2", "W3"])),
           ("D+15", di(49, ["W1", "W2", "W3"], ["X1"]))]
    want = {"D": "주도", "D+5": "주도", "D+8": "약화", "D+12": "약화", "D+14": "약화", "D+15": "이탈"}
    for d, x in seq:
        st, _ = step(st, x, S, d)
        check(f"7.4 시간표 {d} = {want[d]}", st.state == want[d])
    for k in range(S["cooldown_days"]):
        st, _ = step(st, di(30), S, f"cd{k}")
    check("7.4 쿨다운 10일 뒤 중립", st.state == "중립")


def test_gate_not_for_exit():
    # 게이트에 걸려 진입 점수는 40 이지만 실제 점수 65 → W2(<60)·X3(<45) 미성립 → 주도 유지
    st = ThemeState(state="주도")
    st, _ = step(st, di(65, entry=40, gate=False), S, "d")
    check("게이트가 이탈에 쓰이지 않음", st.state == "주도")


def test_entry_and_weak_to_neutral():
    st = ThemeState()
    st, _ = step(st, di(75), S, "d0")
    check("중립 → 후보", st.state == "후보")
    cd = S["leading"]["confirm_days"]
    for k in range(cd - 1):
        st, _ = step(st, di(75), S, f"d{k + 1}")
    check(f"후보 {cd - 1}일째는 아직 후보", st.state == "후보")
    st, _ = step(st, di(75), S, f"d{cd}")
    check(f"후보 → 주도 ({cd}일 연속)", st.state == "주도")
    st = ThemeState(state="약화")
    for k in range(S["weakening_to_neutral_days"]):
        st, _ = step(st, di(62), S, f"w{k}")
    check("약화 → 중립 (경고 0개 10일)", st.state == "중립")
    st = ThemeState(state="약화")
    st, _ = step(st, di(75, rs_high=True), S, "r")
    check("약화 → 주도 복귀", st.state == "주도")


def test_rotation_7_5():
    tv_now = {"반도체": .28, "조선": .10, "원전": .07}
    tv_20 = {"반도체": .36, "조선": .06, "원전": .05}
    tv_hi = {"반도체": .28 / .40, "조선": 1, "원전": 1}
    prev = {"반도체": "약화", "조선": "주도", "원전": "후보"}
    win = {("조선", "반도체"): 3, ("원전", "반도체"): 3}
    to = rotation("반도체", tv_now, tv_20, tv_hi, prev, win, CFG["rotation"])
    check("7.5 예시: 반도체 → 조선·원전", sorted(to) == ["원전", "조선"])
    to = rotation("반도체", {**tv_now, "반도체": .37}, tv_20, {**tv_hi, "반도체": .5}, prev, win, CFG["rotation"])
    check("감소분 ≤ 0 이면 C 불성립", to == [])
    to = rotation("반도체", tv_now, tv_20, tv_hi, prev, {("조선", "반도체"): 2, ("원전", "반도체"): 3}, CFG["rotation"])
    check("C4 3일 미만 테마는 제외 → 증가분 부족", to == [])


def test_regime():
    R = CFG["regime"]
    st = RegimeState()
    st = regime_step(st, 2, R, "1")
    check("D: 1일만 성립 → 아직 꺼짐", not st.on)
    st = regime_step(st, 2, R, "2")
    check("D: 2일 연속 → 켜짐", st.on)
    for k in range(4):
        st = regime_step(st, 1, R, f"o{k}")
    check("D: 꺼짐 조건 4일 → 아직 켜짐", st.on)
    st = regime_step(st, 0, R, "o5")
    check("D: 5일 연속 → 꺼짐", not st.on)


# ---- 손절 (8장) ----
def test_ratchet():
    H, A = 200000, 8000
    s = ratchet(None, None, 4, H, A)
    check("8.3.2 주도 168,000", s == 168000)
    s2 = ratchet(s, 4, 2, H, A)
    check("8.3.2 약화 184,000", s2 == 184000)
    s3 = ratchet(s2, 2, 4, H, A)
    check("8.3.2 주도 복귀 168,000 으로 다시 넓어짐", s3 == 168000)
    check("같은 k 에서는 내려가지 않음", ratchet(184000, 2, 2, 190000, 8000) == 184000)
    k, src = k_for("주도", True, False, False, CFG["stops"])
    check("k = 최솟값 (주도 4 vs D 2)", k == 2)
    check("테마 밖 k=3", k_for(None, False, False, False, CFG["stops"])[0] == 3)


def test_hard_rules():
    H = 200000
    check("8.2 185,000 방식1 보유", hard_rules.check_mode1(185000, H) is None)
    check("8.2 178,000 방식1 매도", hard_rules.check_mode1(178000, H) is not None)
    r, rv = hard_rules.check_mode2(178000, H, "B", False, False, {})
    check("8.2 방식2: -10% 아래 + B → 보유 허용", r is None and rv["days"] == 1)
    r, _ = hard_rules.check_mode2(178000, H, "A", False, False, {})
    check("8.2 방식2: A → 매도", r is not None)
    r, _ = hard_rules.check_mode2(162000, H, "B", False, False, {"days": 3})
    check("8.2 방식2: 절대선 아래 → 매도", r is not None)
    rv = {}
    for k in range(hard_rules.REVIEW_DAYS):
        r, rv = hard_rules.check_mode2(178000, H, "B", False, False, rv)
        if r:
            break
    check("방식2: 15일 안에는 B 유지로 보유", r is None)
    r, rv = hard_rules.check_mode2(178000, H, "B", False, False, rv)
    check("방식2: 시간 제한 15일 → 매도", r is not None)


# ---- 층 분리 (0.6) ----
def test_layer_imports():
    base = Path(__file__).resolve().parent.parent / "backend" / "sector"
    banned = {"httpx", "websockets", "sqlite3"}
    for name in ("theme_index", "indicators", "scoring", "state_machine", "regime", "stops", "diagnosis", "hard_rules"):
        tree = ast.parse((base / f"{name}.py").read_text(encoding="utf-8"))
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods.add((n.module or "").split(".")[0])
                if n.level >= 2 or (n.module or "").startswith(("kiwoom", "db", "web")):
                    mods.add("parent")
        check(f"판단 층 {name} 은 외부 API·DB·증권사 모듈을 import 하지 않음", not (mods & (banned | {"parent"})))


if __name__ == "__main__":
    for fn in [v for k, v in dict(globals()).items() if k.startswith("test_")]:
        fn()
    print(f"OK {len(OK)}개 통과")
    for n in OK:
        print("  ✓", n)
