"""행동 규칙 (2026-12-25): 모든 종목에 똑같이 적용하는 '이런 일이 나면 이렇게 한다' 규칙.

규칙 하나 = 조건 몇 개(모두 맞아야) + 문구(가지고 있다면 / 없다면). 조건은 서버가 이미 계산하는 것만 고른다:
  신호(signals.py 사건 — 기준일에 난 것) · 가격 알림(daily.plan_position) · 추세 단계 ·
  1년 범위 위치 %(종가·그날 고가) · 그날 등락 % · 거래량 ÷ 20일 평균 · 20일 고점 대비 %.
매일 점검 저장 때 맞는 규칙을 data.actions 로 붙인다 → 화면 알림 아래 '⚑ 규칙 — 가지고 있다면: …'.
설정 '행동 규칙' 탭에서 두 사람이 함께 추가·수정·끄기·삭제. 표 action_rules (비었으면 예시 하나를 넣음).
매수·매도 예측이 아니라 '미리 정한 대로 한다'를 확인하는 용도.
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from .. import db

router = APIRouter()

OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b}
STAGES = ["바닥", "상승", "천장", "하락"]
ALERTS = ["이탈", "돌파", "근접", "아래 1 이탈", "아래 2 이탈", "위 1 돌파", "위 2 돌파", "아래 1 근접", "위 1 근접"]
# 조건 종류: 화면 이름 · 값 종류(signal = 신호 키, alert·stage = 목록, num = 숫자 + 비교) · 단위
CONDS = {
    "signal": {"label": "신호가 남 (그날)", "kind": "signal"},
    "alert": {"label": "가격 알림", "kind": "list", "values": ALERTS},
    "stage": {"label": "추세", "kind": "list", "values": STAGES},
    "range_pos": {"label": "1년 가격 범위 위치 (종가)", "kind": "num", "unit": "%"},
    "hi_pos": {"label": "1년 가격 범위 위치 (그날 고가)", "kind": "num", "unit": "%"},
    "chg": {"label": "그날 등락", "kind": "num", "unit": "%"},
    "vol_x": {"label": "거래량 ÷ 20일 평균", "kind": "num", "unit": "배"},
    "from_high20": {"label": "20일 고점 대비", "kind": "num", "unit": "%"},
}
DEFAULT_RULES = [
    {"name": "고점 장대 음봉", "conds": [{"type": "signal", "value": "vol_down"}, {"type": "chg", "op": "<=", "value": -5},
                                    {"type": "hi_pos", "op": ">=", "value": 85}],
     "hold": "비중 50% 축소", "nohold": ""},
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS action_rules (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, conds TEXT NOT NULL,
        hold TEXT NOT NULL DEFAULT '', nohold TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
        pos INTEGER, updated_by TEXT, updated_at TEXT)""")
    if not conn.execute("SELECT 1 FROM action_rules LIMIT 1").fetchone() and not conn.execute(
            "SELECT 1 FROM meta WHERE key='action_rules_seeded'").fetchone():
        for i, r in enumerate(DEFAULT_RULES):
            conn.execute("INSERT INTO action_rules(name, conds, hold, nohold, pos, updated_by, updated_at) VALUES(?,?,?,?,?,?,?)",
                         (r["name"], json.dumps(r["conds"], ensure_ascii=False), r["hold"], r["nohold"], i, "기본", _now()))
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('action_rules_seeded', '1')")
    conn.commit()


def rules(conn, only_on: bool = False) -> list[dict]:
    try:
        rows = conn.execute("SELECT * FROM action_rules " + ("WHERE enabled=1 " if only_on else "")
                            + "ORDER BY COALESCE(pos, id), id").fetchall()
    except Exception:            # 표 없음 (initdb 전)
        return []
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["conds"] = json.loads(d["conds"] or "[]")
        except ValueError:
            d["conds"] = []
        d["enabled"] = bool(d["enabled"])
        out.append(d)
    return out


