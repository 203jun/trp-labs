"""카드 — 이 종목에 대한 우리의 결론 (장부가 증거라면 카드는 판단).

만드는 법: 장부 화면·종목상세 [카드 만들기] → claude.ai 새 대화 'TRP 카드 만들기: 종목명(코드)'
→ MCP card_start(프롬프트 '카드 만들기'에 장부·기업정보·리포트공시·가격위치·이전 카드·카드 이후 변동을 채움)
→ 초안·장부 밖 대조·자체 점검·다듬기 → "저장" → MCP save_card(칸별 구조화 데이터).

카드 = 7칸: 한 줄 · 시장과 다른 점 · 핵심 동인(≤3) · 리스크(≤3) · 섹터(이름·업황 + 호재·악재 각 ≤4) · 일정 · 장부 밖 점검.
동인·리스크의 '지금 상태'는 문장(숫자는 하나만), 판정 칸(깨지는 조건·현실이 되는 조건)만 숫자.
섹터 = 종목이 아니라 섹터 전체(업황·수요·정책·경쟁·원가)의 이야기. 항목마다 무엇·자세히(2~3문장)·이 종목에 닿는 길·출처.
장부에 섹터 이야기가 많으면 그걸 중심으로, 더 중요하거나 더 최근 것이 있으면 기업정보·리포트·웹 검색으로 보탠다
(그런 항목은 출처에 '장부에 없음 · 출처, 날짜'). 2026-12-11 '자세히'·섹터 이름·업황 추가(이전 판은 없어도 보임).
(2026-12-11 행동 조건(살·접을)은 깨지는 조건의 반복이라 뺌 — 예전 판의 rules 는 화면에서 안 보여 줌)
가격 위치({가격위치})는 카드 만들 때 재료로만 쓰고 저장하지 않는다(매일 바뀌는 숫자 = 매일 점검의 몫).
저장: ledger_cards 한 줄 = 한 판. data = 칸별 JSON, raw = 같은 내용의 마크다운({카드} 변수·스터디 시작용),
checks = 일정 날짜 모음(나중에 매일 점검·'이번 주 확인할 것'). 2026-12-10 이전 붙여넣기 카드는 data 가 비어 있고
화면은 raw 를 글로 보여 준다.
쓰이는 곳: 종목상세 맨 위 '핵심사항', 장부 화면 [카드] 탭, 스터디 시작({카드}·{카드이후변동}), 나중에 매일 점검.
"""
import json
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException

from .. import db
from .plan import PLAN_SCHEMA

router = APIRouter()
KST = timezone(timedelta(hours=9))
MAX_ITEMS = 3          # 핵심 동인·리스크 최대 개수
MAX_SECTOR = 4         # 섹터 호재·악재 각 최대 개수
MAX_TEXT = 2000        # 칸 하나 최대 글자


# ==================== 칸 정의 (MCP save_card 입력 형식) ====================

def _obj(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": {k: {"type": "string", "description": v} for k, v in props.items()},
            "required": required}


_DRIVER = {"what": "무엇", "now": "지금 상태 — 한두 문장, 숫자는 판단에 꼭 필요한 것 하나만(나열 금지)", "watch": "볼 지표",
           "breaks": "깨지는 조건(숫자나 날짜가 있는 이벤트)", "basis": "근거(장부 이슈 번호)"}
_RISK = {"what": "무엇", "now": "지금 상태 — 한두 문장, 숫자는 하나만", "signal": "먼저 오는 신호",
         "trigger": "현실이 되는 조건",
         "basis": "근거(이슈 번호 또는 출처)"}
_EVENT = {"date": "날짜 YYYY-MM-DD (모르면 YYYY-MM 초·중순·말, 또는 '분기 실적')", "event": "이벤트",
          "watch": "그때 볼 것"}
_SECTOR = {"what": "무엇 (섹터 전체에 걸린 일 — 이 종목만의 이야기는 동인·리스크로)",
           "detail": "자세히 — 2~3문장: 무슨 일이 왜 일어나는지, 규모·시점 숫자 한두 개와 날짜",
           "impact": "이 종목에 어떻게 닿나 (한 줄)",
           "source": "출처 — 장부면 '이슈 n', 아니면 '장부에 없음 · 출처, 날짜'"}
