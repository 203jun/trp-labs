"""장부 (두 사람 공용, '장부' 메뉴) — 장부 생성(스터디)으로만 만든다 (2026-12-09 정리).

장부 = 종목 하나에 하나. claude.ai 스터디에서 "장부 마감" → "저장"(MCP save_ledger, study.py)이
마크다운 전체(raw)를 통째로 바꾸고, 이전 본문은 ledger_versions 에 판으로 남는다.
여기는 읽기·삭제·연결 종목, 그리고 장부에 붙는 HTML 자료·카드(붙여넣기 저장)만 맡는다.
(예전 붙여넣기 형식 2 — 질문 카드·합치기 — 는 삭제. db._ledger_study_only)
"""
import json
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import HTMLResponse

from .. import db

router = APIRouter()

_RE_ISSUE = re.compile(r"^#{2,3}\s*이슈\s*\d*", re.M)   # 이슈 머리 (study.py 와 같음)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _user(request: Request) -> str | None:
    from .app import _current_user   # 순환 import 회피 (app 이 이 모듈을 include)
    return (_current_user(request) or {}).get("username")


# ==================== API ====================

@router.get("/api/ledgers")
def list_ledgers():
    conn = db.connect(readonly=True)
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, kind, target, organized_at, updated_by, updated_at, raw FROM ledgers ORDER BY target")]
        for r in rows:
            r["items"] = len(_RE_ISSUE.findall(r.pop("raw") or ""))   # 이슈 수
            r["codes"] = [c[0] for c in conn.execute(
                "SELECT code FROM ledger_stocks WHERE ledger_id=? ORDER BY code", (r["id"],))]
            r["has_card"] = bool(conn.execute(
                "SELECT 1 FROM ledger_cards WHERE ledger_id=? LIMIT 1", (r["id"],)).fetchone())
        return rows
    finally:
        conn.close()


@router.get("/api/ledgers/{lid}")
def get_ledger(lid: int, v: int | None = None):
    """장부 (최신, 또는 ?v=이전 판 id 의 본문). versions = 이전 판 목록(최신 제외)."""
    conn = db.connect(readonly=True)
    try:
        lg = conn.execute("SELECT id, kind, target, organized_at, updated_by, updated_at, raw "
                          "FROM ledgers WHERE id=?", (lid,)).fetchone()
        if not lg:
            raise HTTPException(404, "장부 없음")
        out = dict(lg)
        if v:
            old = conn.execute("SELECT raw, saved_by, saved_at FROM ledger_versions WHERE ledger_id=? AND id=?",
                               (lid, v)).fetchone()
            if not old:
                raise HTTPException(404, "그 판이 없습니다")
            out.update(raw=old["raw"], viewing=v, viewing_by=old["saved_by"], viewing_at=old["saved_at"])
        out["stocks"] = [dict(r) for r in conn.execute(
            "SELECT ls.code, s.name FROM ledger_stocks ls LEFT JOIN stocks s ON s.code=ls.code "
            "WHERE ls.ledger_id=? ORDER BY s.name", (lid,))]
        out["versions"] = [dict(r) for r in conn.execute(
            "SELECT id, saved_by, saved_at FROM ledger_versions WHERE ledger_id=? ORDER BY id DESC", (lid,))]
        out["html"] = _html_info(conn, lid)
        out["card"] = _card_info(conn, lid)
        return out
    finally:
        conn.close()


@router.get("/api/ledgers/{lid}/markdown")
def ledger_markdown(lid: int):
    """장부 본문 마크다운 (HTML 자료·카드 프롬프트의 {장부})."""
    conn = db.connect(readonly=True)
    try:
        lg = conn.execute("SELECT raw FROM ledgers WHERE id=?", (lid,)).fetchone()
        if not lg:
            raise HTTPException(404, "장부 없음")
        return {"text": lg["raw"]}
    finally:
        conn.close()


def _d(s: str) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 else (s or "")


