"""카드 '계획' 칸 (2026-12-18): 이 종목을 매일 볼 때 기준이 되는 가격대 2~4개 + 기다리는 것 + 한 줄.

- 가격은 서버 가격대 후보(levels.py)의 구간에서만 고른다 — AI 든 사람이든. 저장 때 후보 구간 ±2% 밖이면 거부.
- 역할 넷: 관심(현재가 아래, 내려오면 다시 볼 자리) · 조심(아래, 종가로 깨지면 생각을 다시 할 자리) ·
  저항(위, 막힐 가능성이 높은 자리) · 과열(위, 넘으면 기대가 가격에 다 들어간 자리).
- 저장 때 서버가 그 구간의 겹침·근거 묶음·과거 20일 지킴 %(성적표)와 기준일·종가를 붙인다(그때 값 그대로 보관).
- 만드는 곳: 카드 만들기(card_start 프롬프트 뒤에 이 파일의 고정 지시 GUIDE 를 붙임 — 사람이 고치는 프롬프트가 아님),
  'TRP 계획 채우기: 종목(코드)' = MCP plan_start → save_plan (최신 카드를 그대로 두고 계획만 바꾼 새 판),
  종목상세 핵심사항 [계획 고치기] = PUT /api/stocks/{code}/plan (후보 구간에서 골라 사람이 고침).
- 매일 점검(3단계)은 이 계획과 오늘 가격을 비교한다.
"""
import json

from fastapi import APIRouter, HTTPException, Request

from .. import db
from . import levels

router = APIRouter()

ROLES = {"관심": "below", "조심": "below", "저항": "above", "과열": "above"}
ROLE_DESC = {"관심": "현재가 아래 — 내려오면 다시 볼 자리(멈출 수도 있는 자리)",
             "조심": "현재가 아래 — 종가로 깨지면 생각을 다시 할 자리",
             "저항": "현재가 위 — 막힐 가능성이 높은 자리",
             "과열": "현재가 위 — 넘으면 기대가 가격에 다 들어갔다고 볼 자리"}
MAX_LEVELS = 4
MAX_WAIT = 3
TOL = 0.02             # 후보 구간 ±2% 안이면 받아 줌

PLAN_SCHEMA = {
    "type": "object",
    "description": "계획 — 매일 볼 때 기준이 되는 가격대(서버 가격대 후보 구간에서만) + 기다리는 것 + 한 줄",
    "properties": {
        "levels": {"type": "array", "maxItems": MAX_LEVELS, "description": "가격대 2~4개 (조심 하나는 꼭)",
                   "items": {"type": "object", "properties": {
                       "role": {"type": "string", "enum": list(ROLES), "description": " / ".join(
                           f"{k}: {v}" for k, v in ROLE_DESC.items())},
                       "lo": {"type": "integer", "description": "구간 아래 가격(원) — 가격대 후보 구간 안"},
                       "hi": {"type": "integer", "description": "구간 위 가격(원) — 한 가격이면 lo 와 같게"},
                       "why": {"type": "string", "description": "한 문장: 겹친 근거 + 장부·카드와의 연결 + 과거 지킴 %"}},
                       "required": ["role", "lo", "hi", "why"]}},
        "waiting": {"type": "array", "maxItems": MAX_WAIT, "description": "기다리는 것 — 가격 말고 기다리는 사건 (최대 3)",
                    "items": {"type": "object", "properties": {
                        "what": {"type": "string", "description": "무엇 (카드 일정·동인과 연결)"},
                        "when": {"type": "string", "description": "언제 (YYYY-MM-DD, 'YYYY-MM 중순', '분기 실적' 등)"}},
                        "required": ["what"]}},
        "note": {"type": "string", "description": "한 줄 — 지금 무엇을 보고 기다리는지 (매수·매도 권유 아님, 80자 안팎)"},
    },
    "required": ["levels"],
}

