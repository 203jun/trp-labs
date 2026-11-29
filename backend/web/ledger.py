"""장부 (두 사람 공용, '장부' 메뉴).

claude.ai 에서 정리한 장부 마크다운을 붙여 넣으면 질문(Q)·숫자 단위로 나눠 저장한다.
형식 2 (2026-11-29~, 프롬프트 '끝'이 내는 형식. 한 번에 여러 장부 가능):

    ## 장부
    - 형식: 2
    - 대상: 효성중공업      ← 종목은 정식 종목명, 섹터는 일반적인 섹터 이름만 (장부를 찾는 열쇠)
    - 종류: 종목            ← 종목 / 섹터 / 시황
    - 작성자: …
    - 정리일: 2026-11-21

    ### Q. 질문
    - 날짜: … - 구분: 신규 | 갱신: <예전 질문> - 주제: … - 중요도: … - 상태: … - 추적: …
    - 결론: … - 의미: …
    - 설명: 첫 문단
      다음 문단 (두 칸 들여쓰기 — 들여쓴 줄은 그대로 설명에 붙는다)
    - 확인 안 됨: …
    - 숫자:
      - 항목 | 값 | 기준일 | 출처 | 등급 | 검증

들여쓰지 않은 '- 이름: 값' 줄은 정해진 항목 이름(날짜·구분·…·확인 안 됨·숫자)일 때만 새 항목으로 읽는다.
그 밖의 이름이면 직전 항목에 이어 붙인다(설명 안의 '가격: …' 같은 줄이 항목을 쪼개지 않게).
종목 장부는 종목 마스터에서 정식 종목명이 같은 종목에 자동 연결된다(예전 형식의 '(6자리)' 도 읽음).

[+ 새 장부 추가] 는 처음 만드는 장부만, [갱신본 붙여넣기] 는 그 장부 하나에만 합친다(합치기):
질문 문장이 같거나 '구분: 갱신: <예전 질문>' 이 기존 질문과 같으면 그 질문을 갱신(id 유지),
없으면 새 질문으로 추가, 붙여 넣지 않은 기존 질문은 그대로 둔다.
"""
import json
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import HTMLResponse

from .. import db

router = APIRouter()

# 장부 머리 항목 → 컬럼
_HEAD_FIELDS = {"대상": "target", "종류": "kind", "작성자": "authors", "정리일": "organized_at"}
FORMAT = "2"   # 내보낼 때 쓰는 형식 번호 ('- 형식:' 줄. 읽을 때는 1·2 모두 받는다)
# 질문 항목 → 컬럼 (설명·숫자는 하위 목록을 받는다)
_ITEM_FIELDS = {"날짜": "q_date", "구분": "revision", "주제": "topic", "중요도": "importance",
                "상태": "status", "추적": "track", "의미": "meaning", "결론": "conclusion",
                "설명": "detail", "확인 안 됨": "unverified"}
_ITEM_ORDER = ["날짜", "구분", "주제", "중요도", "상태", "추적", "결론", "의미", "설명", "확인 안 됨"]
_ITEM_NAMES = set(_ITEM_FIELDS) | {"숫자"}   # 새 항목을 여는 이름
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
                continue
            if name in _ITEM_NAMES or not item["fields"]:
                item["fields"].append((name, [val]))
                continue
            # 모르는 이름 → 아래로 내려가 직전 항목에 이어 붙인다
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
    out = ["## 장부", f"- 형식: {FORMAT}"]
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


_ITEM_COLS = ["q_date", "revision", "topic", "importance", "status", "track",
              "meaning", "conclusion", "detail", "unverified"]


def _link_codes(conn, lg: dict) -> list[str]:
    """종목 장부의 연결 종목코드: 예전 형식 '(6자리)' + 대상 이름이 정식 종목명과 같은 종목."""
    if lg.get("kind") != "종목":
        return []
    codes = set(lg["codes"])
    name = _RE_CODE.sub("", lg.get("target") or "").strip()
    if name:
        codes |= {r[0] for r in conn.execute("SELECT code FROM stocks WHERE name=?", (name,))}
    return sorted(codes)


_RE_NOISE = re.compile(r"[^0-9A-Za-z가-힣]+")


def _norm(q: str | None) -> str:
    """질문 비교용: 띄어쓰기·문장부호·대소문자 무시 ('…은?' 과 '… 은' 을 같은 질문으로)."""
    return _RE_NOISE.sub("", q or "").lower()