_OUTSIDE = {"what": "무엇", "source": "출처(기준일)", "question": "다음 스터디 질문"}

CARD_SCHEMA = {
    "type": "object",
    "description": "카드 구성 칸. 대화에서 보여 준 카드와 같은 내용.",
    "properties": {
        "oneline": {"type": "string", "description": "한 줄 — 왜 지금 이 종목인가 (60자 안팎)"},
        "view": {**_obj({"market": "시장이 보는 것(출처)", "ours": "우리가 보는 것(이슈 번호)"}, ["market", "ours"]),
                 "description": "시장과 다른 점 (차이가 없으면 ours 에 '시장과 같은 생각')"},
        "drivers": {"type": "array", "maxItems": MAX_ITEMS, "description": "핵심 동인 (최대 3, 중요한 순)",
                    "items": _obj(_DRIVER, ["what", "breaks"])},
        "risks": {"type": "array", "maxItems": MAX_ITEMS, "description": "리스크 (최대 3, 중요한 순)",
                  "items": _obj(_RISK, ["what", "trigger"])},
        "events": {"type": "array", "description": "일정 — 판단을 바꿀 일만 최대 6개(자잘한 행사 빼기), date 는 가능하면 YYYY-MM-DD, 모르면 YYYY-MM 이나 YYYY 상반기", "items": _obj(_EVENT, ["date", "event"])},
        "sector": {"type": "object",
                   "description": "섹터 (종목이 아니라 섹터 전체의 호재·악재. 장부에 섹터 이야기가 많으면 그걸 중심으로, "
                                  "더 중요하거나 더 최근 것은 기업정보·리포트·웹 검색으로 보태고 출처에 '장부에 없음')",
                   "properties": {
                       "name": {"type": "string", "description": "섹터 이름 (예: 'ESS 열관리·냉각 부품')"},
                       "now": {"type": "string", "description": "업황 지금 — 2~3문장: 섹터가 어떤 국면인지(기준 시점)"},
                       "good": {"type": "array", "maxItems": MAX_SECTOR, "description": "섹터 호재 (3~4개, 중요한 순)",
                                "items": _obj(_SECTOR, ["what", "detail", "impact"])},
                       "bad": {"type": "array", "maxItems": MAX_SECTOR, "description": "섹터 악재 (3~4개, 중요한 순)",
                               "items": _obj(_SECTOR, ["what", "detail", "impact"])}}},
        "outside": {"type": "array", "description": "장부 밖 점검", "items": _obj(_OUTSIDE, ["what", "question"])},
        "plan": PLAN_SCHEMA,
    },
    "required": ["oneline", "view", "drivers", "risks"],
}


def _s(v) -> str:
    s = re.sub(r"\s+", " ", str(v if v is not None else "")).strip()
    if len(s) > MAX_TEXT:
        raise ValueError(f"칸 내용이 너무 깁니다 ({MAX_TEXT}자 이하): {s[:30]}…")
    return s


def _short(desc: str) -> str:
    """칸 설명의 앞부분만 ('자세히 — 2~3문장…' → '자세히')."""
    return re.split(r"\s*[—(]", desc, 1)[0].strip()


def _rows(v, keys: dict, need: list[str], label: str, limit: int | None = None) -> list[dict]:
    if v in (None, ""):
        return []
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            raise ValueError(f"{label}: 목록 형식이 아닙니다")
    if not isinstance(v, list):
        raise ValueError(f"{label}: 목록 형식이 아닙니다")
    out = []
    for x in v:
        if not isinstance(x, dict):
            raise ValueError(f"{label}: 항목마다 칸 이름이 있는 객체여야 합니다")
        r = {k: _s(x.get(k)) for k in keys}
        if not any(r.values()):
            continue
        miss = [f"{k}({_short(keys[k])})" for k in need if not r[k]]
        if miss:
            raise ValueError(f"{label} '{r.get('what') or r.get('event') or r.get('issue') or ''}': "
                             f"{', '.join(miss)} 칸이 비어 있습니다")
        out.append(r)
    if limit and len(out) > limit:
        raise ValueError(f"{label}은(는) 최대 {limit}개입니다 (지금 {len(out)}개). "
                         "덜 중요한 것은 빼세요.")
    return out