GUIDE = """# 계획 칸 (TRP 고정 지시 — 위 프롬프트와 함께 따른다)
카드에 '계획' 칸을 함께 만든다. 계획 = 이 종목을 매일 볼 때 기준이 되는 가격대 2~4개 + 기다리는 것 + 한 줄.
매일 점검이 이 계획과 그날 가격을 비교한다(기다림 · 다가옴 · 자리 옴 · 조심).

가격대(levels) 규칙
- 가격은 아래 [가격대 후보]의 구간에서만 고른다. 새 가격을 만들지 않는다 — 저장 때 후보 구간 ±2% 밖이면 거부된다.
  구간 전체를 쓰거나 그 안의 좁은 범위를 쓴다(lo~hi, 한 가격이면 lo=hi).
- 겹침 2 이상 구간에서 먼저 고른다. 겹침 1 구간은 현재가 바로 위·아래일 때만.
- 역할(role):
  · 관심 — 현재가 아래, 내려오면 다시 볼 자리
  · 조심 — 현재가 아래, 종가로 깨지면 카드(동인·리스크)를 다시 볼 자리. 꼭 하나.
  · 저항 — 현재가 위, 막힐 가능성이 높은 자리
  · 과열 — 현재가 위, 넘으면 기대가 가격에 다 들어갔다고 볼 자리 (있을 때만)
- TRP 성적표(과거 150종목 5년, 같은 폭 아무 가격과 비교): 근거가 많이 겹칠수록 잘 지켜졌지만 좋은 구간도
  20거래일 안에 절반쯤 뚫렸다. 위 구간(저항)은 아무 가격보다 확실히 나았고, 아래 구간(지지)은 조금 나은 정도였다.
  그래서 관심 자리를 '사는 자리'로 쓰지 않는다 — '멈출 수도 있는 자리'다. 아래가 깨질 때를 조심 자리로 대비한다.
- why = 한 문장: 무엇이 겹쳤는지 + 장부·카드와 어떻게 이어지는지 + 과거 20일 지킴 %.
  예) '매물대 1위·240일선·저점 이후 평균단가가 겹침, 이슈 15 의 PBR 1배 근처, 과거 20일 지킴 52%'

기다리는 것(waiting, 최대 3): 가격 말고 기다리는 사건 — 무엇·언제. 카드 일정·핵심 동인과 이어지게.
한 줄(note): 지금 무엇을 보고 기다리는지 한 문장. 매수·매도를 권하지 않는다.
  예) '55만 저항 돌파 확인 전까지 관망, 45만 종가 이탈이면 동인 1 다시 보기'

카드 초안을 보여 줄 때 계획 칸도 표로 함께 보여 준다(역할 · 구간 · 현재가 대비 · 근거 · 과거 지킴 %).
후보가 없으면(상장 1년 미만 등) 계획 칸은 비워 두고 그 이유를 말한다.
저장할 때 save_card 의 card.plan 에 넣는다.

[가격대 후보]
"""

STUDY_GUIDE = """# 가격대 후보 (TRP 서버 계산 — 참고, 고정 지시)
가격 이야기(지지·저항·목표·얼마까지 빠질 수 있나)를 할 때는 숫자를 지어내지 말고 아래 후보 구간을 근거로 말한다
(구간 · 겹친 근거 · 과거 20일 지킴 %). 후보에 없는 가격을 말해야 하면 계산 근거와 출처를 밝힌다.
TRP 성적표: 근거가 많이 겹친 구간일수록 잘 지켜졌지만 좋은 구간도 20거래일 안에 절반쯤 뚫렸고, 아래 구간(지지)은 위 구간(저항)보다 약했다.
카드에 계획 칸이 있으면 그 가격대와 함께 본다.

"""


def candidates(conn, code: str) -> dict:
    return levels.compute(conn, code)


def guide_text(conn, code: str) -> str:
    return GUIDE + levels.to_text(candidates(conn, code))


def study_text(conn, code: str) -> str:
    return STUDY_GUIDE + levels.to_text(candidates(conn, code))


def _int(v, label):
    try:
        return int(round(float(str(v).replace(",", ""))))
    except (TypeError, ValueError):
        raise ValueError(f"{label}: 가격이 숫자가 아닙니다 ({v})")


