"""종목 분류 (2026-12-16): 섹터 1 · 세부 업종 1 · 테마 최대 3(핵심·관련) + 한 줄 근거.

흐름: 서버가 재료를 모은다(stock_summaries = 네이버 기업개요, cli overview-batch 매달) →
claude.ai(예약 작업 또는 대화)가 MCP class_list 로 40종목씩 재료를 받아 분류 → save_class 로 저장.
- 이름은 이름 사전(class_terms, status='active') 안에서만. 사전에 없는 테마는 저장하지 않고 '제안'(status='proposed')으로 받는다.
- 사람이 고친 종목(manual=1)은 자동 분류가 덮어쓰지 않는다. 그 뒤 기업개요가 바뀌면 화면에 '다시 보기'(계산).
- 다시 분류 대상: 분류 없음 · 기업개요 지문이 바뀜 · 분류한 지 STALE_DAYS 지남.
- 여러 작업자가 나눠 돌릴 수 있게 class_list(part, parts) = 종목코드 % parts == part.
화면용 API: /api/class/terms, /api/class/stats, /api/stocks/{code}/class (GET·PUT = 사람이 고치기).
"""
import hashlib
import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from .. import db
from ..class_defaults import MAX_THEMES

router = APIRouter()

STALE_DAYS = 180          # 기업개요가 그대로여도 이만큼 지나면 다시 분류
LIST_MAX = 50             # class_list 한 번에 최대
SUMMARY_CHARS = 700       # 재료로 주는 기업개요 길이
LEVELS = ("core", "related")