def normalize(card, code: str | None = None, plan_ready: bool = False) -> dict:
    """save_card 입력을 검사·정리. 잘못되면 ValueError (MCP 가 그대로 오류 문구로 돌려줌).
    code(종목 카드) 가 있으면 계획 칸(plan)을 가격대 후보와 대조 — 후보가 있는데 계획이 없으면 거부(2026-12-18).
    plan_ready = 이미 검사한 계획(save_plan)."""
    if isinstance(card, str):
        try:
            card = json.loads(card)
        except ValueError:
            raise ValueError("card 는 칸별 객체여야 합니다")
    if not isinstance(card, dict):
        raise ValueError("card 는 칸별 객체여야 합니다")
    view = card.get("view") if isinstance(card.get("view"), dict) else {}
    sector = card.get("sector") if isinstance(card.get("sector"), dict) else {}
    d = {
        "oneline": _s(card.get("oneline")),
        "view": {"market": _s(view.get("market")), "ours": _s(view.get("ours"))},
        "drivers": _rows(card.get("drivers"), _DRIVER, ["what", "breaks"], "핵심 동인", MAX_ITEMS),
        "risks": _rows(card.get("risks"), _RISK, ["what", "trigger"], "리스크", MAX_ITEMS),
        "events": _rows(card.get("events"), _EVENT, ["date", "event"], "일정"),
        "sector": {"name": _s(sector.get("name")), "now": _s(sector.get("now")),
                   "good": _rows(sector.get("good"), _SECTOR, ["what", "detail", "impact"], "섹터 호재", MAX_SECTOR),
                   "bad": _rows(sector.get("bad"), _SECTOR, ["what", "detail", "impact"], "섹터 악재", MAX_SECTOR)},
        "outside": _rows(card.get("outside"), _OUTSIDE, ["what", "question"], "장부 밖 점검"),
    }
    if not d["oneline"]:
        raise ValueError("한 줄(oneline)이 비어 있습니다 — 한 줄이 안 써지면 아직 카드를 만들 때가 아닙니다")
    if not d["view"]["ours"]:
        raise ValueError("시장과 다른 점의 '우리가 보는 것'이 비어 있습니다 (차이가 없으면 '시장과 같은 생각')")
    if not d["drivers"]:
        raise ValueError("핵심 동인이 하나도 없습니다")
    p = card.get("plan")
    if plan_ready and isinstance(p, dict):
        d["plan"] = p
    elif code:
        from . import plan as plan_mod
        conn = db.connect(readonly=True)
        try:
            lv = plan_mod.candidates(conn, code)
            if not p:
                if lv.get("zones"):
                    raise ValueError("계획 칸(plan)이 비어 있습니다 — card_start 프롬프트 끝 '계획 칸' 지시대로 "
                                     "가격대 후보에서 가격대 2~4개(조심 하나 포함)를 골라 card.plan 에 넣으세요.")
                p = {}
            d["plan"] = plan_mod.normalize(conn, code, p, lv)
        finally:
            conn.close()
    elif isinstance(p, dict):
        d["plan"] = p
    return d


def summary(d: dict) -> dict:
    """저장된 칸 요약 (save_card 응답 — 무엇이 들어갔는지 Claude 가 바로 확인)."""
    sec = d["sector"]
    return {"한 줄": bool(d["oneline"]), "핵심 동인": len(d["drivers"]), "리스크": len(d["risks"]),
            "섹터 이름": sec.get("name") or "(없음)", "업황 지금": bool(sec.get("now")),
            "섹터 호재": len(sec["good"]), "섹터 악재": len(sec["bad"]),
            "일정": len(d["events"]), "장부 밖 점검": len(d["outside"]),
            "계획 가격대": len((d.get("plan") or {}).get("levels") or []),
            "기다리는 것": len((d.get("plan") or {}).get("waiting") or [])}