def normalize(conn, code: str, plan, lv: dict | None = None) -> dict:
    """계획 입력 검사 + 서버 값(겹침·지킴 %·기준일) 붙이기. 잘못되면 ValueError."""
    if isinstance(plan, str):
        try:
            plan = json.loads(plan)
        except ValueError:
            raise ValueError("plan 은 칸별 객체여야 합니다")
    if not isinstance(plan, dict):
        raise ValueError("plan 은 칸별 객체여야 합니다")
    lv = lv or candidates(conn, code)
    zones = lv.get("zones") or []
    close = lv.get("close")
    if not zones:
        if plan.get("levels"):
            raise ValueError("이 종목은 가격대 후보가 없어 계획 가격대를 저장할 수 없습니다: "
                             + " / ".join(lv.get("notes") or []))
        return {"levels": [], "waiting": _waiting(plan.get("waiting")), "note": _txt(plan.get("note"), 200),
                "base_date": lv.get("base_date"), "close": close}
    out = []
    for x in plan.get("levels") or []:
        if not isinstance(x, dict):
            raise ValueError("levels 항목마다 role·lo·hi·why 칸이 있는 객체여야 합니다")
        role = str(x.get("role") or "").strip()
        if role not in ROLES:
            raise ValueError(f"역할(role)은 {', '.join(ROLES)} 중 하나 ('{role}')")
        lo, hi = _int(x.get("lo"), role), _int(x.get("hi", x.get("lo")), role)
        if lo > hi:
            lo, hi = hi, lo
        z = next((z for z in zones if lo >= z["lo"] * (1 - TOL) and hi <= z["hi"] * (1 + TOL)), None)
        if not z:
            near = sorted(zones, key=lambda z: abs(z["mid"] - (lo + hi) / 2))[:3]
            raise ValueError(f"{role} {lo:,}~{hi:,}원은 가격대 후보 구간(±2%) 밖입니다. 가까운 후보 구간: "
                             + ", ".join(f"{z['lo']:,}~{z['hi']:,}(겹침 {z['score']})" for z in near)
                             + " — 후보 구간 안에서 고르세요.")
        want = ROLES[role]
        if z["side"] != "at" and z["side"] != want:
            where = "아래" if want == "below" else "위"
            raise ValueError(f"{role}은(는) 현재가({close:,}원) {where} 구간이어야 합니다: {lo:,}~{hi:,}원")
        why = _txt(x.get("why"), 300)
        if not why:
            raise ValueError(f"{role} {lo:,}~{hi:,}원: why(이유)가 비어 있습니다")
        p = z.get("prob") or {}
        out.append({"role": role, "lo": lo, "hi": hi, "why": why, "score": z["score"], "families": z["families"],
                    "held20": p.get("held20"), "base20": p.get("base20"),
                    "dist": round(((lo + hi) / 2 / close - 1) * 100, 1)})
    if len(out) > MAX_LEVELS:
        raise ValueError(f"가격대는 최대 {MAX_LEVELS}개입니다 (지금 {len(out)}개)")
    if out and not any(x["role"] == "조심" for x in out) and any(z["side"] in ("below", "at") for z in zones):
        raise ValueError("조심 자리(현재가 아래, 종가로 깨지면 카드를 다시 볼 자리)가 하나는 있어야 합니다")
    out.sort(key=lambda x: -x["hi"])
    return {"levels": out, "waiting": _waiting(plan.get("waiting")), "note": _txt(plan.get("note"), 200),
            "base_date": lv.get("base_date"), "close": close}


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
        rng = f"{x['lo']:,}" if x["lo"] == x["hi"] else f"{x['lo']:,}~{x['hi']:,}"
        held = f" · 과거 20일 지킴 {x['held20']:.0f}%" if x.get("held20") is not None else ""
        L.append(f"- {x['role']} {rng}원 ({x['dist']:+.1f}%, 겹침 {x['score']}{held}) — {x['why']}")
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


def save_plan(code: str, plan, user: str | None) -> dict:
    """최신 카드를 그대로 두고 계획만 바꾼 새 판으로 저장."""
    from . import card as card_mod
    from .study import stock_ledger
    conn = db.connect()
    try:
        lg = stock_ledger(conn, code)
        if lg is None:
            raise ValueError("장부가 없습니다. 스터디로 장부를 먼저 만드세요.")
        last = conn.execute("SELECT data FROM ledger_cards WHERE ledger_id=? ORDER BY id DESC LIMIT 1",
                            (lg["id"],)).fetchone()
        if not last or not last["data"]:
            raise ValueError("칸별 카드가 없습니다 (없거나 예전 붙여넣기 카드). 'TRP 카드 만들기'로 카드부터 만드세요.")
        d = json.loads(last["data"])
        d["plan"] = normalize(conn, code, plan)
        lid = lg["id"]
    finally:
        conn.close()
    out = card_mod.save(lid, d, user, code=code, plan_ready=True)
    return {**out, "plan": d["plan"]}


# ==================== 화면 API (사람이 고치기) ====================

@router.get("/api/stocks/{code}/plan-zones")
def plan_zones(code: str):
    """[계획 고치기]에서 고를 수 있는 후보 구간 (먼저 볼 구간 + 나머지)."""
    conn = db.connect(readonly=True)
    try:
        lv = candidates(conn, code)
        return {"base_date": lv["base_date"], "close": lv["close"], "roles": ROLE_DESC,
                "zones": [{k: z[k] for k in ("lo", "hi", "mid", "score", "families", "dist", "side", "key")}
                          | {"prob": z.get("prob")} for z in lv["zones"]]}
    finally:
        conn.close()


@router.put("/api/stocks/{code}/plan")
async def put_plan(code: str, request: Request):
    body = await request.json()
    from .app import _current_user
    name = (_current_user(request) or {}).get("username")
    try:
        out = save_plan(code, body.get("plan") if isinstance(body, dict) and "plan" in body else body, name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "versions": out["versions"], "plan": out["plan"]}
