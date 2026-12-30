"""카드 '계획' 칸 (2026-12-18, 2026-12-25 다시 짬): 현재가 위·아래 가격선 + 기다리는 것 + 한 줄.

- 가격선 넷(위치로 뜻이 정해짐): 위 2(그다음 막힐 곳) · 위 1(먼저 막힐 곳) · 아래 1(먼저 받칠 곳) · 아래 2(무너지면 계획을 다시 볼 곳).
  순서는 늘 아래 2 < 아래 1 < 현재가 < 위 1 < 위 2. 위에 후보가 없으면(신고가 근처) 위 선은 비움.
- 2026-12-31 부터 선은 AI(카드 만들기·주간 갱신)가 카드 판단에 맞춰 가격대 후보 구간에서 고른다(mode=ai, 선마다 src='ai'·reason·alert·watch).
  서버가 검사: 후보 구간 ±2% 안 · 현재가 위/아래 쪽 · 순서 · 리포트 목표가 혼자인 구간 안 됨 · 알림 선 ≤ ALERT_MAX(닿으면 볼 것 필수).
  빠지거나 틀린 칸은 서버 자동 선(auto_pick, src='auto')으로 채움 — 지어낸 가격은 들어가지 않는다.
  알림 선(alert) = 닿으면 카드 판단을 다시 볼 자리 → 그날 고가·저가가 닿으면 매일 점검 대상(daily.plan_touch, 등급 셋 모두).
- 서버 자동 선(auto_pick): 현재가에서 가까운 구간 3개 중 '겹침 + 최근' 점수가 가장 높은 것.
  (점수가 가장 높은 것과 1 안 차이면 더 가까운 것) 최근 = 구간에 든 사건(스윙 고점·저점·최대 거래일·실적 공시 등)이 60일 안 +1, 120일 안 +0.5. 이유(why)도 서버가 구간 근거로 씀.
  (2026-12-25 백테스트: 선만으로 사고팔기는 아무 선과 같았음 — 선은 '미리 정한 확인 지점')
- AI 선은 저녁 배치(선 넘음)가 바꾸지 않는다 — 알림만, 다시 고르기는 일요일 주간 갱신(그때 levels 를 안 보내면 넘었거나 후보에서 빠진 칸만 서버 자동 선).
- 사람: 종목상세 계획 칸 [다시 고르기](서버가 지금 후보로 다시 고름) · [직접 고르기](후보 목록에서 고름, mode=manual — 후보 구간 ±2% 안, 순서 검사).
- 주간 갱신·cli plan-realign: realign() — 자동 선은 늘 다시 고르고, 직접 고른 선은 가격이 선을 넘었거나 후보에서 사라졌을 때만 다시 고름.
- 예전 계획(역할 관심·조심·저항·과열, 12-18~12-24)은 realign 이 새 선으로 바꿈. 그 전까지 매일 점검(daily.plan_position)은 둘 다 읽는다.
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from .. import db
from . import levels

router = APIRouter()

ROLES = {"위 2": "above", "위 1": "above", "아래 1": "below", "아래 2": "below"}
ORDER = ["위 2", "위 1", "아래 1", "아래 2"]           # 높은 가격부터
ROLE_DESC = {"위 2": "현재가 위 — 위 1 다음으로 막힐 곳",
             "위 1": "현재가 위 — 먼저 막힐 곳",
             "아래 1": "현재가 아래 — 먼저 받칠 곳",
             "아래 2": "현재가 아래 — 무너지면 계획을 다시 볼 곳"}
OLD_ROLES = {"관심": "아래 1", "조심": "아래 2", "저항": "위 1", "과열": "위 2"}   # 12-18~12-24 계획
MAX_WAIT = 3
TOL = 0.02             # 직접 고를 때 후보 구간 ±2% 안이면 받아 줌
PICK_FROM = 3          # 가까운 구간 몇 개 중에서 고르나
NEAR_TIE = 1.0         # 그중 가장 높은 점수와 이만큼 안 차이면 더 가까운 것 (먼저 막히고 받칠 곳이 건너뛰어지지 않게)
RECENT = ((60, 1.0), (120, 0.5))   # 구간 안 가장 최근 사건이 N일 안이면 점수 더함
ALERT_MAX = 2          # 알림 선(닿으면 매일 점검) 최대 개수
REASON_MAX = 160       # AI 가 쓰는 선 이유·닿으면 볼 것 글자 수

PLAN_SCHEMA = {
    "type": "object",
    "description": "계획 — 가격선 넷(위 2·위 1·아래 1·아래 2, 가격대 후보 구간에서 고름) + 기다리는 것 + 한 줄",
    "properties": {
        "levels": {"type": "array", "maxItems": 4,
                   "description": "가격선 — [가격대 후보 — 전체] 구간에서 고른다(구간 ±2% 안, 지어낸 가격 거부). 빠진 칸은 서버 자동 선",
                   "items": {"type": "object", "properties": {
                       "role": {"type": "string", "enum": ORDER, "description": "위 2 > 위 1 > 현재가 > 아래 1 > 아래 2"},
                       "lo": {"type": "number", "description": "구간 아래 (후보 구간 그대로)"},
                       "hi": {"type": "number", "description": "구간 위 (한 가격이면 lo 와 같게)"},
                       "reason": {"type": "string", "description": "왜 이 선인가 — 카드 판단과 이어서 한 문장 (근거 숫자는 후보 근거에 있는 것만)"},
                       "alert": {"type": "boolean", "description": "알림 선 — 닿으면 카드 판단을 다시 볼 자리 (최대 2개, 없어도 됨)"},
                       "watch": {"type": "string", "description": "알림 선이면 필수: 닿으면 무엇을 보나 한 문장"}},
                       "required": ["role", "lo", "hi", "reason"]}},
        "waiting": {"type": "array", "maxItems": MAX_WAIT, "description": "기다리는 것 — 가격 말고 기다리는 사건 (최대 3)",
                    "items": {"type": "object", "properties": {
                        "what": {"type": "string", "description": "무엇 (카드 일정·투자포인트와 연결)"},
                        "when": {"type": "string", "description": "언제 (YYYY-MM-DD, 'YYYY-MM 중순', '분기 실적' 등)"}},
                        "required": ["what"]}},
        "note": {"type": "string", "description": "한 줄 — 지금 무엇을 보고 기다리는지 (매수·매도 권유 아님, 80자 안팎). 선을 말하면 '아래 1(45만)'처럼"},
    },
}

GUIDE = """# 계획 칸 (TRP 고정 지시 — 위 프롬프트와 함께 따른다)
카드에 '계획' 칸을 함께 만든다. 계획 = 가격선 넷 + 기다리는 것 + 한 줄. card.plan 에 levels · waiting · note 를 넣는다.