def unknown_keys(card) -> list[str]:
    """칸 정의에 없는 이름 (오래된 도구 설명으로 짐작한 이름이면 그 내용은 저장되지 않음 → 알려 줌)."""
    if isinstance(card, str):
        try:
            card = json.loads(card)
        except ValueError:
            return []
    if not isinstance(card, dict):
        return []
    props = CARD_SCHEMA["properties"]
    out = [k for k in card if k not in props]
    item_keys = {"drivers": _DRIVER, "risks": _RISK, "events": _EVENT, "outside": _OUTSIDE}
    for name, keys in item_keys.items():
        for x in card.get(name) or []:
            if isinstance(x, dict):
                out += [f"{name}.{k}" for k in x if k not in keys]
    if isinstance(card.get("view"), dict):
        out += [f"view.{k}" for k in card["view"] if k not in ("market", "ours")]
    if isinstance(card.get("plan"), dict):
        pp = props["plan"]["properties"]
        server = {"base_date", "close", "score", "families", "held20", "base20", "dist"}   # 서버가 붙이는 값
        out += [f"plan.{k}" for k in card["plan"] if k not in pp and k not in server]
        for x in card["plan"].get("levels") or []:
            if isinstance(x, dict):
                out += [f"plan.levels.{k}" for k in x if k not in pp["levels"]["items"]["properties"] and k not in server]
    sec = card.get("sector")
    if isinstance(sec, dict):
        out += [f"sector.{k}" for k in sec if k not in props["sector"]["properties"]]
        for side in ("good", "bad"):
            for x in sec.get(side) or []:
                if isinstance(x, dict):
                    out += [f"sector.{side}.{k}" for k in x if k not in _SECTOR]
    return sorted(set(out))


# ==================== 마크다운 ({카드} 변수·스터디 시작용) ====================

def to_markdown(d: dict, as_of: str = "") -> str:
    L = ["## 카드" + (f" (기준일 {as_of})" if as_of else ""), "", f"**한 줄** {d['oneline']}", "",
         "**시장과 다른 점**", f"- 시장이 보는 것: {d['view']['market'] or '-'}",
         f"- 우리가 보는 것: {d['view']['ours']}", "", "**핵심 동인**"]
    for i, x in enumerate(d["drivers"], 1):
        L.append(f"{i}. {x['what']} / 지금 상태: {x['now'] or '-'} / 볼 지표: {x['watch'] or '-'}"
                 f" / 깨지는 조건: {x['breaks']} / 근거: {x['basis'] or '-'}")
    L += ["", "**리스크**"]
    for i, x in enumerate(d["risks"], 1):
        L.append(f"{i}. {x['what']} / 지금 상태: {x['now'] or '-'} / 먼저 오는 신호: {x['signal'] or '-'}"
                 f" / 현실이 되는 조건: {x['trigger']}"
                 f" / 근거: {x['basis'] or '-'}")
    sec = d["sector"]
    if sec.get("name") or sec.get("now"):
        L += ["", f"**섹터** {sec.get('name') or ''}".rstrip()] + ([f"업황 지금: {sec['now']}"] if sec.get("now") else [])
    for key, title in (("good", "섹터 호재"), ("bad", "섹터 악재")):
        if sec[key]:
            L += ["", f"**{title}**"] + [f"- {x['what']}: {x.get('detail') or ''} → 이 종목: {x['impact']}"
                                        f" ({x['source'] or '출처 없음'})" for x in sec[key]]
    if d["events"]:
        L += ["", "**일정**"] + [f"- {x['date']} | {x['event']} | {x['watch'] or '-'}" for x in d["events"]]
    if d.get("plan"):
        from .plan import markdown as plan_md
        L += plan_md(d["plan"])
    if d["outside"]:
        L += ["", "**장부 밖 점검**"] + [f"- {x['what']} ({x['source'] or '출처 없음'}) → 질문: {x['question']}"
                                     for x in d["outside"]]
    return "\n".join(L)


_RE_YMD = re.compile(r"(\d{4})-(\d{2})(?:-(\d{2}))?\s*(초|중순|중|말)?")


