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
    """프롬프트 화면 '기업정보' 묶음: 공통 + 섹션 7개 (no, key, title, usage). db.init_db 가 넣는다."""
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