## 가격선 넷 (levels) — 네가 고른다
- 순서: 위 2 > 위 1 > 현재가 > 아래 1 > 아래 2. 뜻: 위 1 = 먼저 막힐 곳 · 위 2 = 그다음 · 아래 1 = 먼저 받칠 곳 · 아래 2 = 무너지면 계획을 다시 볼 곳.
- **가격은 아래 [가격대 후보 — 전체]의 구간에서만 고른다.** lo·hi 는 구간 숫자를 그대로 쓴다(서버가 ±2% 밖·지어낸 가격은 받지 않고
  그 칸을 서버 자동 선으로 채운다). 대화에서 계산한 값(밸류 등)도 후보 구간에 없으면 선이 될 수 없다 — 그럴 땐 reason 이나 note 에만 말로.
- 고르는 기준(중요한 순):
  1) 카드 판단과 이어지는 자리 — 투자포인트가 맞거나 틀렸다는 뜻이 되는 가격(예: 재료 나오기 전 가격, 실적 기준 밸류, 큰 수급이 사 모은 평균가).
  2) 근거가 많이 겹친 구간(겹침 2+)을 겹침 1보다 먼저. 리포트 목표가만 있는 구간은 고르지 않는다(목표가는 잘 안 맞는다).
  3) 가까워도 뜻이 있으면 고르고, 멀어도 뜻이 있으면 고른다. 거리로 고르지 않는다. 다만 위 1·아래 1 은 그쪽 첫 의미 있는 자리.
  4) 밸류 후보(PBR·PER)는 카드 판단(실적·자산)과 이어질 때만. [밸류 재료]의 EPS·BPS·과거 PER·PBR 로 근거를 확인한다.
- reason(선마다 한 문장): 왜 이 선인가를 카드 판단과 이어서. 숫자는 후보 근거·밸류 재료에 있는 것만(지어내지 않는다).
  예) '실적 잠정 공시 뒤 기관 평균가이자 2026E PER 10배 — 여기 아래면 시장이 HBM 성장을 덜 믿는 것'
- 선이 넷이 안 나오면(위 후보 없음 등) 있는 만큼만 보내고 나머지는 빼도 된다(서버가 채우거나 비운다).

## 알림 선 (alert, 0~2개)
- 넷 중 '닿으면 카드 판단을 다시 봐야 하는 선'에 alert=true. 그날 고가·저가가 이 구간에 닿으면 매일 점검이 그 종목을 꼭 본다(등급 상관없이),
  같은 선은 20거래일에 한 번만 알린다. 그러니 자주 닿는 자리가 아니라 드물지만 뜻이 큰 자리에만 붙인다. 없으면 붙이지 않는다.
- alert 선에는 watch(닿으면 볼 것, 한 문장)를 꼭 쓴다 — 그 문장이 알림에 그대로 나간다.
  예) watch: '41만 아래면 HBM 점유율 기대가 꺾인 것 — 4분기 실적 가이던스와 외국인 매도가 같이 나왔는지 본다'

## 선의 한계 (백테스트)
- 선은 앞날을 맞히는 가격이 아니라 '이 가격에 오면 다시 본다'는 자리 표시다. TRP 사건 백테스트(2026-12-30, 시총 1,000억+ 2018~2026):
  자동 선·강한 구간·이름 있는 자리 모두 아무 가격에 그은 선과 결과가 같았다. 그래서 '여기서 사라·팔아라'로 쓰지 않는다.
- 차트 사건은 카드(몇 주~몇 달 판단)의 근거로 쓰지 않는다. 같은 백테스트에서 20일 뒤 평균보다:
  선 돌파 −0.5%p · 전고점 돌파(거래 2배+) −1.0%p · 60일 최대거래 양봉 −1.2%p · 추세 바닥→상승 −1.25%p · 눌림목·기준봉 눌림 0 근처 이하.
  20·60일이 나았던 차트 사건은 52주 고점 근접(1년 최고가 아래 5% 안, +1.0%p·60일 +1.7%p)과 52주 신고가(+0.8%p) 정도다.

## 기다리는 것 · 한 줄
- waiting(기다리는 것, 최대 3): 가격 말고 기다리는 사건 — 무엇·언제. 카드 일정·투자포인트와 이어지게(실적·수주·업황·정책·수급 등).
  '돌파하면'·'거래 터지면'·'눌림목 오면' 같은 차트 신호를 기다리는 것으로 쓰지 않는다(위 결과). 차트를 꼭 쓰려면 52주 고점 근접·신고가만.