def metrics(conn, code: str, base: str | None) -> dict:
    """조건 숫자: 그날 등락 · 거래량 ÷ 20일 평균 · 1년 범위 위치 · 20일 고점 대비 (기준일까지 확정 일봉)."""
    q = ("SELECT date, high, low, close, volume FROM daily_bars WHERE code=? AND is_final=1 "
         + ("AND date<=? " if base else "") + "ORDER BY date DESC LIMIT 250")
    b = conn.execute(q, (code, base) if base else (code,)).fetchall()
    if len(b) < 2 or not b[0]["close"]:
        return {}
    c = b[0]["close"]
    m = {"date": b[0]["date"]}
    if b[1]["close"]:
        m["chg"] = (c / b[1]["close"] - 1) * 100
    v20 = [x["volume"] for x in b[1:21] if x["volume"]]
    if v20 and b[0]["volume"]:
        m["vol_x"] = b[0]["volume"] / (sum(v20) / len(v20))
    hi, lo = max(x["high"] for x in b), min(x["low"] for x in b if x["low"])
    if hi > lo:
        m["range_pos"] = (c - lo) / (hi - lo) * 100
        m["hi_pos"] = (b[0]["high"] - lo) / (hi - lo) * 100     # 장대 음봉은 종가가 많이 내려와 있어 '고점에서'는 고가로 본다
    h20 = max(x["high"] for x in b[:20])
    if h20:
        m["from_high20"] = (c / h20 - 1) * 100
    return m


def _cond_text(cd: dict, names: dict) -> str:
    t = cd.get("type")
    spec = CONDS.get(t, {})
    if t == "signal":
        return f"신호 '{names.get(cd.get('value'), cd.get('value'))}'"
    if spec.get("kind") == "list":
        return f"{spec['label']} {cd.get('value')}"
    op = "이상" if cd.get("op") == ">=" else "이하"
    return f"{spec.get('label', t)} {cd.get('value')}{spec.get('unit', '')} {op}"


def evaluate(conn, code: str, base: str | None, pp: dict | None = None) -> list[dict]:
    """맞는 규칙 [{id, name, hold, nohold, why}] — why = 조건마다 실제 값."""
    rs = rules(conn, only_on=True)
    if not rs:
        return []
    from . import signals as S
    m = metrics(conn, code, base)
    if not m:
        return []
    day = m["date"]
    evs = None
    st = None
    names = {s["key"]: S._fmt(s["chip"], S.GROUP_PARAMS.get(s["group"], {})) for s in S.SIGNALS}
    out = []
    for r in rs:
        why, ok = [], bool(r["conds"])
        for cd in r["conds"]:
            t, v = cd.get("type"), cd.get("value")
            if t == "signal":
                if evs is None:
                    evs = [e for e in S.events(conn, code, base) if e["date"] == day]
                e = next((e for e in evs if e["key"] == v), None)
                ok = ok and e is not None
                if e:
                    why.append(f"{e['chip']}")
            elif t == "alert":
                lab = (pp or {}).get("label") or ""
                hit = bool(lab) and (lab == v or lab.endswith(" " + str(v)))
                ok = ok and hit
                if hit:
                    why.append(lab)
            elif t == "stage":
                if st is None:
                    st = S.stage(conn, code, base) or {}
                hit = st.get("label") == v
                ok = ok and hit
                if hit:
                    why.append(f"추세 {v}")
            elif t in ("range_pos", "hi_pos", "chg", "vol_x", "from_high20"):
                x = m.get(t)
                f = OPS.get(cd.get("op"))
                try:
                    hit = x is not None and f is not None and f(x, float(v))
                except (TypeError, ValueError):
                    hit = False
                ok = ok and hit
                if x is not None:
                    unit = CONDS[t]["unit"]
                    why.append(f"{CONDS[t]['label']} {x:+.1f}{unit}" if t in ("chg", "from_high20")
                               else f"{CONDS[t]['label']} {x:.1f}{unit}" if t == "vol_x" else f"{CONDS[t]['label']} {x:.0f}{unit}")
            else:
                ok = False
            if not ok:
                break
        if ok:
            out.append({"id": r["id"], "name": r["name"], "hold": r["hold"], "nohold": r["nohold"], "why": " · ".join(why)})
    return out


def actions_text(acts: list[dict]) -> str:
    """매일 점검 {오늘데이터}에 넣는 줄 (AI 참고)."""
    if not acts:
        return ""
    L = ["\n## 행동 규칙 (두 사람이 정해 둔 규칙 — 오늘 맞음, 서버가 저장 때 화면에 붙임)"]
    for a in acts:
        L.append(f"- {a['name']} ({a['why']}) — 가지고 있다면: {a['hold'] or '-'} / 없다면: {a['nohold'] or '-'}")
    return "\n".join(L)


# ==================== 설정 화면 API ====================