def _plan(conn, ledger_id: int | None, items: list[dict]) -> tuple[list, set, list]:
    """붙여 넣은 질문마다 기존 질문 id(없으면 None) 짝짓기. 질문 문장이 같거나
    '구분: 갱신: <예전 질문>' 이 기존 질문과 같으면 같은 질문(띄어쓰기·문장부호 무시).
    → ([(id|None, item)], 손대지 않는 기존 id, 미리보기용 [{q, act, to, warn}])"""
    rows = [] if ledger_id is None else conn.execute(
        "SELECT id, question FROM ledger_items WHERE ledger_id=? ORDER BY sort", (ledger_id,)).fetchall()
    old = {}
    for r in rows:
        old.setdefault(_norm(r["question"]), (r["id"], r["question"]))
    used: set[int] = set()
    plan, detail = [], []
    for it in items:
        oldq = _old_question(it.get("revision"))
        hit = old.get(_norm(it["question"])) or (old.get(_norm(oldq)) if oldq else None)
        warn = None
        if hit and hit[0] in used:
            warn = "같은 기존 질문에 두 번 합쳐져서 이것은 새 질문으로 추가됩니다"
            hit = None
        elif not hit and oldq and ledger_id is not None:
            warn = "'갱신'인데 기존 질문을 찾지 못해 새 질문으로 추가됩니다"
        if hit:
            used.add(hit[0])
        plan.append((hit[0] if hit else None, it))
        detail.append({"q": it["question"], "act": "갱신" if hit else "새 질문",
                       "to": hit[1] if hit and _norm(hit[1]) != _norm(it["question"]) else None,
                       "warn": warn})
    return plan, {r["id"] for r in rows} - used, detail


def _merge_items(conn, ledger_id: int, items: list[dict]) -> dict:
    """합치기: 새 질문은 끝에 추가, 같은 질문은 내용 갱신(자리 유지), 붙여 넣지 않은 질문은 그대로 둔다.
    (갱신본에서 Claude 가 기존 질문을 빠뜨려도 지워지지 않게)"""
    plan, kept, _ = _plan(conn, ledger_id, items)
    sort = conn.execute("SELECT COALESCE(MAX(sort), 0) FROM ledger_items WHERE ledger_id=?",
                        (ledger_id,)).fetchone()[0]
    cnt = {"new": 0, "updated": 0, "kept": len(kept)}
    for iid, it in plan:
        vals = [it.get(c) for c in _ITEM_COLS]
        extra = json.dumps(it.get("extra") or {}, ensure_ascii=False)
        if iid:
            conn.execute(f"UPDATE ledger_items SET question=?, {', '.join(c + '=?' for c in _ITEM_COLS)}, "
                         "extra=? WHERE id=?", [it["question"], *vals, extra, iid])
            conn.execute("DELETE FROM ledger_numbers WHERE item_id=?", (iid,))
            cnt["updated"] += 1
        else:
            sort += 1
            iid = conn.execute(
                f"INSERT INTO ledger_items(ledger_id, sort, question, {', '.join(_ITEM_COLS)}, extra) "
                f"VALUES(?,?,?,{','.join('?' * len(_ITEM_COLS))},?)",
                [ledger_id, sort, it["question"], *vals, extra]).lastrowid
            cnt["new"] += 1
        conn.executemany(
            "INSERT INTO ledger_numbers(item_id, sort, label, value, as_of, source, grade, verify) "
            "VALUES(?,?,?,?,?,?,?,?)",
            [(iid, n_sort, *[n.get(c) for c in _NUM_COLS]) for n_sort, n in enumerate(it["numbers"], 1)])
    return cnt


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