def _date_key(s: str) -> str:
    """'2026-11-30' → 그대로, '2027-03 중순' → '2027-03-15' (정렬용). 날짜 없으면 ''."""
    m = _RE_YMD.search(s or "")
    if not m:
        return ""
    y, mo, dd, part = m.groups()
    if not dd:
        dd = {"초": "05", "중": "15", "중순": "15"}.get(part, "28")
    return f"{y}-{mo}-{dd}"


# ==================== 가격 위치 ({가격위치} 변수, TRP 계산) ====================

def _d(s: str | None) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 else (s or "")


def _pct(a, b) -> str:
    return f"{(a / b - 1) * 100:+.1f}%" if a and b else "-"


def price_position(conn, code: str) -> str:
    bars = conn.execute("SELECT date, high, low, close, trade_value, is_final FROM daily_bars WHERE code=? "
                        "ORDER BY date DESC LIMIT 250", (code,)).fetchall()
    if not bars:
        return "일봉 없음 (수집 전)"
    last = bars[0]
    c = last["close"]
    out = [f"기준: {_d(last['date'])} 종가{'' if last['is_final'] else '(장중 잠정)'} — TRP DB, 매일 저녁 수집"]

    def back(n):
        return bars[n]["close"] if len(bars) > n else None
    out.append(f"- 현재가 {c:,}원 · 수익률 20일 {_pct(c, back(20))} / 60일 {_pct(c, back(60))}"
               f" / 120일 {_pct(c, back(120))}")
    hi = max(bars, key=lambda b: b["high"])
    lo = min(bars, key=lambda b: b["low"])
    span = hi["high"] - lo["low"]
    pos = f" · 구간 위치 {(c - lo['low']) / span * 100:.0f}% (0=저가, 100=고가)" if span > 0 else ""
    out.append(f"- {len(bars)}일 고가 {hi['high']:,}({_d(hi['date'])}, 대비 {_pct(c, hi['high'])})"
               f" / 저가 {lo['low']:,}({_d(lo['date'])}, 대비 {_pct(c, lo['low'])}){pos}")
    tv = [b["trade_value"] or 0 for b in bars]
    if len(tv) >= 20 and sum(tv[:20]):
        a5, a20 = sum(tv[:5]) / 5, sum(tv[:20]) / 20
        out.append(f"- 거래대금 5일 평균 {a5 / 1e8:,.0f}억 / 20일 평균 {a20 / 1e8:,.0f}억 (5일÷20일 {a5 / a20:.1f}배)")
    for n in (20, 60):
        f = conn.execute("SELECT COUNT(*) k, SUM(foreign_) fo, SUM(institution) ins, SUM(individual) ind "
                         "FROM (SELECT * FROM investor_flows WHERE code=? ORDER BY date DESC LIMIT ?)",
                         (code, n)).fetchone()
        if f["k"]:
            out.append(f"- 수급 최근 {f['k']}일 순매수(백만원): 외국인 {f['fo'] or 0:+,} / 기관 {f['ins'] or 0:+,}"
                       f" / 개인 {f['ind'] or 0:+,}")
        elif n == 20:
            out.append("- 수급: 수집 전")
    sh = conn.execute("SELECT date, short_weight FROM short_selling WHERE code=? ORDER BY date DESC LIMIT 20",
                      (code,)).fetchall()
    w = [r["short_weight"] for r in sh if r["short_weight"] is not None]
    if w:
        out.append(f"- 공매도 비중(거래 대비): 최근 {w[0]:.1f}% ({_d(sh[0]['date'])}) / 20일 평균 {sum(w) / len(w):.1f}%")
    else:
        out.append("- 공매도: 수집 전")
    info = conn.execute("SELECT date, per, pbr, market_cap FROM stock_info WHERE code=? ORDER BY date DESC LIMIT 1",
                        (code,)).fetchone()
    if info:
        cap = f"시총 {info['market_cap']:,}억" if info["market_cap"] else ""
        out.append("- 밸류(" + _d(info["date"]) + " 기본정보): " + " · ".join(x for x in (
            cap, f"PER {info['per']:.1f}" if info["per"] else "PER -", f"PBR {info['pbr']:.2f}" if info["pbr"] else "")
            if x))
    est = conn.execute("SELECT period, op, np, eps FROM consensus WHERE code=? AND freq='A' AND is_est=1 "
                       "ORDER BY period LIMIT 2", (code,)).fetchall()
    if est:
        parts = []
        for e in est:
            fper = f", 현재가 기준 PER {c / e['eps']:.1f}" if e["eps"] and e["eps"] > 0 else ""
            parts.append(f"{e['period'][:4]}E 영업이익 {e['op']:,.0f}억 · 순이익 {e['np']:,.0f}억{fper}"
                         if e["op"] is not None and e["np"] is not None else f"{e['period'][:4]}E 값 일부 없음")
        out.append("- 컨센서스: " + " / ".join(parts))
    else:
        out.append("- 컨센서스: 수집 안 함 (종목상세 재무상태의 컨센서스 토글)")
    since = (datetime.now(KST) - timedelta(days=90)).strftime("%Y%m%d")
    tps = conn.execute("SELECT target_price FROM reports WHERE code=? AND date>=? AND target_price>0",
                       (code, since)).fetchall()
    if tps:
        avg = sum(r["target_price"] for r in tps) / len(tps)
        out.append(f"- 최근 90일 리포트 목표가 평균 {avg:,.0f}원 ({len(tps)}건, 현재가 대비 {_pct(avg, c)})")
    else:
        out.append("- 최근 90일 목표가 있는 리포트 없음 (리포트 매일 수집이 꺼져 있으면 비어 있음)")
    out.append(_near_levels(conn, code))
    return "\n".join(out)