- note(한 줄): 지금 무엇을 보고 기다리는지 한 문장. 매수·매도를 권하지 않는다. 선을 말할 때는 '아래 2(41만)'처럼 이름과 가격을 함께.
  예) '4분기 실적(1월 말)에서 HBM 매출 비중 확인이 먼저이고, 아래 2(41만)에 닿으면 투자포인트를 다시 본다'

## 초안에 보여 줄 것
카드 초안에 [계획 가격선] 표를 함께 보여 준다: 선 · 구간 · 현재가 대비 · 겹침 · 알림(◆) · 이유 · 닿으면 볼 것.
참고로 아래 [서버 자동 선]과 다르게 고른 선은 왜 다른지 한 마디.
저장 결과(save_card)의 plan_notes 에 서버가 바꾼 칸이 있으면 사용자에게 그대로 알린다.

## 숫자 규칙
카드의 모든 숫자(가격·실적·밸류·수급)는 TRP 도구가 준 값이나 출처를 밝힌 웹 자료에서만. 계산했으면 계산식을 함께. 모르는 숫자는 쓰지 않는다.

"""

STUDY_GUIDE = """# 가격대 후보 (TRP 서버 계산 — 참고, 고정 지시)
가격 이야기(지지·저항·목표·얼마까지 빠질 수 있나)를 할 때는 숫자를 지어내지 말고 아래 후보 구간을 근거로 말한다
(구간 · 겹친 근거 · 과거 20일 지킴 %). 후보에 없는 가격을 말해야 하면 계산 근거와 출처를 밝힌다.
TRP 성적표: 근거가 많이 겹친 구간일수록 잘 지켜졌지만 좋은 구간도 20거래일 안에 절반쯤 뚫렸고, 아래 구간(지지)은 위 구간(저항)보다 약했다.
사건 백테스트(2026-12-30): 선·구간의 돌파·이탈 뒤 결과는 아무 가격에 그은 선과 같았다 — 가격대는 '다시 볼 자리'로만 말하고 사고팔 근거로 말하지 않는다.
돌파·거래 폭발·최대거래 양봉은 다음 날 시가까지만 강했고 20일 뒤는 평균보다 약했다.
카드에 계획 칸이 있으면 그 가격선(위 2·위 1·아래 1·아래 2)과 함께 본다.

