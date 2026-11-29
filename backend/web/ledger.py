"""장부 (두 사람 공용, '장부' 메뉴).

claude.ai 에서 정리한 장부 마크다운을 붙여 넣으면 질문(Q)·숫자 단위로 나눠 저장한다.
형식 (한 번에 여러 장부 가능):

    ## 장부
    - 대상: 효성중공업 (298040)
    - 종류: 종목            ← 종목 / 섹터 / 시황
    - 작성자: …
    - 정리일: 2026-11-21

    ### Q. 질문
    - 날짜: … - 구분: 신규 | 갱신: <예전 질문> - 주제: … - 중요도: … - 상태: … - 추적: …
    - 의미: … - 결론: …
    - 설명:
      - 하위 목록 (들여쓰기 유지)
    - 숫자:
      - 항목 | 값 | 기준일 | 출처 | 등급 | 검증

같은 (종류, 대상) 을 다시 붙여 넣으면 덮어쓴다. 이때 질문 문장이 같거나 '구분: 갱신: <예전 질문>'
이 예전 질문과 같으면 그 질문의 id 를 유지한다(나중에 옮기기·합치기의 기준).
"""
import json
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from .. import db

router = APIRouter()

# 장부 머리 항목 → 컬럼
_HEAD_FIELDS = {"대상": "target", "종류": "kind", "작성자": "authors", "정리일": "organized_at"}
# 질문 항목 → 컬럼 (설명·숫자는 하위 목록을 받는다)
_ITEM_FIELDS = {"날짜": "q_date", "구분": "revision", "주제": "topic", "중요도": "importance",
                "상태": "status", "추적": "track", "의미": "meaning", "결론": "conclusion",
                "설명": "detail"}
_ITEM_ORDER = ["날짜", "구분", "주제", "중요도", "상태", "추적", "의미", "결론", "설명"]
_NUM_COLS = ("label", "value", "as_of", "source", "grade", "verify")
KINDS = ("종목", "섹터", "시황")
MAX_TEXT = 2_000_000   # 붙여넣기 한 번 최대 200만 자

_RE_LEDGER = re.compile(r"^##\s*장부\s*$")
_RE_Q = re.compile(r"^###\s*Q\.\s*(.+?)\s*$")
_RE_FIELD = re.compile(r"^-\s*([^:\s][^:]{0,19}):\s?(.*)$")   # 들여쓰기 없는 '- 이름: 값'
_RE_CODE = re.compile(r"\((\d{6})\)")


# ==================== 파싱 / 내보내기 ====================

def _parse_number(line: str) -> dict | None:
    """'항목 | 값 | 기준일 | 출처 | 등급 | 검증' → dict. 값 안에 | 가 있어도 뒤 4칸 기준으로 자른다."""
    s = line.strip()
    if s.startswith("- "):
        s = s[2:]
    parts = [p.strip() for p in s.split("|")]
    if len(parts) < 2:
        return None   # '(해당 없음)' 등
    if len(parts) >= 6:
        parts = [parts[0], " | ".join(parts[1:-4])] + parts[-4:]
    parts += [""] * (6 - len(parts))
    return dict(zip(_NUM_COLS, parts))


def _finish_item(item: dict) -> dict:
    """모은 줄(lines)을 컬럼으로 정리."""
    out = {"question": item["question"], "numbers": [], "extra": {}}
    for name, lines in item["fields"]:
        if name == "숫자":
            for ln in lines[1:]:
                n = _parse_number(ln)
                if n:
                    out["numbers"].append(n)
            continue
        # 첫 줄 = 콜론 뒤 값, 나머지 = 하위 목록 (들여쓰기 2칸 걷어냄)
        sub = [ln[2:] if ln.startswith("  ") else ln for ln in lines[1:]]
        text = "\n".join([lines[0]] + sub if lines[0] else sub).strip("\n")
        col = _ITEM_FIELDS.get(name)
        if col:
            out[col] = text
        else:
            out["extra"][name] = text
    return out