def _near_levels(conn, code: str) -> str:
    """가까운 가격대 (TRP 가격대 후보 중 현재가 바로 위·아래 구간) — {가격위치}에 한 줄."""
    from . import levels
    try:
        lv = levels.compute(conn, code)
    except Exception:                         # noqa: BLE001 — 가격 위치 전체를 막지 않음
        return "- 가까운 가격대: 계산 실패"
    zs = lv.get("zones") or []
    if not zs:
        return "- 가까운 가격대: 후보 없음"

    def f(z):
        rng = f"{z['lo']:,}" if z["lo"] == z["hi"] else f"{z['lo']:,}~{z['hi']:,}"
        p = z.get("prob")
        held = f", 과거 20일 지킴 {p['held20']:.0f}%" if p else ""
        return f"{rng}원({z['dist']:+.1f}%, 겹침 {z['score']}{held})"
    at = [z for z in zs if z["side"] == "at"]
    up = [z for z in zs if z["side"] == "above"]
    dn = [z for z in zs if z["side"] == "below"]
    parts = []
    if up:
        parts.append("위 " + f(min(up, key=lambda z: z["lo"])))
    if at:
        parts.append("지금 걸친 구간 " + f(at[0]))
    if dn:
        parts.append("아래 " + f(max(dn, key=lambda z: z["hi"])))
    return "- 가까운 가격대(TRP 가격대 후보): " + " / ".join(parts)


# ==================== 저장 ====================

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save(ledger_id: int, card, user: str | None, code: str | None = None, plan_ready: bool = False) -> dict:
    d = normalize(card, code, plan_ready)
    as_of = datetime.now(KST).strftime("%Y-%m-%d")
    raw = to_markdown(d, as_of)
    checks = [{"date": x["date"], "key": _date_key(x["date"]), "what": x["event"]} for x in d["events"]]
    data = json.dumps(d, ensure_ascii=False)
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM ledgers WHERE id=?", (ledger_id,)).fetchone():
            raise ValueError("장부 없음")
        last = conn.execute("SELECT data FROM ledger_cards WHERE ledger_id=? ORDER BY id DESC LIMIT 1",
                            (ledger_id,)).fetchone()
        if not (last and last["data"] == data):
            conn.execute("INSERT INTO ledger_cards(ledger_id, raw, data, as_of, oneline, checks, saved_by, saved_at) "
                         "VALUES(?,?,?,?,?,?,?,?)",
                         (ledger_id, raw, data, as_of, d["oneline"], json.dumps(checks, ensure_ascii=False),
                          user, _now()))
            conn.commit()
        n = conn.execute("SELECT COUNT(*) FROM ledger_cards WHERE ledger_id=?", (ledger_id,)).fetchone()[0]
        return {"versions": n, "as_of": as_of, "saved": summary(d), "ignored": unknown_keys(card)}
    finally:
        conn.close()


