"""기업정보: 종목별 기본 정보 (섹션 7개, 장부와 별개로 종목에 직접 붙는다).

종목상세 '종목 요약' 카드의 섹션 버튼 → claude.ai 새 대화(시작 문구) → Claude 가 MCP 로
프롬프트 '기업정보 공통 + 그 섹션'을 받아 작성 → "저장" → stock_profiles 에 새 판.
저장할 때마다 새 행(판)이고, 화면은 섹션마다 최신 판을 보여 주며 이전 판도 고를 수 있다.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from .. import db

router = APIRouter()

# (key, 화면 이름, 프롬프트 key) — 순서 = 화면 순서
SECTIONS = (
    ("overview", "회사 개요"),
    ("business", "사업 구조·매출 구성"),
    ("customers", "고객·공급망"),
    ("industry", "산업 현황"),
    ("competition", "경쟁 구도"),
    ("results", "실적 흐름"),
    ("outlook", "성장 동력·전망"),
)
SECTION_TITLE = dict(SECTIONS)
STALE_DAYS = 180   # 이보다 오래된 섹션은 화면에서 흐리게


def prompt_rows():
    """프롬프트 '기업정보' 묶음: 공통 + 섹션 7개 (no, key, title, usage). 본문은 backend/prompts/profile_*.md."""
    rows = [(11, "profile_common", "공통",
             "모든 섹션에 함께 들어감 (원칙·출력 형식·저장 방법)")]
    for i, (key, title) in enumerate(SECTIONS):
        rows.append((12 + i, f"profile_{key}", title, f"종목상세 [기업정보 · {title}] → 공통 + 이 지시"))
    return rows


@router.get("/api/stocks/{code}/profiles")
def stock_profiles(code: str):
    """섹션마다 최신 판(본문 포함)과 판 목록. 판이 없는 섹션은 latest=None."""
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, section, body, created_by, created_at FROM stock_profiles "
            "WHERE code=? ORDER BY id DESC", (code,)).fetchall()
    finally:
        conn.close()
    by = {}
    for r in rows:
        by.setdefault(r["section"], []).append(r)
    now = datetime.now(timezone.utc)
    out = []
    for key, title in SECTIONS:
        vs = by.get(key, [])
        latest = None
        if vs:
            r = vs[0]
            try:
                age = (now - datetime.fromisoformat(r["created_at"])).days
            except (TypeError, ValueError):
                age = None
            latest = {"id": r["id"], "body": r["body"], "created_by": r["created_by"],
                      "created_at": r["created_at"], "stale": age is not None and age > STALE_DAYS}
        out.append({"key": key, "title": title, "latest": latest,
                    "versions": [{"id": v["id"], "created_by": v["created_by"],
                                  "created_at": v["created_at"]} for v in vs]})
    return {"code": code, "sections": out, "stale_days": STALE_DAYS}


@router.get("/api/profiles/{pid}")
def profile_version(pid: int):
    """판 하나(이전 판 보기)."""
    conn = db.connect()
    try:
        r = conn.execute("SELECT id, code, section, body, created_by, created_at "
                         "FROM stock_profiles WHERE id=?", (pid,)).fetchone()
    finally:
        conn.close()
    if not r:
        raise HTTPException(404, "없는 판입니다")
    return dict(r)


@router.delete("/api/profiles/{pid}")
def delete_profile(pid: int):
    """판 하나 삭제 (최신 판을 지우면 바로 이전 판이 최신이 된다)."""
    conn = db.connect()
    try:
        n = conn.execute("DELETE FROM stock_profiles WHERE id=?", (pid,)).rowcount
        conn.commit()
    finally:
        conn.close()
    if not n:
        raise HTTPException(404, "없는 판입니다")
    return {"ok": True}


def profile_text(conn, code: str) -> str:
    """기업정보 섹션별 최신 판을 하나의 마크다운으로 (HTML 자료 등 다른 프롬프트의 참고용, {기업정보}).
    없으면 빈 문자열."""
    out = []
    for key, title in SECTIONS:
        r = conn.execute("SELECT body, created_at FROM stock_profiles WHERE code=? AND section=? "
                         "ORDER BY id DESC LIMIT 1", (code, key)).fetchone()
        if r:
            out.append(f"# 기업정보 · {title} ({_kst_day(r['created_at'])} 작성)\n\n{r['body'].strip()}")
    return "\n\n---\n\n".join(out)


# ==================== MCP: 작성 시작·저장 ====================
# claude.ai 에서 'TRP 기업정보: 회사 개요 — 종목명(코드)' → profile_start → 작성 → "저장" → save_profile

MAX_BODY = 200_000


def find_section(name: str) -> tuple[str, str]:
    """섹션 이름(회사 개요) 또는 key(overview) → (key, 이름). 띄어쓰기·가운뎃점 차이는 무시."""
    norm = lambda s: "".join(ch for ch in (s or "") if ch.isalnum()).lower()   # noqa: E731
    q = norm(name)
    for key, title in SECTIONS:
        if q in (norm(key), norm(title)):
            return key, title
    for key, title in SECTIONS:   # '경쟁' 처럼 앞부분만 줘도
        if q and norm(title).startswith(q):
            return key, title
    raise ValueError(f"'{name}' 섹션이 없습니다. 섹션: {', '.join(t for _, t in SECTIONS)}")


def start(conn, code: str, section: str, user: str | None) -> dict:
    """프롬프트 '공통' + 섹션 지시를 합쳐 {종목명}·{종목코드}·{날짜}·{섹션} 등을 채우고, 최신 판이 있으면 붙인다."""
    from . import study
    key, title = find_section(section)
    ctx = study.context(conn, code)
    parts = []
    for pkey, label in (("profile_common", "공통"), (f"profile_{key}", title)):
        try:
            body = study.fill_prompt(conn, pkey, ctx, user)
        except ValueError:
            raise ValueError(f"프롬프트 '기업정보 · {label}' 본문이 없습니다 (backend/prompts/{pkey}.md).")
        parts.append(body.replace("{섹션}", title))
    prompt = parts[0].rstrip() + "\n\n---\n\n# 이번 섹션 지시\n\n" + parts[1].strip()
    prev = conn.execute("SELECT body, created_by, created_at FROM stock_profiles "
                        "WHERE code=? AND section=? ORDER BY id DESC LIMIT 1", (code, key)).fetchone()
    if prev:
        prompt += ("\n\n---\n\n# 이전 판 (참고용 — " + _kst_day(prev["created_at"])
                   + f" · {prev['created_by'] or ''})\n\n" + prev["body"])
    return {"section": key, "section_title": title, "has_previous": bool(prev), "prompt": prompt}


def _kst_day(iso: str | None) -> str:
    from .study import KST
    try:
        return datetime.fromisoformat(iso).astimezone(KST).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return ""


def save(code: str, section: str, markdown: str, user: str | None) -> dict:
    """새 판으로 저장. 코드 블록(```) 감싸기·앞뒤 인사말 없이 본문만."""
    import re
    from .study import _clean
    key, title = find_section(section)
    raw = (markdown or "").replace("\r\n", "\n")
    m = re.search(r"^\s*```[\w-]*\n(.*?)\n\s*```\s*$", raw, re.S | re.M)   # 코드 블록으로 감쌌으면 그 안만
    text = _clean(m.group(1) if m else raw)
    i = text.find("## ")
    if i > 0:
        text = text[i:]
    if len(text) < 50:
        raise ValueError("본문이 너무 짧습니다. 출력한 마크다운 전체를 넣어 주세요.")
    if len(text) > MAX_BODY:
        raise ValueError("본문이 너무 깁니다.")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = db.connect()
    try:
        s = conn.execute("SELECT name FROM stocks WHERE code=?", (code,)).fetchone()
        if not s:
            raise ValueError(f"종목 없음: {code}")
        cur = conn.execute("INSERT INTO stock_profiles(code,section,body,created_by,created_at) "
                           "VALUES(?,?,?,?,?)", (code, key, text, user, now))
        n = conn.execute("SELECT COUNT(*) FROM stock_profiles WHERE code=? AND section=?",
                         (code, key)).fetchone()[0]
        conn.commit()
    finally:
        conn.close()
    return {"saved": True, "id": cur.lastrowid, "stock": f"{s['name']}({code})", "section": title,
            "version": n, "saved_at": _kst_day(now),
            "message": f"{s['name']} 기업정보 '{title}' {n}번째 판으로 저장. 종목상세 '종목 요약' 카드에서 볼 수 있음."}