def parse(text: str) -> list[dict]:
    """붙여 넣은 마크다운 → [{target, kind, authors, organized_at, raw, codes, items:[…]}]."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ledgers: list[dict] = []
    cur = None          # 현재 장부
    item = None         # 현재 질문 {question, fields:[(이름, [줄…])]}
    start = 0

    def close_item():
        nonlocal item
        if cur is not None and item is not None:
            cur["items"].append(_finish_item(item))
        item = None

    def close_ledger(end: int):
        close_item()
        if cur is not None:
            cur["raw"] = "\n".join(lines[start:end]).strip() + "\n"
            ledgers.append(cur)

    for i, ln in enumerate(lines):
        if _RE_LEDGER.match(ln.strip()):
            close_ledger(i)
            cur, start = {"items": []}, i
            continue
        if cur is None:
            continue    # 첫 '## 장부' 앞 글은 무시
        m = _RE_Q.match(ln.strip())
        if m:
            close_item()
            item = {"question": m.group(1), "fields": []}
            continue
        if not ln.strip():
            continue
        m = _RE_FIELD.match(ln)
        if m:
            name, val = m.group(1).strip(), m.group(2).strip()
            if item is None:
                col = _HEAD_FIELDS.get(name)
                if col:
                    cur[col] = val
            else:
                item["fields"].append((name, [val]))
            continue
        # 하위 목록·이어지는 줄 → 직전 항목에 붙인다
        if item is not None and item["fields"]:
            item["fields"][-1][1].append(ln.rstrip())
    close_ledger(len(lines))

    for lg in ledgers:
        lg.setdefault("target", "")
        lg.setdefault("kind", "")
        lg["codes"] = sorted(set(_RE_CODE.findall(lg["target"]))) if lg["kind"] == "종목" else []
    return ledgers


def to_markdown(ledger: dict, items: list[dict]) -> str:
    """저장된 장부 → 붙여 넣은 것과 같은 형식의 마크다운 (복사해서 claude.ai 에 넣는 용도)."""
    out = ["## 장부"]
    for name, col in _HEAD_FIELDS.items():
        out.append(f"- {name}: {ledger.get(col) or ''}".rstrip())
    for it in items:
        out += ["", f"### Q. {it['question']}"]
        extra = json.loads(it["extra"]) if isinstance(it.get("extra"), str) else (it.get("extra") or {})
        for name in _ITEM_ORDER:
            val = it.get(_ITEM_FIELDS[name])
            if val is None:
                continue
            first, *rest = val.split("\n")
            if name == "설명" and first.startswith("- "):   # 첫 줄부터 하위 목록인 경우
                first, rest = "", val.split("\n")
            out.append(f"- {name}: {first}".rstrip())
            out += [f"  {ln}" for ln in rest]
        for name, val in extra.items():
            first, *rest = (val or "").split("\n")
            out.append(f"- {name}: {first}".rstrip())
            out += [f"  {ln}" for ln in rest]
        nums = it.get("numbers") or []
        out.append("- 숫자:")
        if nums:
            out += ["  - " + " | ".join(n.get(c) or "" for c in _NUM_COLS) for n in nums]
        else:
            out.append("  - (해당 없음)")
    return "\n".join(out) + "\n"


# ==================== 저장 ====================

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _old_question(revision: str | None) -> str | None:
    """'갱신: 예전 질문' → '예전 질문'."""
    if revision and revision.startswith("갱신:"):
        return revision[3:].strip() or None
    return None


def _save_items(conn, ledger_id: int, items: list[dict]) -> None:
    """질문 목록을 통째로 바꾼다. 같은 질문(또는 갱신 전 질문)은 id 를 유지."""
    old = {r["question"]: r["id"] for r in conn.execute(
        "SELECT id, question FROM ledger_items WHERE ledger_id=?", (ledger_id,))}
    keep: set[int] = set()
    cols = ["q_date", "revision", "topic", "importance", "status", "track",
            "meaning", "conclusion", "detail"]
    for sort, it in enumerate(items, 1):
        vals = [it.get(c) for c in cols]
        extra = json.dumps(it.get("extra") or {}, ensure_ascii=False)
        iid = old.get(it["question"]) or old.get(_old_question(it.get("revision")) or "")
        if iid and iid not in keep:
            conn.execute(f"UPDATE ledger_items SET sort=?, question=?, {', '.join(c + '=?' for c in cols)}, "
                         "extra=? WHERE id=?", [sort, it["question"], *vals, extra, iid])
            conn.execute("DELETE FROM ledger_numbers WHERE item_id=?", (iid,))
        else:
            iid = conn.execute(
                f"INSERT INTO ledger_items(ledger_id, sort, question, {', '.join(cols)}, extra) "
                f"VALUES(?,?,?,{','.join('?' * len(cols))},?)",
                [ledger_id, sort, it["question"], *vals, extra]).lastrowid
        keep.add(iid)
        conn.executemany(
            "INSERT INTO ledger_numbers(item_id, sort, label, value, as_of, source, grade, verify) "
            "VALUES(?,?,?,?,?,?,?,?)",
            [(iid, n_sort, *[n.get(c) for c in _NUM_COLS]) for n_sort, n in enumerate(it["numbers"], 1)])
    for iid in set(old.values()) - keep:
        conn.execute("DELETE FROM ledger_numbers WHERE item_id=?", (iid,))
        conn.execute("DELETE FROM ledger_items WHERE id=?", (iid,))


def _user(request: Request) -> str | None:
    from .app import _current_user   # 순환 import 회피 (app 이 이 모듈을 include)
    return (_current_user(request) or {}).get("username")


def _check(lg: dict) -> str | None:
    if not lg.get("target"):
        return "'- 대상:' 이 없습니다"
    if lg.get("kind") not in KINDS:
        return f"'- 종류:' 는 {'/'.join(KINDS)} 중 하나여야 합니다 (현재: {lg.get('kind') or '없음'})"
    if not lg["items"]:
        return "질문(### Q.)이 하나도 없습니다"
    return None


# ==================== API ====================

@router.post("/api/ledgers/import")
def import_ledgers(request: Request, text: str = Body(...), dry_run: bool = Body(True)):
    """붙여넣기. dry_run=True 면 저장하지 않고 미리보기(장부별 질문·숫자 수, 새로/덮어쓰기)만."""
    if len(text) > MAX_TEXT:
        raise HTTPException(400, "너무 깁니다 (200만 자 이하)")
    parsed = parse(text)
    if not parsed:
        raise HTTPException(400, "'## 장부' 로 시작하는 부분을 찾지 못했습니다")
    conn = db.connect()
    try:
        preview = []
        for lg in parsed:
            row = conn.execute("SELECT id FROM ledgers WHERE kind=? AND target=?",
                               (lg.get("kind"), lg.get("target"))).fetchone()
            preview.append({
                "target": lg.get("target"), "kind": lg.get("kind"), "codes": lg["codes"],
                "items": len(lg["items"]), "numbers": sum(len(i["numbers"]) for i in lg["items"]),
                "tracked": sum(1 for i in lg["items"] if (i.get("track") or "").startswith("★")),
                "exists": bool(row), "error": _check(lg)})
        if dry_run or any(p["error"] for p in preview):
            return {"saved": False, "ledgers": preview}

        user, now, ids = _user(request), _now(), []
        for lg in parsed:
            row = conn.execute("SELECT id, raw, updated_by, updated_at FROM ledgers "
                               "WHERE kind=? AND target=?", (lg["kind"], lg["target"])).fetchone()
            if row:
                lid = row["id"]
                if row["raw"] != lg["raw"]:
                    conn.execute("INSERT INTO ledger_versions(ledger_id, raw, saved_by, saved_at) "
                                 "VALUES(?,?,?,?)", (lid, row["raw"], row["updated_by"], row["updated_at"]))
                conn.execute("UPDATE ledgers SET authors=?, organized_at=?, raw=?, updated_by=?, "
                             "updated_at=? WHERE id=?",
                             (lg.get("authors"), lg.get("organized_at"), lg["raw"], user, now, lid))
            else:
                lid = conn.execute(
                    "INSERT INTO ledgers(kind, target, authors, organized_at, raw, updated_by, updated_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (lg["kind"], lg["target"], lg.get("authors"), lg.get("organized_at"),
                     lg["raw"], user, now)).lastrowid
            _save_items(conn, lid, lg["items"])
            for code in lg["codes"]:
                conn.execute("INSERT OR IGNORE INTO ledger_stocks(ledger_id, code) VALUES(?,?)", (lid, code))
            ids.append(lid)
        conn.commit()
    finally:
        conn.close()
    return {"saved": True, "ids": ids, "ledgers": preview}


@router.get("/api/ledgers")
def list_ledgers():
    conn = db.connect(readonly=True)
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT l.id, l.kind, l.target, l.authors, l.organized_at, l.updated_by, l.updated_at, "
            "(SELECT COUNT(*) FROM ledger_items i WHERE i.ledger_id=l.id) AS items, "
            "(SELECT COUNT(*) FROM ledger_items i WHERE i.ledger_id=l.id AND i.track LIKE '★%') AS tracked "
            "FROM ledgers l ORDER BY l.kind, l.target")]
        for r in rows:
            r["codes"] = [c[0] for c in conn.execute(
                "SELECT code FROM ledger_stocks WHERE ledger_id=? ORDER BY code", (r["id"],))]
        return rows
    finally:
        conn.close()


def _items(conn, ledger_id: int) -> list[dict]:
    items = [dict(r) for r in conn.execute(
        "SELECT * FROM ledger_items WHERE ledger_id=? ORDER BY sort", (ledger_id,))]
    for it in items:
        it["extra"] = json.loads(it["extra"] or "{}")
        it["numbers"] = [dict(n) for n in conn.execute(
            "SELECT label, value, as_of, source, grade, verify FROM ledger_numbers "
            "WHERE item_id=? ORDER BY sort", (it["id"],))]
    return items


@router.get("/api/ledgers/tracking")
def tracking():
    """추적(★) 질문 모아 보기 — 전체 장부."""
    conn = db.connect(readonly=True)
    try:
        return [dict(r) for r in conn.execute(
            "SELECT i.id, i.ledger_id, l.kind, l.target, i.question, i.track, i.status, "
            "i.importance, i.topic, i.q_date FROM ledger_items i JOIN ledgers l ON l.id=i.ledger_id "
            "WHERE i.track LIKE '★%' "
            "ORDER BY CASE i.importance WHEN '핵심' THEN 0 ELSE 1 END, l.kind, l.target, i.sort")]
    finally:
        conn.close()


@router.get("/api/ledgers/{lid}")
def get_ledger(lid: int):
    conn = db.connect(readonly=True)
    try:
        lg = conn.execute("SELECT id, kind, target, authors, organized_at, updated_by, updated_at "
                          "FROM ledgers WHERE id=?", (lid,)).fetchone()
        if not lg:
            raise HTTPException(404, "장부 없음")
        stocks = [dict(r) for r in conn.execute(
            "SELECT ls.code, s.name FROM ledger_stocks ls LEFT JOIN stocks s ON s.code=ls.code "
            "WHERE ls.ledger_id=? ORDER BY s.name", (lid,))]
        versions = conn.execute("SELECT COUNT(*) FROM ledger_versions WHERE ledger_id=?",
                                (lid,)).fetchone()[0]
        return {**dict(lg), "stocks": stocks, "versions": versions, "items": _items(conn, lid)}
    finally:
        conn.close()


@router.get("/api/ledgers/{lid}/markdown")
def ledger_markdown(lid: int):
    """저장된 내용으로 만든 마크다운 (복사해서 합치기·갱신 프롬프트에 넣는 용도)."""
    conn = db.connect(readonly=True)
    try:
        lg = conn.execute("SELECT * FROM ledgers WHERE id=?", (lid,)).fetchone()
        if not lg:
            raise HTTPException(404, "장부 없음")
        return {"text": to_markdown(dict(lg), _items(conn, lid))}
    finally:
        conn.close()


@router.delete("/api/ledgers/{lid}")
def delete_ledger(lid: int):
    conn = db.connect()
    try:
        ids = [r[0] for r in conn.execute("SELECT id FROM ledger_items WHERE ledger_id=?", (lid,))]
        conn.executemany("DELETE FROM ledger_numbers WHERE item_id=?", [(i,) for i in ids])
        for t in ("ledger_items", "ledger_stocks", "ledger_versions"):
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


@router.get("/api/stocks/{code}/ledgers")
def stock_ledgers(code: str):
    """이 종목이 연결된 장부 (종목상세 '관련 장부' 패널용)."""
    conn = db.connect(readonly=True)
    try:
        return [dict(r) for r in conn.execute(
            "SELECT l.id, l.kind, l.target, l.organized_at, "
            "(SELECT COUNT(*) FROM ledger_items i WHERE i.ledger_id=l.id) AS items "
            "FROM ledger_stocks ls JOIN ledgers l ON l.id=ls.ledger_id WHERE ls.code=? "
            "ORDER BY CASE l.kind WHEN '종목' THEN 0 WHEN '섹터' THEN 1 ELSE 2 END, l.target", (code,))]
    finally:
        conn.close()