def _create_ledger(conn, lg: dict, user: str | None, now: str) -> int:
    lid = conn.execute(
        "INSERT INTO ledgers(kind, target, authors, organized_at, raw, updated_by, updated_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (lg["kind"], lg["target"], lg.get("authors"), lg.get("organized_at"), lg["raw"], user, now)).lastrowid
    _merge_items(conn, lid, lg["items"])
    return lid


def _update_ledger(conn, base, lg: dict, user: str | None, now: str) -> None:
    lid = base["id"]
    _merge_items(conn, lid, lg["items"])
    raw = to_markdown({**dict(base), "authors": lg.get("authors") or base["authors"],
                       "organized_at": lg.get("organized_at") or base["organized_at"]}, _items(conn, lid))
    if base["raw"] != raw:
        conn.execute("INSERT INTO ledger_versions(ledger_id, raw, saved_by, saved_at) VALUES(?,?,?,?)",
                     (lid, base["raw"], base["updated_by"], base["updated_at"]))
    conn.execute("UPDATE ledgers SET authors=COALESCE(?, authors), organized_at=COALESCE(?, organized_at), "
                 "raw=?, updated_by=?, updated_at=? WHERE id=?",
                 (lg.get("authors"), lg.get("organized_at"), raw, user, now, lid))


@router.post("/api/ledgers/import")
def import_ledgers(request: Request, text: str = Body(...), dry_run: bool = Body(True),
                   mode: str = Body("new"), ledger_id: int | None = Body(None)):
    """붙여넣기. dry_run=True 면 저장하지 않고 미리보기만.

    mode=new    : [+ 새 장부 추가] — 처음 만드는 장부만(여러 개 가능). 이미 있는 장부는 막는다.
    mode=update : [갱신본 붙여넣기] — ledger_id 장부에 합친다(새 질문 추가·같은 질문 갱신·나머지 유지).
                  갱신본 안의 다른 묶음: 처음 보는 대상은 새 장부로 추가, 다른 기존 장부는 막는다
                  (그 장부를 열어 붙여 넣어야 함 — 엉뚱한 장부를 고치지 않게).
    미리보기의 장부별 role: merge(이 장부에 합침) / new(새 장부) — 질문별 처리는 detail.
    """
    if len(text) > MAX_TEXT:
        raise HTTPException(400, "너무 깁니다 (200만 자 이하)")
    if mode not in ("new", "update"):
        raise HTTPException(400, "mode 는 new / update")
    parsed = parse(text)
    if not parsed:
        raise HTTPException(400, "'## 장부' 로 시작하는 부분을 찾지 못했습니다")
    conn = db.connect()
    try:
        base = None
        if mode == "update":
            base = conn.execute("SELECT * FROM ledgers WHERE id=?", (ledger_id,)).fetchone()
            if not base:
                raise HTTPException(404, "갱신할 장부가 없습니다")
        preview, seen = [], set()
        for lg in parsed:
            key = (lg.get("kind"), lg.get("target"))
            row = conn.execute("SELECT id FROM ledgers WHERE kind=? AND target=?", key).fetchone()
            is_base = bool(base) and key == (base["kind"], base["target"])
            lg["role"] = "merge" if is_base else "new"
            err = _check(lg)
            if not err and key in seen:
                err = "같은 대상의 묶음이 두 번 있습니다 — 하나로 합쳐서 붙여 넣으세요"
            elif not err and row and not is_base:
                err = ("이미 있는 장부입니다 — 그 장부를 열어 [갱신본 붙여넣기]로 업데이트하세요" if mode == "new"
                       else f"다른 기존 장부('{key[0]} · {key[1]}')입니다 — 그 장부를 열어 따로 붙여 넣으세요")
            seen.add(key)
            plan, kept, detail = _plan(conn, base["id"] if is_base else None, lg["items"])
            lg["codes"] = _link_codes(conn, lg)
            warn = None
            if not err and lg.get("kind") == "종목" and not lg["codes"] and not (is_base and conn.execute(
                    "SELECT 1 FROM ledger_stocks WHERE ledger_id=?", (base["id"],)).fetchone()):
                warn = "종목 마스터에서 이 이름의 종목을 찾지 못해 자동 연결되지 않습니다 (저장 후 화면에서 연결)"
            preview.append({
                "target": lg.get("target"), "kind": lg.get("kind"), "role": lg["role"],
                "codes": lg["codes"], "warn": warn, "error": err,
                "items": len(lg["items"]), "numbers": sum(len(i["numbers"]) for i in lg["items"]),
                "tracked": sum(1 for i in lg["items"] if (i.get("track") or "").startswith("★")),
                "new": sum(1 for iid, _ in plan if not iid), "updated": sum(1 for iid, _ in plan if iid),
                "kept": len(kept), "detail": detail if is_base else None})
        if dry_run or any(p["error"] for p in preview):
            return {"saved": False, "ledgers": preview,
                    "no_base": bool(base) and not any(p["role"] == "merge" for p in preview)}

        user, now, ids = _user(request), _now(), []
        for lg in parsed:
            if lg["role"] == "merge":
                _update_ledger(conn, base, lg, user, now)
                lid = base["id"]
            else:
                lid = _create_ledger(conn, lg, user, now)
            for code in lg["codes"]:
                conn.execute("INSERT OR IGNORE INTO ledger_stocks(ledger_id, code) VALUES(?,?)", (lid, code))
            ids.append(lid)
        conn.commit()
    finally:
        conn.close()
    # 갱신이면 원래 장부를 먼저 연다
    if base and base["id"] in ids:
        ids = [base["id"]] + [i for i in ids if i != base["id"]]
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
        return {**dict(lg), "stocks": stocks, "versions": versions, "html": _html_info(conn, lid),
                "items": _items(conn, lid)}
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
        for t in ("ledger_items", "ledger_stocks", "ledger_versions", "ledger_html"):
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


# ==================== HTML 자료 (프롬프트 'HTML 자료' 결과) ====================
# claude.ai 가 만든 HTML 을 장부마다 저장(새로 저장할 때마다 한 줄 추가 = 이전 판 보관)하고 화면에서 본다.
# 보여 줄 때는 CSP sandbox 로 '다른 출처' 처럼 격리한다 — 붙여 넣은 HTML 의 스크립트가 로그인 세션·API 에
# 손대지 못하게(새 창으로 직접 열어도 같은 헤더라 안전).
MAX_HTML = 5_000_000
_RE_FENCE = re.compile(r"```(?:html)?\s*\n(.*?)```", re.S | re.I)
_RE_DOC = re.compile(r"(<!doctype html.*?</html>|<html.*?</html>)", re.S | re.I)
_SANDBOX_HEADERS = {
    "Content-Security-Policy": "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox",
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