INSTRUCTION = (
    "종목마다 재료(name·kiwoom_sector·kiwoom_themes·summary)를 읽고 분류해 save_class 로 저장한다. 사용자 확인 없이 바로 저장.\n"
    "- sector: terms.sectors 의 이름 하나. industry: 그 섹터의 industries 중 하나 (다른 섹터 것 금지).\n"
    "- themes: terms.themes 이름 중 최대 3개. level = core(이 이야기에 주가가 실제로 움직임, 주력 사업) | related(걸쳐 있음, 매출 일부).\n"
    "  pct = 그 테마 관련 매출 비중(%) 대략값 — summary 에 근거가 있을 때만, 모르면 빼라. 맞는 테마가 없으면 빈 목록이 정상.\n"
    "  테마는 '시장에서 여러 종목이 함께 움직이는 묶음'이다. 돈 버는 방식(기술수출)·한두 종목짜리 좁은 기술은 테마로 붙이지 말고 reason 에 쓴다.\n"
    "- 사전에 없지만 여러 종목에 꼭 필요한 테마는 new_themes 에 {name, why} 로 제안만 하라(그 종목 themes 에는 넣지 않는다).\n"
    "- reason: 한 줄(최대 80자). 무엇을 팔아 돈을 버는지 + 테마 근거. 숫자 나열 금지.\n"
    "- 키움 업종·키움 테마는 참고만 (오래되거나 넓다). summary 가 없으면 이름·키움 정보·알고 있는 지식으로 하되 reason 끝에 '(개요 없음)'.\n"
    "- 지주회사는 sector=지주. 스팩·리츠는 오지 않는다.\n"
    "- current 가 있으면 지난 분류다. 사업이 그대로면 같은 이름을 유지해 흔들리지 않게 하라.\n"
    "- 한 번에 받은 종목을 모두 저장한 뒤 class_list 를 다시 불러 remaining 이 0 이 될 때까지 반복한다."
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def src_hash(summary: str | None) -> str | None:
    return hashlib.sha256(summary.strip().encode()).hexdigest()[:16] if summary and summary.strip() else None


# ==================== 이름 사전 ====================

def terms(conn, all_status: bool = False) -> dict:
    rows = [dict(r) for r in conn.execute(
        "SELECT kind, name, parent, description, status, sort, sector_theme_id, proposed_by, proposed_note, "
        "updated_by, updated_at FROM class_terms ORDER BY kind, sort, name")]
    act = [r for r in rows if r["status"] == "active"]
    sectors = [{"name": r["name"], "description": r["description"],
                "industries": [i["name"] for i in act if i["kind"] == "industry" and i["parent"] == r["name"]]}
               for r in act if r["kind"] == "sector"]
    themes = [{"name": r["name"], "description": r["description"]} for r in act if r["kind"] == "theme"]
    out = {"sectors": sectors, "themes": themes}
    if all_status:
        out["rows"] = rows
    return out


def _valid(conn) -> tuple[dict, set]:
    t = terms(conn)
    return {s["name"]: set(s["industries"]) for s in t["sectors"]}, {x["name"] for x in t["themes"]}


# ==================== 대상 ====================

def _kw_themes(conn) -> dict:
    """키움 테마 최신 스냅숏: code → [테마 이름]."""
    d = conn.execute("SELECT MAX(date) FROM sector_kw_groups").fetchone()[0]
    out: dict = {}
    if not d:
        return out
    for r in conn.execute("SELECT m.code, g.name FROM sector_kw_members m JOIN sector_kw_groups g "
                          "ON g.date=m.date AND g.grp_cd=m.grp_cd WHERE m.date=?", (d,)):
        out.setdefault(r["code"], []).append(r["name"])
    return out


def _current(conn, code: str) -> dict | None:
    c = conn.execute("SELECT * FROM stock_class WHERE code=?", (code,)).fetchone()
    if not c:
        return None
    th = [dict(r) for r in conn.execute(
        "SELECT theme, level, pct FROM stock_class_themes WHERE code=? ORDER BY level, theme", (code,))]
    return {"sector": c["sector"], "industry": c["industry"], "themes": th, "reason": c["reason"],
            "classified_at": c["classified_at"], "classified_by": c["classified_by"], "manual": bool(c["manual"]),
            "src_hash": c["src_hash"]}


def todo(conn) -> list[dict]:
    """다시 분류할 종목 (거래정지 제외, 사람이 고친 종목 제외). 기업개요 있는 종목 먼저."""
    stale = (datetime.now(timezone.utc) - timedelta(days=STALE_DAYS)).isoformat()
    out = []
    for r in conn.execute(
            "SELECT s.code, s.name, s.market, s.sector AS kw_sector, ss.summary, "
            "c.src_hash, c.classified_at, c.manual FROM stocks s "
            "LEFT JOIN stock_summaries ss ON ss.code=s.code LEFT JOIN stock_class c ON c.code=s.code "
            "WHERE COALESCE(s.is_suspended,0)=0 ORDER BY s.code"):
        if r["manual"]:
            continue
        h = src_hash(r["summary"])
        if r["classified_at"] is None:
            why = "new"
        elif h and h != r["src_hash"]:
            why = "changed"
        elif r["classified_at"] < stale:
            why = "stale"
        else:
            continue
        out.append({**dict(r), "hash": h, "why": why})
    out.sort(key=lambda x: (x["summary"] is None, x["code"]))
    return out


def class_list(conn, limit: int = 40, part: int = 0, parts: int = 1) -> dict:
    limit = max(1, min(LIST_MAX, int(limit or 40)))
    parts = max(1, int(parts or 1))
    part = int(part or 0) % parts
    all_todo = todo(conn)
    mine = [x for x in all_todo if int(x["code"]) % parts == part]
    kw = _kw_themes(conn)
    items = []
    for x in mine[:limit]:
        cur = _current(conn, x["code"])
        s = (x["summary"] or "").strip()
        items.append({"code": x["code"], "name": x["name"], "market": x["market"], "why": x["why"],
                      "kiwoom_sector": x["kw_sector"], "kiwoom_themes": kw.get(x["code"], [])[:12],
                      "summary": (s[:SUMMARY_CHARS] + ("…" if len(s) > SUMMARY_CHARS else "")) or None,
                      "current": {k: cur[k] for k in ("sector", "industry", "themes", "reason")} if cur else None})
    return {"remaining": len(mine), "remaining_all": len(all_todo), "returned": len(items),
            "max_themes": MAX_THEMES, "terms": terms(conn), "items": items, "instruction": INSTRUCTION}


# ==================== 저장 ====================

def _snapshot(conn, code: str) -> dict | None:
    c = _current(conn, code)
    return {"sector": c["sector"], "industry": c["industry"],
            "themes": [{"theme": t["theme"], "level": t["level"]} for t in c["themes"]]} if c else None


def _write(conn, code: str, sector: str, industry: str, themes: list, reason: str, h, actor: str, manual: bool):
    before = _snapshot(conn, code)
    now = _now()
    conn.execute(
        "INSERT INTO stock_class(code,sector,industry,reason,src_hash,classified_at,classified_by,manual) "
        "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET sector=excluded.sector, industry=excluded.industry, "
        "reason=excluded.reason, src_hash=excluded.src_hash, classified_at=excluded.classified_at, "
        "classified_by=excluded.classified_by, manual=excluded.manual",
        (code, sector, industry, reason, h, now, actor, 1 if manual else 0))
    conn.execute("DELETE FROM stock_class_themes WHERE code=?", (code,))
    for t in themes:
        conn.execute("INSERT INTO stock_class_themes(code,theme,level,pct) VALUES(?,?,?,?)",
                     (code, t["name"], t["level"], t.get("pct")))
    after = _snapshot(conn, code)
    if before != after:
        conn.execute("INSERT INTO stock_class_log(code,at,actor,before,after) VALUES(?,?,?,?,?)",
                     (code, now, actor, json.dumps(before, ensure_ascii=False) if before else None,
                      json.dumps(after, ensure_ascii=False)))
    return before != after


def _check_item(it: dict, sectors: dict, theme_names: set) -> tuple[dict | None, list]:
    errs = []
    sector, industry = str(it.get("sector") or "").strip(), str(it.get("industry") or "").strip()
    if sector not in sectors:
        errs.append(f"섹터 '{sector}' 는 사전에 없음")
    elif industry not in sectors[sector]:
        errs.append(f"세부 업종 '{industry}' 는 섹터 '{sector}' 아래에 없음")
    themes, seen = [], set()
    for t in it.get("themes") or []:
        if isinstance(t, str):
            t = {"name": t, "level": "related"}
        name = str(t.get("name") or t.get("theme") or "").strip()
        level = str(t.get("level") or "related").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        if name not in theme_names:
            errs.append(f"테마 '{name}' 는 사전에 없음 (필요하면 new_themes 로 제안)")
            continue
        if level not in LEVELS:
            errs.append(f"테마 '{name}' level 은 core|related")
            continue
        pct = t.get("pct")
        pct = int(pct) if isinstance(pct, (int, float)) and 0 < pct <= 100 else None
        themes.append({"name": name, "level": level, "pct": pct})
    if len(themes) > MAX_THEMES:
        errs.append(f"테마는 최대 {MAX_THEMES}개")
    reason = str(it.get("reason") or "").strip()
    if not reason:
        errs.append("reason(한 줄 근거) 없음")
    elif len(reason) > 120:
        errs.append(f"reason 이 너무 김 ({len(reason)}자, 최대 120)")
    if errs:
        return None, errs
    return {"sector": sector, "industry": industry, "themes": themes, "reason": reason}, []


def save_items(items: list, user: str | None, new_themes: list | None = None) -> dict:
    """AI 분류 저장 (여러 종목). 종목마다 검사해 맞는 것만 저장, 틀린 것은 errors 로 돌려줌(그 종목만 다시 보내면 됨)."""
    if not isinstance(items, list) or not items:
        raise ValueError("items 는 종목 분류 목록")
    if len(items) > LIST_MAX:
        raise ValueError(f"한 번에 최대 {LIST_MAX}종목")
    actor = f"ai:{user}" if user else "ai"
    conn = db.connect()
    try:
        sectors, theme_names = _valid(conn)
        saved, changed, skipped, errors = [], 0, [], []
        for it in items:
            if not isinstance(it, dict):
                errors.append({"stock": str(it)[:20], "errors": ["형식 오류"]})
                continue
            code = str(it.get("code") or it.get("stock") or "").strip()
            row = conn.execute("SELECT s.code, s.name, ss.summary, c.manual FROM stocks s "
                               "LEFT JOIN stock_summaries ss ON ss.code=s.code LEFT JOIN stock_class c ON c.code=s.code "
                               "WHERE s.code=?", (code,)).fetchone()
            if not row:
                errors.append({"stock": code, "errors": ["종목 코드 없음"]})
                continue
            if row["manual"]:
                skipped.append(f"{row['name']}({code}) — 사람이 고친 종목이라 건너뜀")
                continue
            ok, errs = _check_item(it, sectors, theme_names)
            if errs:
                errors.append({"stock": f"{row['name']}({code})", "errors": errs})
                continue
            if _write(conn, code, ok["sector"], ok["industry"], ok["themes"], ok["reason"],
                      src_hash(row["summary"]), actor, False):
                changed += 1
            saved.append(code)
        proposed = []
        for nt in new_themes or []:
            name = str((nt or {}).get("name") or "").strip() if isinstance(nt, dict) else str(nt).strip()
            if not name or len(name) > 30:
                continue
            why = str((nt or {}).get("why") or "")[:300] if isinstance(nt, dict) else ""
            if conn.execute("SELECT 1 FROM class_terms WHERE kind='theme' AND name=?", (name,)).fetchone():
                continue
            conn.execute("INSERT INTO class_terms(kind,name,status,sort,proposed_by,proposed_note,updated_by,updated_at) "
                         "VALUES('theme',?, 'proposed', 999, ?, ?, ?, ?)", (name, actor, why, actor, _now()))
            proposed.append(name)
        conn.commit()
        left = len(todo(conn))
    finally:
        conn.close()
    return {"saved": len(saved), "changed": changed, "skipped": skipped, "errors": errors,
            "proposed_themes": proposed, "remaining_all": left,
            "message": (f"{len(saved)}종목 저장(바뀐 것 {changed})" + (f", 오류 {len(errors)}종목 — errors 를 보고 그 종목만 고쳐 다시 저장"
                                                                if errors else "") + f". 남은 종목 {left}")}


# ==================== 화면 API ====================

def _user(request: Request) -> dict:
    from .app import _current_user
    u = _current_user(request)
    if not u:
        raise HTTPException(401, "login required")
    return u


@router.get("/api/class/terms")
def api_terms():
    conn = db.connect()
    try:
        return terms(conn, all_status=True)
    finally:
        conn.close()


@router.get("/api/class/stats")
def api_stats():
    conn = db.connect()
    try:
        total = conn.execute("SELECT COUNT(*) FROM stocks WHERE COALESCE(is_suspended,0)=0").fetchone()[0]
        done = conn.execute("SELECT COUNT(*) FROM stock_class").fetchone()[0]
        manual = conn.execute("SELECT COUNT(*) FROM stock_class WHERE manual=1").fetchone()[0]
        summ = conn.execute("SELECT COUNT(*) FROM stock_summaries WHERE summary IS NOT NULL").fetchone()[0]
        last = conn.execute("SELECT MAX(classified_at) FROM stock_class").fetchone()[0]
        by_sector = [dict(r) for r in conn.execute(
            "SELECT sector, COUNT(*) AS n FROM stock_class GROUP BY sector ORDER BY n DESC")]
        by_theme = [dict(r) for r in conn.execute(
            "SELECT theme, SUM(level='core') AS core, SUM(level='related') AS related FROM stock_class_themes "
            "GROUP BY theme ORDER BY core DESC, related DESC")]
        return {"stocks": total, "classified": done, "manual": manual, "summaries": summ, "todo": len(todo(conn)),
                "last": last, "by_sector": by_sector, "by_theme": by_theme}
    finally:
        conn.close()


@router.get("/api/stocks/{code}/class")
def api_stock_class(code: str):
    conn = db.connect()
    try:
        cur = _current(conn, code)
        if not cur:
            return {"code": code, "class": None}
        s = conn.execute("SELECT summary FROM stock_summaries WHERE code=?", (code,)).fetchone()
        h = src_hash(s["summary"]) if s else None
        cur["recheck"] = bool(cur["manual"] and h and cur["src_hash"] and h != cur["src_hash"])
        cur.pop("src_hash", None)
        return {"code": code, "class": cur}
    finally:
        conn.close()


@router.put("/api/stocks/{code}/class")
def api_stock_class_put(code: str, request: Request, body: dict = Body(...)):
    """사람이 고치기 (manual=1 → 자동 분류가 덮어쓰지 않음). body.auto=true 면 사람 고침 표시만 풀어 다음 달 자동 분류로 돌림."""
    u = _user(request)
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM stocks WHERE code=?", (code,)).fetchone():
            raise HTTPException(404, "종목 없음")
        if body.get("auto"):
            conn.execute("UPDATE stock_class SET manual=0, src_hash=NULL WHERE code=?", (code,))
            conn.commit()
            return {"saved": True, "manual": False}
        sectors, theme_names = _valid(conn)
        ok, errs = _check_item(body, sectors, theme_names)
        if errs:
            raise HTTPException(400, " · ".join(errs))
        s = conn.execute("SELECT summary FROM stock_summaries WHERE code=?", (code,)).fetchone()
        _write(conn, code, ok["sector"], ok["industry"], ok["themes"], ok["reason"],
               src_hash(s["summary"]) if s else None, u["username"], True)
        conn.commit()
        return {"saved": True, "manual": True}
    finally:
        conn.close()