# ==================== 읽기 API ====================

def _row(r) -> dict:
    d = dict(r)
    try:
        d["data"] = json.loads(d["data"]) if d.get("data") else None
    except ValueError:
        d["data"] = None
    return d


def info(conn, lid: int) -> dict | None:
    """장부 화면 머리용 요약 (최신 판)."""
    r = conn.execute("SELECT id, as_of, oneline, saved_by, saved_at FROM ledger_cards WHERE ledger_id=? "
                     "ORDER BY id DESC LIMIT 1", (lid,)).fetchone()
    if not r:
        return None
    n = conn.execute("SELECT COUNT(*) FROM ledger_cards WHERE ledger_id=?", (lid,)).fetchone()[0]
    return {**dict(r), "versions": n}


@router.get("/api/ledgers/{lid}/card")
def ledger_card(lid: int, v: int | None = None):
    """카드 (최신, 또는 ?v=판 id) + 판 목록."""
    conn = db.connect(readonly=True)
    try:
        q = "SELECT id, raw, data, as_of, saved_by, saved_at FROM ledger_cards WHERE ledger_id=?"
        r = conn.execute(q + " AND id=?", (lid, v)).fetchone() if v else \
            conn.execute(q + " ORDER BY id DESC LIMIT 1", (lid,)).fetchone()
        if not r:
            raise HTTPException(404, "카드 없음")
        versions = [dict(x) for x in conn.execute(
            "SELECT id, as_of, saved_by, saved_at FROM ledger_cards WHERE ledger_id=? ORDER BY id DESC", (lid,))]
        out = {**_row(r), "versions": versions}
        from .plan import stock_code_of_ledger
        code = stock_code_of_ledger(conn, lid)
        out["close_now"] = _close_now(conn, code) if code else None
        return out
    finally:
        conn.close()


@router.delete("/api/cards/{cid}")
def delete_card(cid: int):
    """카드 판 하나 삭제 (화면은 확인 단어 입력 후)."""
    conn = db.connect()
    try:
        if not conn.execute("DELETE FROM ledger_cards WHERE id=?", (cid,)).rowcount:
            raise HTTPException(404, "카드 없음")
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.get("/api/stocks/{code}/cards")
def stock_cards(code: str):
    """이 종목에 연결된 장부들의 최신 카드 (종목상세 '핵심사항', 종목 → 섹터 → 시황 순). 이전 판은 주지 않는다."""
    conn = db.connect(readonly=True)
    try:
        rows = conn.execute(
            "SELECT l.id AS ledger_id, l.kind, l.target, c.id, c.raw, c.data, c.as_of, c.saved_by, c.saved_at "
            "FROM ledger_stocks ls JOIN ledgers l ON l.id=ls.ledger_id "
            "JOIN ledger_cards c ON c.id=(SELECT MAX(id) FROM ledger_cards WHERE ledger_id=l.id) "
            "WHERE ls.code=? "
            "ORDER BY CASE l.kind WHEN '종목' THEN 0 WHEN '섹터' THEN 1 ELSE 2 END, l.target", (code,)).fetchall()
        now = _close_now(conn, code)
        return [{**_row(r), "close_now": now, "code": code} for r in rows]
    finally:
        conn.close()


def _close_now(conn, code: str):
    """계획 칸의 '지금 대비' 표시용 최신 종가 (확정 봉)."""
    r = conn.execute("SELECT date, close FROM daily_bars WHERE code=? AND is_final=1 ORDER BY date DESC LIMIT 1",
                     (code,)).fetchone()
    return {"date": r["date"], "close": r["close"]} if r else None