@router.get("/api/ledgers/{lid}/briefs")
def ledger_briefs(lid: int, days: int = 30):
    """{리포트공시목록}: 이 장부에 연결된 종목들의 최근 리포트·공시 (DB에 있는 것만, 카드 프롬프트용)."""
    from datetime import timedelta
    days = max(1, min(days, 365))
    since = (datetime.now(timezone.utc) + timedelta(hours=9) - timedelta(days=days)).strftime("%Y%m%d")
    conn = db.connect(readonly=True)
    try:
        if not conn.execute("SELECT 1 FROM ledgers WHERE id=?", (lid,)).fetchone():
            raise HTTPException(404, "장부 없음")
        stocks = conn.execute(
            "SELECT ls.code, COALESCE(s.name, ls.code) AS name, "
            "EXISTS(SELECT 1 FROM report_watch w WHERE w.code=ls.code) AS watch "
            "FROM ledger_stocks ls LEFT JOIN stocks s ON s.code=ls.code "
            "WHERE ls.ledger_id=? ORDER BY s.name", (lid,)).fetchall()
        if not stocks:
            return {"text": "연결된 종목이 없어 목록 없음. 직접 검색할 것.", "stocks": 0}
        out = [f"기간: 최근 {days}일, {_d(since)}부터. 이 시스템 DB에 저장된 것만"]
        first = conn.execute("SELECT MIN(rcept_dt) FROM disclosures").fetchone()[0]
        if first and first > since:
            out.append(f"공시는 {_d(first)}부터 수집되어 그 전 것은 없음")
        for s in stocks:
            reps = conn.execute(
                "SELECT date, broker, title, opinion, target_price, summary FROM reports "
                "WHERE code=? AND date>=? ORDER BY date DESC, id DESC", (s["code"], since)).fetchall()
            out.append(f"\n[리포트] {s['name']} {s['code']}")
            if not reps:
                out.append("- 수집 안 함. 직접 검색할 것" if not s["watch"] else "- 기간 내 없음")
            for r in reps:
                head = " | ".join(x for x in (
                    _d(r["date"]), r["broker"], r["title"], r["opinion"] or "",
                    f"목표가 {r['target_price']:,}원" if r["target_price"] else "") if x)
                out.append(f"- {head}")
                for line in (r["summary"] or "").splitlines():
                    line = line.strip().lstrip("▶").strip()
                    if line:
                        out.append(f"  - {line}")
            dis = conn.execute(
                "SELECT rcept_no, rcept_dt, title, submitter FROM disclosures "
                "WHERE code=? AND rcept_dt>=? ORDER BY rcept_dt DESC, rcept_no DESC", (s["code"], since)).fetchall()
            out.append(f"\n[공시] {s['name']} {s['code']}")
            mapped = conn.execute("SELECT 1 FROM dart_corp WHERE code=? AND corp_code IS NOT NULL",
                                  (s["code"],)).fetchone()
            if not dis:
                out.append("- 기간 내 없음" if mapped else "- 수집 안 됨. 직접 검색할 것")
            # 같은 제목이 3건 이상(임원 지분 보고 등 반복 공시)이면 한 줄로 묶는다
            cnt = {}
            for r in dis:
                cnt[r["title"].strip()] = cnt.get(r["title"].strip(), 0) + 1
            shown = set()
            for r in dis:
                t = r["title"].strip()
                if cnt[t] >= 3:
                    if t not in shown:
                        shown.add(t)
                        out.append(f"- {_d(r['rcept_dt'])} 최근 | {t} | {cnt[t]}건 반복 공시")
                    continue
                out.append(f"- {_d(r['rcept_dt'])} | {t} | {r['submitter'] or ''} | "
                           f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r['rcept_no']}")
        return {"text": "\n".join(out), "stocks": len(stocks)}
    finally:
        conn.close()


@router.delete("/api/ledgers/{lid}")
def delete_ledger(lid: int):
    conn = db.connect()
    try:
        for t in ("ledger_stocks", "ledger_versions", "ledger_html", "ledger_cards"):
            conn.execute(f"DELETE FROM {t} WHERE ledger_id=?", (lid,))
        conn.execute("DELETE FROM ledgers WHERE id=?", (lid,))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


@router.put("/api/ledgers/{lid}/stocks/{code}")
def link_stock(lid: int, code: str):
    if not re.fullmatch(r"\d{6}", code):
        raise HTTPException(400, "종목코드는 6자리")
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM ledgers WHERE id=?", (lid,)).fetchone():
            raise HTTPException(404, "장부 없음")
        conn.execute("INSERT OR IGNORE INTO ledger_stocks(ledger_id, code) VALUES(?,?)", (lid, code))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


@router.delete("/api/ledgers/{lid}/stocks/{code}")
def unlink_stock(lid: int, code: str):
    conn = db.connect()
    try:
        conn.execute("DELETE FROM ledger_stocks WHERE ledger_id=? AND code=?", (lid, code))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