"""


def candidates(conn, code: str) -> dict:
    return levels.compute(conn, code)


def _rng(x) -> str:
    return f"{x['lo']:,}" if x["lo"] == x["hi"] else f"{x['lo']:,}~{x['hi']:,}"


SRC = {"ai": "AI", "auto": "서버 자동", "manual": "직접"}


def line_tail(x: dict) -> str:
    """선 한 줄 꼬리: 근거 + (AI 이유) + (◆ 알림: 닿으면 볼 것)."""
    t = x.get("why") or ""
    if x.get("reason"):
        t += f" / 이유: {x['reason']}"
    if x.get("alert"):
        t += f" / ◆ 알림 선 — 닿으면: {x.get('watch') or '판단 다시 보기'}"
    return t


def lines_text(p: dict) -> str:
    if not p.get("levels"):
        return "계획 가격선 없음 (가격대 후보 없음)"
    L = [f"기준 {p.get('base_date')} 종가 {p.get('close'):,}원"]
    for x in p["levels"]:
        src = SRC.get(x.get("src") or ("manual" if p.get("mode") == "manual" else "auto"), "")
        dist = x.get("dist")
        if dist is None and p.get("close"):
            dist = ((x["lo"] + x["hi"]) / 2 / p["close"] - 1) * 100
        L.append(f"- {x['role']}: {_rng(x)}원 ({dist or 0:+.1f}%, 겹침 {x.get('score', '-')}, {src}) — {line_tail(x)}")
    return "\n".join(L)


def guide_text(conn, code: str) -> str:
    """카드 만들기 뒤에 붙는 고정 지시 + 서버 자동 선(참고) + 가격대 후보 전체 + 밸류 재료."""
    lv = candidates(conn, code)
    p = normalize(conn, code, {}, lv)
    return (GUIDE + "[서버 자동 선 — 참고 (네가 고르지 않은 칸은 이것으로 채워짐)]\n" + lines_text(p)
            + "\n\n[가격대 후보 — 전체 (선은 여기서만 고른다)]\n" + levels.to_text(lv, all_zones=True)
            + "\n\n[밸류 재료 — 해마다 EPS·BPS · 연말 PER·PBR]\n" + levels.valuation_text(conn, code))


def study_text(conn, code: str) -> str:
    return STUDY_GUIDE + levels.to_text(candidates(conn, code))


def _int(v, label):
    try:
        return int(round(float(str(v).replace(",", ""))))
    except (TypeError, ValueError):
        raise ValueError(f"{label}: 가격이 숫자가 아닙니다 ({v})")


def _days(a: str | None, base: str | None) -> int | None:
    try:
        return (datetime.strptime(base.replace("-", ""), "%Y%m%d") - datetime.strptime(a, "%Y%m%d")).days
    except (TypeError, ValueError, AttributeError):
        return None


def strength(z: dict, base: str | None) -> float:
    """구간 점수 = 겹침 + 최근 보너스."""
    s = float(z.get("score") or 0)
    d = _days(z.get("recent"), base)
    if d is not None:
        for lim, add in RECENT:
            if d <= lim:
                s += add
                break
    return s


def why_text(z: dict, lv: dict) -> str:
    """구간 근거 한 줄 (서버가 씀): 후보 이름 최대 3개 + 최근 사건 날짜."""
    by = {c["id"]: c for c in lv.get("candidates") or []}
    cs = [by[i] for i in z.get("ids") or [] if i in by]
    cs.sort(key=lambda c: (levels.FAMILY_ORDER.index(c["family"]) if c["family"] in levels.FAMILY_ORDER else 99))
    seen, names = set(), []
    for c in cs:
        if c["label"] not in seen and c["family"] not in levels.REF_FAMILIES:
            seen.add(c["label"])
            names.append(c["label"])
    t = " · ".join(names[:3]) + (f" 외 {len(names) - 3}" if len(names) > 3 else "")
    d = _days(z.get("recent"), lv.get("base_date"))
    if d is not None and d <= RECENT[-1][0]:
        r = z["recent"]
        t += f" (최근 {r[4:6]}/{r[6:8]})"
    return t or "가격대 후보 구간"


def _level(role: str, z: dict, lv: dict, lo=None, hi=None, why=None) -> dict:
    close = lv["close"]
    lo = z["lo"] if lo is None else lo
    hi = z["hi"] if hi is None else hi
    p = z.get("prob") or {}
    return {"role": role, "lo": lo, "hi": hi, "why": why or why_text(z, lv), "score": z["score"],
            "families": z["families"], "recent": z.get("recent"),
            "held20": p.get("held20"), "base20": p.get("base20"),
            "dist": round(((lo + hi) / 2 / close - 1) * 100, 1), "src": "auto"}


def zside(z: dict, close: float) -> str:
    """선 쪽: 위·아래 구간은 그대로, 지금 걸친 구간은 가운데가 현재가 위면 위, 아래면 아래."""
    if z["side"] != "at":
        return z["side"]
    return "above" if (z["lo"] + z["hi"]) / 2 > close else "below"


def _usable(lv: dict, ref: bool = False) -> list[dict]:
    return [z for z in lv.get("zones") or [] if bool(z.get("ref_only")) == ref]


def auto_pick(lv: dict) -> list[dict]:
    """위 2·위 1·아래 1·아래 2 를 자동으로 (높은 가격부터)."""
    base, close = lv.get("base_date"), lv["close"]

    def side(zs, s):
        xs = [z for z in zs if zside(z, close) == s]
        return sorted(xs, key=(lambda z: z["lo"]) if s == "above" else (lambda z: -z["hi"]))

    def pick(s):
        out, rest = [], side(_usable(lv), s)
        for _ in range(2):
            if not rest:
                break
            cand = rest[:PICK_FROM]
            top = max(strength(z, base) for z in cand)
            z = next(z for z in cand if strength(z, base) >= top - NEAR_TIE)
            out.append(z)
            rest = [x for x in rest if (x["lo"] > z["hi"] if s == "above" else x["hi"] < z["lo"])]   # 겹치지 않게
        if len(out) < 2:                           # 모자라면 참고 구간(1년·3년 최고·최저가)에서 가까운 것
            last = out[-1] if out else None
            refs = [z for z in side(_usable(lv, ref=True), s)
                    if not last or (z["lo"] > last["hi"] if s == "above" else z["hi"] < last["lo"])]
            out += refs[:2 - len(out)]
        return out
    up, dn = pick("above"), pick("below")
    lvls = [_level(r, z, lv) for r, z in zip(("위 1", "위 2"), up)] + [_level(r, z, lv) for r, z in zip(("아래 1", "아래 2"), dn)]
    return sorted(lvls, key=lambda x: ORDER.index(x["role"]))


def _zone_of(lv: dict, lo: float, hi: float):
    return next((z for z in _usable(lv) + _usable(lv, ref=True) if lo >= z["lo"] * (1 - TOL) and hi <= z["hi"] * (1 + TOL)), None)


def _side_ok(role: str, lo: float, hi: float, close: float) -> bool:
    mid = (lo + hi) / 2
    return mid > close if ROLES[role] == "above" else mid < close


def _check_manual(lv: dict, raw: list) -> list[dict]:
    close = lv["close"]
    out, seen = [], set()
    for x in raw or []:
        if not isinstance(x, dict):
            raise ValueError("levels 항목마다 role·lo·hi 칸이 있는 객체여야 합니다")
        role = OLD_ROLES.get(str(x.get("role") or "").strip(), str(x.get("role") or "").strip())
        if role not in ROLES:
            raise ValueError(f"선 이름(role)은 {', '.join(ORDER)} 중 하나 ('{role}')")
        if role in seen:
            raise ValueError(f"{role} 이 두 번 있습니다")
        seen.add(role)
        lo, hi = _int(x.get("lo"), role), _int(x.get("hi", x.get("lo")), role)
        lo, hi = min(lo, hi), max(lo, hi)
        z = _zone_of(lv, lo, hi)
        if not z:
            raise ValueError(f"{role} {lo:,}~{hi:,}원은 가격대 후보 구간(±2%) 밖입니다 — 후보 목록에서 고르세요.")
        if not _side_ok(role, lo, hi, close):
            raise ValueError(f"{role}은(는) 현재가({close:,}원) {'위' if ROLES[role] == 'above' else '아래'} 구간이어야 합니다: {lo:,}~{hi:,}원")
        L = _level(role, z, lv, lo, hi, _txt(x.get("why"), 300) or None)
        L["src"] = "manual"
        _flags(L, x)
        out.append(L)
    if not out:
        raise ValueError("선을 하나 이상 고르세요")
    if sum(1 for x in out if x.get("alert")) > ALERT_MAX:
        raise ValueError(f"알림 선은 최대 {ALERT_MAX}개입니다")
    out.sort(key=lambda x: ORDER.index(x["role"]))
    for a, b in zip(out, out[1:]):
        if not a["lo"] > b["hi"]:
            raise ValueError(f"{a['role']}({_rng(a)})이 {b['role']}({_rng(b)})보다 높아야 합니다 — 순서: 위 2 > 위 1 > 현재가 > 아래 1 > 아래 2")
    return out


def _flags(L: dict, x: dict) -> None:
    """AI·사람이 준 선 칸(이유·알림·닿으면 볼 것)을 선에 붙임."""
    r = _txt(x.get("reason"), REASON_MAX) if x.get("reason") else ""
    if r:
        L["reason"] = r
    a = x.get("alert")
    if isinstance(a, str):
        a = a.strip().lower() in ("true", "1", "yes", "y", "예", "알림")
    if a:
        L["alert"] = True
        w = _txt(x.get("watch"), REASON_MAX) if x.get("watch") else ""
        if w:
            L["watch"] = w


def _order_ok(ls: list[dict]) -> bool:
    ls = sorted(ls, key=lambda x: ORDER.index(x["role"]))
    return all(a["lo"] > b["hi"] for a, b in zip(ls, ls[1:]))


def _check_ai(lv: dict, raw: list) -> tuple[list[dict], list[str]]:
    """AI 가 고른 선 검사 → (받은 선, 바꾼 칸 메모). 후보 밖·쪽 틀림·리포트 혼자 구간은 그 칸만 뺌(서버 자동 선으로 채움).
    순서가 틀렸거나 알림 선이 넘치거나 알림 선에 닿으면 볼 것이 없으면 ValueError (AI 가 고쳐 다시 저장)."""
    close = lv["close"]
    out, notes, seen = [], [], set()
    for x in raw or []:
        if not isinstance(x, dict):
            raise ValueError("plan.levels 항목마다 role·lo·hi·reason 칸이 있는 객체여야 합니다")
        role = OLD_ROLES.get(str(x.get("role") or "").strip(), str(x.get("role") or "").strip())
        if role not in ROLES:
            raise ValueError(f"선 이름(role)은 {', '.join(ORDER)} 중 하나 ('{role}')")
        if role in seen:
            raise ValueError(f"{role} 이 두 번 있습니다")
        seen.add(role)
        try:
            lo, hi = _int(x.get("lo"), role), _int(x.get("hi", x.get("lo")), role)
        except ValueError as e:
            notes.append(f"{role}: {e} → 서버 자동 선")
            continue
        lo, hi = min(lo, hi), max(lo, hi)
        z = _zone_of(lv, lo, hi)
        if not z:
            notes.append(f"{role} {lo:,}~{hi:,}원: 가격대 후보 구간(±2%) 밖 → 서버 자동 선")
            continue
        if not _side_ok(role, lo, hi, close):
            notes.append(f"{role} {lo:,}~{hi:,}원: 현재가({close:,}원) {'위' if ROLES[role] == 'above' else '아래'}가 아님 → 서버 자동 선")
            continue
        if set(z.get("families") or []) == {"리포트"}:
            notes.append(f"{role} {lo:,}~{hi:,}원: 리포트 목표가만 있는 구간 → 서버 자동 선")
            continue
        L = _level(role, z, lv, lo, hi)
        L["src"] = "ai"
        _flags(L, x)
        if L.get("alert") and not L.get("watch"):
            raise ValueError(f"{role} 은 알림 선(alert)인데 watch(닿으면 볼 것)가 비어 있습니다")
        out.append(L)
    if sum(1 for x in out if x.get("alert")) > ALERT_MAX:
        raise ValueError(f"알림 선(alert)은 최대 {ALERT_MAX}개입니다 — 닿으면 판단을 다시 볼 선만")
    if not _order_ok(out):
        raise ValueError("선 순서가 맞지 않습니다 — 위 2 > 위 1 > 현재가 > 아래 1 > 아래 2, 서로 겹치지 않게")
    return out, notes


def _fill(lv: dict, kept: list[dict]) -> list[dict]:
    """빠진 칸을 서버 자동 선으로 채움 (받은 선과 순서·겹침이 맞는 구간 중 가까운 쪽 강한 것). 높은 가격부터."""
    base, close = lv.get("base_date"), lv["close"]
    have = {x["role"]: x for x in kept}
    for role in ("위 1", "위 2", "아래 1", "아래 2"):
        if role in have:
            continue
        up = ROLES[role] == "above"
        # 이 칸이 들어갈 자리: (아래 경계, 위 경계)
        if role == "위 1":
            lo_b, hi_b = close, have["위 2"]["lo"] if "위 2" in have else float("inf")
        elif role == "위 2":
            lo_b, hi_b = have["위 1"]["hi"] if "위 1" in have else None, float("inf")
        elif role == "아래 1":
            lo_b, hi_b = have["아래 2"]["hi"] if "아래 2" in have else float("-inf"), close
        else:
            lo_b, hi_b = float("-inf"), have["아래 1"]["lo"] if "아래 1" in have else None
        if lo_b is None or hi_b is None:          # 위 1(아래 1)이 없으면 위 2(아래 2)도 못 채움
            continue
        for ref in (False, True):
            zs = [z for z in _usable(lv, ref) if zside(z, close) == ("above" if up else "below")
                  and z["lo"] > lo_b and z["hi"] < hi_b and set(z.get("families") or []) != {"리포트"}]
            if role == "위 1" or role == "위 2":
                zs.sort(key=lambda z: z["lo"])
            else:
                zs.sort(key=lambda z: -z["hi"])
            if not zs:
                continue
            cand = zs[:PICK_FROM]
            top = max(strength(z, base) for z in cand)
            z = next(z for z in cand if strength(z, base) >= top - NEAR_TIE)
            have[role] = _level(role, z, lv)
            break
    return sorted(have.values(), key=lambda x: ORDER.index(x["role"]))


def normalize(conn, code: str, plan, lv: dict | None = None, manual: bool = False, ai: bool = False) -> dict:
    """계획 정리. 기본은 선을 서버가 자동으로 고름(plan.levels 무시). manual=True 면 plan.levels 를 검사(사람),
    ai=True 면 plan.levels 를 AI 선으로 검사하고 빠진·틀린 칸은 서버 자동 선으로 채움(notes 에 메모). 잘못되면 ValueError."""
    if isinstance(plan, str):
        try:
            plan = json.loads(plan)
        except ValueError:
            raise ValueError("plan 은 칸별 객체여야 합니다")
    plan = plan if isinstance(plan, dict) else {}
    lv = lv or candidates(conn, code)
    out = {"levels": [], "waiting": _waiting(plan.get("waiting")), "note": _txt(plan.get("note"), 200),
           "base_date": lv.get("base_date"), "close": lv.get("close"), "mode": "auto"}
    if not lv.get("zones") or not lv.get("close"):
        if manual and plan.get("levels"):
            raise ValueError("이 종목은 가격대 후보가 없어 선을 저장할 수 없습니다: " + " / ".join(lv.get("notes") or []))
        return out
    if manual:
        out["levels"] = _check_manual(lv, plan.get("levels"))
        out["mode"] = "manual"
    elif ai and plan.get("levels"):
        kept, notes = _check_ai(lv, plan["levels"])
        out["levels"] = _fill(lv, kept)
        if kept:
            out["mode"] = "ai"
        filled = [x["role"] for x in out["levels"] if x.get("src") == "auto"]
        if filled:
            notes.append("서버 자동 선으로 채운 칸: " + "·".join(filled))
        if notes:
            out["notes"] = notes
    else:
        out["levels"] = auto_pick(lv)
    return out


def realign(conn, code: str, plan: dict | None, lv: dict | None = None, crossed_only: bool = False) -> tuple[dict, bool, str]:
    """(새 계획, 바뀌었나, 이유). 주간 갱신: 자동 선은 지금 후보로 다시 고름, 직접 고른 선은 깨졌을 때만.
    crossed_only(매일 점검 뒤): 가격이 선을 넘었을 때만 다시 고름 (자동·직접 모두)."""
    plan = plan if isinstance(plan, dict) else {}
    lv = lv or candidates(conn, code)
    old = plan.get("levels") or []
    keep = {"waiting": plan.get("waiting") or [], "note": plan.get("note") or ""}
    is_new = old and all(x.get("role") in ROLES for x in old)
    if plan.get("mode") == "ai" and is_new:
        if crossed_only:                          # AI 선은 저녁 배치가 안 바꿈 — 알림만, 다시 고르기는 주간 갱신 (2026-12-31)
            return plan, False, "AI 선 그대로 (넘어도 주간 갱신 때 다시 고름)"
        if not lv.get("close") or not lv.get("zones"):
            return plan, False, "가격대 후보 없음 — 선 그대로"
        c = lv["close"]
        good = [x for x in old if _side_ok(x["role"], x["lo"], x["hi"], c) and _zone_of(lv, x["lo"], x["hi"])]
        bad = [x["role"] for x in old if x not in good and x.get("src") == "ai"]
        if len(good) == len(old) and all(x.get("src") == "ai" for x in old) and len(old) == 4:
            return plan, False, "AI 선 그대로"
        good = [x for x in good if x.get("src") == "ai"]      # 서버가 채운 칸은 오늘 후보로 다시 고름
        # 맞는 AI 선은 그대로 두고(근거 숫자는 오늘 후보로 다시) 빠진·넘은 칸만 서버 자동 선
        kept = []
        for x in good:
            z = _zone_of(lv, x["lo"], x["hi"])
            L = _level(x["role"], z, lv, x["lo"], x["hi"])
            L.update({k: x[k] for k in ("src", "reason", "alert", "watch") if k in x})
            kept.append(L)
        try:
            lvls = _fill(lv, kept) if _order_ok(kept) else auto_pick(lv)
        except Exception:                         # noqa: BLE001
            lvls = auto_pick(lv)
        new = {**plan, "levels": lvls, "base_date": lv.get("base_date"), "close": c,
               "mode": "ai" if any(x.get("src") == "ai" for x in lvls) else "auto"}
        new.pop("before", None)
        new.pop("notes", None)
        sig = lambda ls: [(x.get("role"), x.get("lo"), x.get("hi")) for x in ls]
        if sig(lvls) == sig(old):
            return plan, False, "AI 선 그대로"
        return new, True, ("AI 선 중 " + "·".join(bad) + " 이(가) 넘었거나 후보에서 빠져 그 칸만 서버 자동 선") if bad else "서버가 채운 칸을 오늘 후보로 다시 고름"
    if crossed_only and is_new and lv.get("close"):
        c = lv["close"]
        bad = [x["role"] for x in old if not _side_ok(x["role"], x["lo"], x["hi"], c)]
        if not bad:
            return plan, False, "선 그대로"
        reason = f"가격이 {'·'.join(bad)}을(를) 넘어 선을 다시 고름 (종가 {c:,})"
    elif plan.get("mode") == "manual" and is_new and lv.get("close"):
        c = lv["close"]
        ok = all(_side_ok(x["role"], x["lo"], x["hi"], c) and _zone_of(lv, x["lo"], x["hi"]) for x in old)
        if ok:
            return plan, False, "직접 고른 선 그대로"
        reason = "직접 고른 선을 가격이 넘었거나 후보에서 빠져 자동으로 다시 고름"
    else:
        reason = "예전 계획(관심·조심·저항·과열)을 새 선으로" if old and not is_new else "선 자동으로 다시 맞춤"
    new = normalize(conn, code, keep, lv)
    sig = lambda ls: [(x.get("role"), x.get("lo"), x.get("hi")) for x in ls]
    changed = sig(new["levels"]) != sig(old) or plan.get("mode") == "manual"
    if changed and old:
        # 바꾸기 전 선 + 그날: 저녁 배치가 먼저 바꿔도 그날 점검(daily.plan_position)은 이 선으로 이탈·돌파를 알림
        bd = plan.get("before") or {}
        same_day = str(bd.get("base_date") or "") == str(lv.get("base_date") or "")
        new["before"] = bd if same_day and bd.get("levels") else {"base_date": lv.get("base_date"), "levels": old}
    return (new if changed else plan), changed, reason


def _txt(v, n):
    s = " ".join(str(v or "").split())
    if len(s) > n:
        raise ValueError(f"글이 너무 깁니다 ({n}자 이하): {s[:30]}…")
    return s


def _waiting(v) -> list[dict]:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = [{"what": v}]
    out = []
    for x in v or []:
        if isinstance(x, str):
            x = {"what": x}
        if not isinstance(x, dict):
            continue
        w = {"what": _txt(x.get("what"), 200), "when": _txt(x.get("when"), 60)}
        if w["what"]:
            out.append(w)
    if len(out) > MAX_WAIT:
        raise ValueError(f"기다리는 것은 최대 {MAX_WAIT}개입니다")
    return out


def markdown(p: dict) -> list[str]:
    """카드 마크다운({카드} 변수)에 넣을 계획 줄들."""
    if not p or not (p.get("levels") or p.get("waiting") or p.get("note")):
        return []
    head = "**계획**" + (f" (기준 {p['base_date']} 종가 {p['close']:,}원)" if p.get("base_date") and p.get("close") else "")
    L = ["", head]
    for x in p.get("levels") or []:
        held = f" · 과거 20일 지킴 {x['held20']:.0f}%" if x.get("held20") is not None else ""
        L.append(f"- {x['role']} {_rng(x)}원 ({x['dist']:+.1f}%, 겹침 {x['score']}{held}) — {line_tail(x)}")
    if p.get("waiting"):
        L.append("- 기다리는 것: " + "; ".join(f"{w['what']}" + (f" ({w['when']})" if w.get("when") else "")
                                         for w in p["waiting"]))
    if p.get("note"):
        L.append(f"- 한 줄: {p['note']}")
    return L


def stock_code_of_ledger(conn, ledger_id: int) -> str | None:
    """종목 장부의 종목 코드 (섹터·시황 장부는 None — 계획은 종목 카드만)."""
    r = conn.execute("SELECT ls.code FROM ledgers l JOIN ledger_stocks ls ON ls.ledger_id=l.id "
                     "WHERE l.id=? AND l.kind='종목' ORDER BY ls.code LIMIT 1", (ledger_id,)).fetchone()
    return r["code"] if r else None


def save_plan(code: str, plan, user: str | None, manual: bool = True) -> dict:
    """최신 카드를 그대로 두고 계획만 바꾼 새 판으로 저장. manual=False = 선을 서버가 지금 후보로 다시 고름(기다리는 것·한 줄은 그대로)."""
    from . import card as card_mod
    from .study import stock_ledger
    conn = db.connect()
    try:
        lg = stock_ledger(conn, code)
        if lg is None:
            raise ValueError("장부가 없습니다. 스터디로 장부를 먼저 만드세요.")
        last = conn.execute("SELECT data, as_of, saved_at FROM ledger_cards WHERE ledger_id=? ORDER BY id DESC LIMIT 1",
                            (lg["id"],)).fetchone()
        if not last or not last["data"]:
            raise ValueError("칸별 카드가 없습니다 (없거나 예전 붙여넣기 카드). 'TRP 카드 만들기'로 카드부터 만드세요.")
        d = json.loads(last["data"])
        cur = d.get("plan") or {}
        if not manual:
            plan = {"waiting": cur.get("waiting"), "note": cur.get("note")}
        elif isinstance(plan, dict) and "waiting" not in plan and "note" not in plan:
            plan = {**plan, "waiting": cur.get("waiting"), "note": cur.get("note")}
        d["plan"] = normalize(conn, code, plan, manual=manual)
        lid = lg["id"]
        judged = (d.get("refreshed") or {}).get("judged_at") or last["saved_at"]
        as_of = last["as_of"]
    finally:
        conn.close()
    # 판단 칸은 그대로라 기준일·판단 시각을 이어 감 ({카드이후변동}이 끊기지 않게)
    refreshed = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "by": user, "judged_at": judged,
                 "note": "계획 선 직접 고름" if manual else "계획 선 다시 고름"}
    out = card_mod.save(lid, d, user, code=code, plan_ready=True, as_of=as_of, refreshed=refreshed)
    return {**out, "plan": d["plan"]}


def apply_realign(code: str, user: str, crossed_only: bool = False) -> dict:
    """한 종목 최신 카드의 가격선을 realign — 바뀌면 새 판 (기준일·판단 시각 유지). 매일 점검 뒤(crossed_only)에 부름."""
    from . import card as card_mod
    from .study import stock_ledger
    conn = db.connect(readonly=True)
    try:
        lg = stock_ledger(conn, code)
        last = conn.execute("SELECT data, as_of, saved_at FROM ledger_cards WHERE ledger_id=? ORDER BY id DESC LIMIT 1",
                            (lg["id"],)).fetchone() if lg else None
        if not last or not last["data"]:
            return {"changed": False, "why": "칸별 카드 없음"}
        d = json.loads(last["data"])
        new, changed, why = realign(conn, code, d.get("plan"), crossed_only=crossed_only)
    finally:
        conn.close()
    if not changed:
        return {"changed": False, "why": why}
    d["plan"] = new
    judged = (d.get("refreshed") or {}).get("judged_at") or last["saved_at"]
    refreshed = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "by": user, "judged_at": judged,
                 "note": f"가격선: {why}"}
    card_mod.save(lg["id"], d, user, code=code, plan_ready=True, as_of=last["as_of"], refreshed=refreshed)
    return {"changed": True, "why": why, "levels": new.get("levels")}


def realign_all(user: str = "plan-realign", dry: bool = False, codes: list[str] | None = None, log=print,
                crossed_only: bool = False) -> dict:
    """모든 종목 카드(최신 판, 칸별)의 가격선을 realign — 바뀐 것만 새 판 (cli plan-realign). 예전 역할 계획도 여기서 새 선으로."""
    from . import card as card_mod
    conn = db.connect(readonly=True)
    try:
        rows = conn.execute(
            "SELECT c.ledger_id, c.data, c.as_of, c.saved_at, ls.code FROM ledger_cards c "
            "JOIN ledgers l ON l.id=c.ledger_id AND l.kind='종목' JOIN ledger_stocks ls ON ls.ledger_id=c.ledger_id "
            "WHERE c.id IN (SELECT MAX(id) FROM ledger_cards GROUP BY ledger_id) AND c.data IS NOT NULL").fetchall()
        todo = []
        for r in rows:
            if codes and r["code"] not in codes:
                continue
            d = json.loads(r["data"])
            new, changed, why = realign(conn, r["code"], d.get("plan"), crossed_only=crossed_only)
            if crossed_only and not changed:
                continue
            log(f"  {r['code']} {'바꿈' if changed else '그대로'} — {why}"
                + (": " + " / ".join(f"{x['role']} {_rng(x)}" for x in new.get("levels") or []) if changed else ""))
            if changed:
                d["plan"] = new
                judged = (d.get("refreshed") or {}).get("judged_at") or r["saved_at"]
                d["refreshed"] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "by": user,
                                  "judged_at": judged, "note": f"가격선: {why}"}
                todo.append((r["ledger_id"], r["code"], d, r["as_of"]))
    finally:
        conn.close()
    if not dry:
        for lid, code, d, as_of in todo:
            card_mod.save(lid, d, user, code=code, plan_ready=True, as_of=as_of, refreshed=d["refreshed"])
    return {"cards": len(rows), "changed": len(todo), "dry": dry}


# ==================== 화면 API (사람이 고치기) ====================

@router.get("/api/stocks/{code}/plan-zones")
def plan_zones(code: str):
    """[직접 고르기]에서 고를 수 있는 후보 구간 (높은 가격부터) + 자동으로 고르면 무엇이 되는지."""
    conn = db.connect(readonly=True)
    try:
        lv = candidates(conn, code)
        auto = {(x["lo"], x["hi"]): x["role"] for x in (auto_pick(lv) if lv.get("zones") else [])}
        return {"base_date": lv["base_date"], "close": lv["close"], "roles": ROLE_DESC, "order": ORDER,
                "zones": [{k: z.get(k) for k in ("lo", "hi", "mid", "score", "families", "dist", "side", "key", "recent")}
                          | {"prob": z.get("prob"), "why": why_text(z, lv), "strength": strength(z, lv.get("base_date")),
                             "auto": auto.get((z["lo"], z["hi"]))}
                          | {"line_side": zside(z, lv["close"]), "ref": bool(z.get("ref_only"))}
                          for z in lv["zones"]]}
    finally:
        conn.close()


async def _user(request: Request):
    from .app import _current_user
    return (_current_user(request) or {}).get("username")


@router.put("/api/stocks/{code}/plan")
async def put_plan(code: str, request: Request):
    """[직접 고르기] 저장: {plan: {levels: [{role, lo, hi}], waiting?, note?}}."""
    body = await request.json()
    name = await _user(request)
    try:
        out = save_plan(code, body.get("plan") if isinstance(body, dict) and "plan" in body else body, name, manual=True)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "versions": out["versions"], "plan": out["plan"]}


@router.post("/api/stocks/{code}/plan/auto")
async def post_plan_auto(code: str, request: Request):
    """[다시 고르기]: 서버가 지금 가격대 후보로 선을 다시 고름 (기다리는 것·한 줄은 그대로)."""
    name = await _user(request)
    try:
        out = save_plan(code, None, name, manual=False)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "versions": out["versions"], "plan": out["plan"]}
