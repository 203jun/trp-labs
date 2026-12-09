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
_RE_ISSUE3 = re.compile(r"^#{2,3}\s*이슈\s*\d*", re.M)   # 형식 3 이슈 머리 (study.py 와 같음)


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


_RE_FENCE_LINE = re.compile(r"^\s*```")


def _strip_fences(lines: list[str]) -> list[str]:
    """코드 블록(```)째 붙여 넣은 경우: 장부가 든 블록이 있으면 블록 안의 줄만 남긴다.
    길어서 두 번에 나눠 받은 결과(블록 사이 '이어서' 같은 말 포함)를 통째로 붙여도 이어지게.
    블록이 없거나 장부가 블록 밖에 있으면 ``` 줄만 뺀다."""
    if not any(_RE_FENCE_LINE.match(ln) for ln in lines):
        return lines
    inside, keep, has_ledger = False, [], False
    for ln in lines:
        if _RE_FENCE_LINE.match(ln):
            inside = not inside
            continue
        if inside:
            keep.append(ln)
            has_ledger = has_ledger or bool(_RE_LEDGER.match(ln.strip()))
    return keep if has_ledger else [ln for ln in lines if not _RE_FENCE_LINE.match(ln)]


def parse(text: str) -> list[dict]:
    """붙여 넣은 마크다운 → [{target, kind, authors, organized_at, raw, codes, items:[…]}]."""
    lines = _strip_fences(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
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
            if base["fmt"] == "3":
                raise HTTPException(400, "스터디 장부(형식 3)는 claude.ai 에서 '장부 마감' → '저장'으로 갱신합니다")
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
            "SELECT l.id, l.kind, l.target, l.authors, l.organized_at, l.updated_by, l.updated_at, l.fmt, "
            "CASE WHEN l.fmt='3' THEN l.raw END AS raw, "
            "(SELECT COUNT(*) FROM ledger_items i WHERE i.ledger_id=l.id) AS items, "
            "(SELECT COUNT(*) FROM ledger_items i WHERE i.ledger_id=l.id AND i.track LIKE '★%') AS tracked "
            "FROM ledgers l ORDER BY l.kind, l.target")]
        for r in rows:
            raw = r.pop("raw")
            if raw is not None:   # 형식 3(스터디): 질문 수 = 이슈 수
                r["items"] = len(_RE_ISSUE3.findall(raw))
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
        lg = conn.execute("SELECT id, kind, target, authors, organized_at, updated_by, updated_at, fmt, "
                          "CASE WHEN fmt='3' THEN raw END AS raw FROM ledgers WHERE id=?", (lid,)).fetchone()
        if not lg:
            raise HTTPException(404, "장부 없음")
        stocks = [dict(r) for r in conn.execute(
            "SELECT ls.code, s.name FROM ledger_stocks ls LEFT JOIN stocks s ON s.code=ls.code "
            "WHERE ls.ledger_id=? ORDER BY s.name", (lid,))]
        versions = conn.execute("SELECT COUNT(*) FROM ledger_versions WHERE ledger_id=?",
                                (lid,)).fetchone()[0]
        return {**dict(lg), "stocks": stocks, "versions": versions, "html": _html_info(conn, lid),
                "card": _card_info(conn, lid),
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
        if lg["fmt"] == "3":   # 스터디 장부 = 저장된 본문 그대로
            return {"text": lg["raw"]}
        return {"text": to_markdown(dict(lg), _items(conn, lid))}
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
        ids = [r[0] for r in conn.execute("SELECT id FROM ledger_items WHERE ledger_id=?", (lid,))]
        conn.executemany("DELETE FROM ledger_numbers WHERE item_id=?", [(i,) for i in ids])
        for t in ("ledger_items", "ledger_stocks", "ledger_versions", "ledger_html", "ledger_cards"):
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
            "(SELECT COUNT(*) FROM ledger_items i WHERE i.ledger_id=l.id) AS items, "
            "EXISTS(SELECT 1 FROM ledger_html h WHERE h.ledger_id=l.id) AS has_html "
            "FROM ledger_stocks ls JOIN ledgers l ON l.id=ls.ledger_id WHERE ls.code=? "
            "ORDER BY CASE l.kind WHEN '종목' THEN 0 WHEN '섹터' THEN 1 ELSE 2 END, l.target", (code,))]
    finally:
        conn.close()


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