@router.get("/api/stocks/{code}/cards")
def stock_cards(code: str):
    """이 종목에 연결된 장부들의 최신 카드 (종목상세 '카드' 패널용, 종목 → 섹터 → 시황 순). 이전 판은 주지 않는다."""
    conn = db.connect(readonly=True)
    try:
        rows = conn.execute(
            "SELECT l.id AS ledger_id, l.kind, l.target, c.raw, c.saved_at "
            "FROM ledger_stocks ls JOIN ledgers l ON l.id=ls.ledger_id "
            "JOIN ledger_cards c ON c.id=(SELECT MAX(id) FROM ledger_cards WHERE ledger_id=l.id) "
            "WHERE ls.code=? "
            "ORDER BY CASE l.kind WHEN '종목' THEN 0 WHEN '섹터' THEN 1 ELSE 2 END, l.target", (code,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            out.append({**{k: d[k] for k in ("ledger_id", "kind", "target", "saved_at")}, **parse_card(d["raw"])})
        return out
    finally:
        conn.close()


# ==================== HTML 자료 (프롬프트 'HTML 자료' 결과) ====================
# claude.ai 가 만든 HTML 을 장부마다 저장(새로 저장할 때마다 한 줄 추가 = 이전 판 보관)하고 화면에서 본다.
# 보여 줄 때는 CSP sandbox 로 '다른 출처' 처럼 격리한다 — 붙여 넣은 HTML 의 스크립트가 로그인 세션·API 에
# 손대지 못하게(새 창으로 직접 열어도 같은 헤더라 안전).
MAX_HTML = 5_000_000
_RE_FENCE = re.compile(r"```(?:html)?\s*\n(.*?)```", re.S | re.I)
_RE_DOC = re.compile(r"(<!doctype html.*?</html>|<html.*?</html>)", re.S | re.I)
_SANDBOX_HEADERS = {
    # frame-ancestors / X-Frame-Options: 우리 사이트 화면 안에서만 iframe 으로 띄울 수 있게
    # (서버 Caddy 의 기본값 DENY 대신 — deploy/caddy/Caddyfile 의 ?X-Frame-Options)
    "Content-Security-Policy": "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox; "
                               "frame-ancestors 'self'",
    "X-Frame-Options": "SAMEORIGIN",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}


def extract_html(text: str) -> str:
    """붙여 넣은 글에서 HTML 만 꺼낸다: ```html 코드 블록 → <!doctype … </html> → 그대로."""
    t = (text or "").strip()
    m = _RE_FENCE.search(t)
    if m and "<" in m.group(1):
        t = m.group(1).strip()
    m = _RE_DOC.search(t)
    if m:
        t = m.group(1).strip()
    return t


def _html_info(conn, lid: int) -> dict | None:
    r = conn.execute("SELECT id, saved_by, saved_at, LENGTH(html) AS size FROM ledger_html "
                     "WHERE ledger_id=? ORDER BY id DESC LIMIT 1", (lid,)).fetchone()
    if not r:
        return None
    n = conn.execute("SELECT COUNT(*) FROM ledger_html WHERE ledger_id=?", (lid,)).fetchone()[0]
    return {**dict(r), "versions": n}


@router.put("/api/ledgers/{lid}/html")
def save_ledger_html(lid: int, request: Request, html: str = Body(..., embed=True)):
    """HTML 자료 저장 (코드 블록째 붙여 넣어도 됨). 기존 것은 이전 판으로 남는다."""
    if len(html) > MAX_HTML:
        raise HTTPException(400, "HTML 이 너무 큽니다 (500만 자 이하)")
    body = extract_html(html)
    if not re.search(r"<(html|body|div|section|main|h1|h2|p)\b", body, re.I):
        raise HTTPException(400, "HTML 을 찾지 못했습니다 — claude.ai 결과의 HTML 코드를 붙여 넣으세요")
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM ledgers WHERE id=?", (lid,)).fetchone():
            raise HTTPException(404, "장부 없음")
        last = conn.execute("SELECT html FROM ledger_html WHERE ledger_id=? ORDER BY id DESC LIMIT 1",
                            (lid,)).fetchone()
        if not (last and last["html"] == body):
            conn.execute("INSERT INTO ledger_html(ledger_id, html, saved_by, saved_at) VALUES(?,?,?,?)",
                         (lid, body, _user(request), _now()))
            conn.commit()
        return {"ok": True, "html": _html_info(conn, lid)}
    finally:
        conn.close()


@router.get("/api/ledgers/{lid}/html/versions")
def ledger_html_versions(lid: int):
    conn = db.connect(readonly=True)
    try:
        return [dict(r) for r in conn.execute(
            "SELECT id, saved_by, saved_at, LENGTH(html) AS size FROM ledger_html "
            "WHERE ledger_id=? ORDER BY id DESC", (lid,))]
    finally:
        conn.close()


@router.get("/api/ledgers/{lid}/html")
def ledger_html(lid: int, v: int | None = None):
    """저장된 HTML (최신, 또는 ?v=판 id). 격리(sandbox)해서 보여 준다."""
    conn = db.connect(readonly=True)
    try:
        if v:
            r = conn.execute("SELECT html FROM ledger_html WHERE ledger_id=? AND id=?", (lid, v)).fetchone()
        else:
            r = conn.execute("SELECT html FROM ledger_html WHERE ledger_id=? ORDER BY id DESC LIMIT 1",
                             (lid,)).fetchone()
    finally:
        conn.close()
    if not r:
        raise HTTPException(404, "저장된 HTML 이 없습니다")
    return HTMLResponse(r["html"], headers=_SANDBOX_HEADERS)


# ==================== 카드 (프롬프트 '카드' 결과) ====================
# '## 카드' 마크다운을 장부마다 저장(저장마다 한 줄 = 이전 판 보관). 원문(raw)을 그대로 두고 화면에 줄 때 읽는다 —
# 틀이 조금 달라져도 깨지지 않게: '### 보는 이유 …' 는 '- 이름: 값' 칸, 나머지 절은 '- a | b | c' 줄 목록.
# '다음 확인' 날짜는 저장할 때 checks 로 뽑아 둔다(종목상세 '관련 장부'에 가장 가까운 확인 표시).
_RE_CARD = re.compile(r"^##\s*카드\s*$", re.M)
_RE_FIELD = re.compile(r"^-\s*([^:|\n]{1,12}):\s*(.*)$")
_RE_YMD = re.compile(r"(\d{4})-(\d{2})(?:-(\d{2}))?\s*(초|중순|중|말)?")
_CARD_HEAD = {"형식": "format", "대상": "target", "종목코드": "code", "기준일": "as_of", "한 줄": "oneline"}


def extract_card(text: str) -> str:
    """붙여 넣은 글에서 '## 카드' 부터 끝까지 (코드 블록 울타리 ``` 는 뗀다)."""
    t = (text or "").replace("\r\n", "\n")
    m = _RE_CARD.search(t)
    if not m:
        return ""
    t = t[m.start():]
    t = re.split(r"^```\s*$", t, maxsplit=1, flags=re.M)[0]
    return t.strip()


def _date_key(s: str) -> str:
    """'2026-11-30' → 그대로, '2027-01 말' → '2027-01-28' (정렬용). 수시·분기 실적 → ''."""
    m = _RE_YMD.search(s or "")
    if not m:
        return ""
    y, mo, d, part = m.groups()
    if not d:
        d = {"초": "05", "중": "15", "중순": "15"}.get(part, "28")
    return f"{y}-{mo}-{d}"


def parse_card(raw: str) -> dict:
    head, sections, cur, last = {}, [], None, None
    for line in raw.split("\n"):
        s = line.rstrip()
        if not s.strip() or _RE_CARD.match(s):
            continue
        if s.startswith("###"):
            title = s.lstrip("#").strip()
            cur = {"title": title, "reason": title.startswith("보는 이유"), "rows": []}
            sections.append(cur)
            last = None
            continue
        if s.startswith("- ") or s.startswith("* "):
            body = s[2:].strip()
            m = _RE_FIELD.match("- " + body)
            if cur is None:
                if m:
                    head[_CARD_HEAD.get(m.group(1).strip(), m.group(1).strip())] = m.group(2).strip()
                continue
            if cur["reason"] and m:
                last = {"key": m.group(1).strip(), "val": m.group(2).strip()}
            else:
                last = {"key": "", "val": body}
            cur["rows"].append(last)
        elif last is not None:            # 이어지는 줄은 앞 칸에 붙인다
            last["val"] += " " + s.strip()
        elif cur is None and "oneline" in head:
            head["oneline"] += " " + s.strip()
    for sec in sections:
        for r in sec["rows"]:
            r["cells"] = [c.strip() for c in r["val"].split(" | ")]
    return {"head": head, "sections": sections}


def card_checks(card: dict) -> list[dict]:
    """'다음 확인' 모음: 보는 이유의 '다음 확인: 날짜 | 무엇' + 리스크 줄의 마지막 칸(날짜)."""
    out = []
    for sec in card["sections"]:
        if sec["reason"]:
            for r in sec["rows"]:
                if r["key"] == "다음 확인":
                    date = r["cells"][0]
                    what = " | ".join(r["cells"][1:])
                    out.append({"date": date, "key": _date_key(date), "what": what, "from": sec["title"]})
        elif sec["title"] in ("리스크", "따로 조심할 것"):
            for r in sec["rows"]:
                if len(r["cells"]) >= 2:
                    date = r["cells"][-1]
                    out.append({"date": date, "key": _date_key(date), "what": r["cells"][0],
                                "from": sec["title"]})
    return out


def _card_info(conn, lid: int) -> dict | None:
    r = conn.execute("SELECT id, as_of, oneline, raw, checks, saved_by, saved_at FROM ledger_cards "
                     "WHERE ledger_id=? ORDER BY id DESC LIMIT 1", (lid,)).fetchone()
    if not r:
        return None
    n = conn.execute("SELECT COUNT(*) FROM ledger_cards WHERE ledger_id=?", (lid,)).fetchone()[0]
    card = parse_card(r["raw"])
    changes = next((s for s in card["sections"] if s["title"] == "장부와 달라진 것"), None)
    return {"id": r["id"], "as_of": r["as_of"], "oneline": r["oneline"], "saved_by": r["saved_by"],
            "saved_at": r["saved_at"], "versions": n,
            "changes": [x["val"] for x in changes["rows"]] if changes else []}


@router.put("/api/ledgers/{lid}/card")
def save_ledger_card(lid: int, request: Request, text: str = Body(..., embed=True)):
    """카드 저장 (claude.ai 결과 통째로 붙여 넣어도 됨). 기존 것은 이전 판으로 남는다."""
    raw = extract_card(text)
    if not raw:
        raise HTTPException(400, "'## 카드' 를 찾지 못했습니다 — claude.ai 결과의 카드 부분을 붙여 넣으세요")
    if len(raw) > 200_000:
        raise HTTPException(400, "카드가 너무 깁니다")
    card = parse_card(raw)
    if not any(s["reason"] for s in card["sections"]) and not card["head"].get("oneline"):
        raise HTTPException(400, "카드에 '한 줄'이나 '### 보는 이유'가 없습니다")
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM ledgers WHERE id=?", (lid,)).fetchone():
            raise HTTPException(404, "장부 없음")
        last = conn.execute("SELECT raw FROM ledger_cards WHERE ledger_id=? ORDER BY id DESC LIMIT 1",
                            (lid,)).fetchone()
        if not (last and last["raw"] == raw):
            conn.execute(
                "INSERT INTO ledger_cards(ledger_id, raw, as_of, oneline, checks, saved_by, saved_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (lid, raw, card["head"].get("as_of"), card["head"].get("oneline"),
                 json.dumps(card_checks(card), ensure_ascii=False), _user(request), _now()))
            conn.commit()
        return {"ok": True, "card": _card_info(conn, lid)}
    finally:
        conn.close()


@router.get("/api/ledgers/{lid}/card")
def ledger_card(lid: int, v: int | None = None):
    """카드 (최신, 또는 ?v=판 id) — 원문 + 읽은 결과 + 판 목록."""
    conn = db.connect(readonly=True)
    try:
        q = "SELECT id, raw, saved_by, saved_at FROM ledger_cards WHERE ledger_id=?"
        r = (conn.execute(q + " AND id=?", (lid, v)) if v else
             conn.execute(q + " ORDER BY id DESC LIMIT 1", (lid,))).fetchone()
        if not r:
            raise HTTPException(404, "저장된 카드가 없습니다")
        versions = [dict(x) for x in conn.execute(
            "SELECT id, as_of, saved_by, saved_at FROM ledger_cards WHERE ledger_id=? ORDER BY id DESC", (lid,))]
        return {**dict(r), **parse_card(r["raw"]), "versions": versions}
    finally:
        conn.close()