def _check(body: dict) -> dict:
    from . import signals as S
    name = " ".join(str(body.get("name") or "").split())[:40]
    if not name:
        raise HTTPException(400, "규칙 이름을 넣으세요")
    conds = body.get("conds") or []
    if not isinstance(conds, list) or not conds:
        raise HTTPException(400, "조건을 하나 이상 넣으세요")
    out = []
    keys = {s["key"] for s in S.SIGNALS}
    for cd in conds[:8]:
        t = (cd or {}).get("type")
        spec = CONDS.get(t)
        if not spec:
            raise HTTPException(400, f"모르는 조건: {t}")
        v = cd.get("value")
        if spec["kind"] == "signal":
            if v not in keys:
                raise HTTPException(400, f"모르는 신호: {v}")
            out.append({"type": t, "value": v})
        elif spec["kind"] == "list":
            if v not in spec["values"]:
                raise HTTPException(400, f"{spec['label']}: {', '.join(spec['values'])} 중 하나")
            out.append({"type": t, "value": v})
        else:
            if cd.get("op") not in OPS:
                raise HTTPException(400, f"{spec['label']}: 이상(>=) 또는 이하(<=)")
            try:
                fv = float(v)
            except (TypeError, ValueError):
                raise HTTPException(400, f"{spec['label']}: 숫자를 넣으세요")
            out.append({"type": t, "op": cd["op"], "value": fv})
    hold = " ".join(str(body.get("hold") or "").split())[:120]
    nohold = " ".join(str(body.get("nohold") or "").split())[:120]
    if not hold and not nohold:
        raise HTTPException(400, "문구(가지고 있다면 / 없다면)를 하나 이상 넣으세요")
    return {"name": name, "conds": out, "hold": hold, "nohold": nohold}


async def _user(request: Request):
    from .app import _current_user
    return (_current_user(request) or {}).get("username")


@router.get("/api/action-rules")
def list_rules():
    from . import signals as S
    conn = db.connect()
    try:
        ensure(conn)
        rs = rules(conn)
        names = {s["key"]: S._fmt(s["chip"], S.GROUP_PARAMS.get(s["group"], {})) for s in S.SIGNALS}
        for r in rs:
            r["conds_text"] = [_cond_text(c, names) for c in r["conds"]]
        return {"rules": rs, "conds": CONDS,
                "signals": [{"key": s["key"], "chip": names[s["key"]], "group": S.GROUPS.get(s["group"], s["group"])}
                            for s in S.SIGNALS if not s["key"].startswith("stage")]}
    finally:
        conn.close()


@router.post("/api/action-rules")
async def add_rule(request: Request):
    r = _check(await request.json())
    user = await _user(request)
    conn = db.connect()
    try:
        ensure(conn)
        pos = (conn.execute("SELECT MAX(COALESCE(pos, id)) FROM action_rules").fetchone()[0] or 0) + 1
        cur = conn.execute("INSERT INTO action_rules(name, conds, hold, nohold, pos, updated_by, updated_at) VALUES(?,?,?,?,?,?,?)",
                           (r["name"], json.dumps(r["conds"], ensure_ascii=False), r["hold"], r["nohold"], pos, user, _now()))
        conn.commit()
        return {"ok": True, "id": cur.lastrowid}
    finally:
        conn.close()


@router.put("/api/action-rules/{rid}")
async def edit_rule(rid: int, request: Request):
    body = await request.json()
    user = await _user(request)
    conn = db.connect()
    try:
        ensure(conn)
        if not conn.execute("SELECT 1 FROM action_rules WHERE id=?", (rid,)).fetchone():
            raise HTTPException(404, "없는 규칙")
        if set(body) == {"enabled"}:
            conn.execute("UPDATE action_rules SET enabled=?, updated_by=?, updated_at=? WHERE id=?",
                         (1 if body["enabled"] else 0, user, _now(), rid))
        else:
            r = _check(body)
            conn.execute("UPDATE action_rules SET name=?, conds=?, hold=?, nohold=?, updated_by=?, updated_at=? WHERE id=?",
                         (r["name"], json.dumps(r["conds"], ensure_ascii=False), r["hold"], r["nohold"], user, _now(), rid))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.delete("/api/action-rules/{rid}")
def del_rule(rid: int):
    conn = db.connect()
    try:
        ensure(conn)
        conn.execute("DELETE FROM action_rules WHERE id=?", (rid,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()
