"""네이버 기업개요 배치 (종목 분류 재료, 2026-12-16).

- 출처는 종목상세 '종목 요약'(web/app.py stock_summary)과 같다: m.stock.naver.com 재무 JSON 의
  corporationSummary(comment1~N, WISEfn 기업개요). 비어 있으면 wisereport 기업현황(cmp_comment)으로 백업.
- 결과는 같은 표 stock_summaries 에 넣는다(종목상세도 이 캐시를 그대로 씀).
- 매달 한 번(첫 토요일, trp-overview.timer). REFRESH_DAYS 안에 받은 종목은 건너뜀(--force 면 다시).
- 키움을 안 쓰므로 키움 배치 잠금과 무관하다. 키 불필요.
"""
import html
import re
import time
from datetime import datetime, timedelta, timezone

import httpx

from .. import db

HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
FIN_URL = "https://m.stock.naver.com/api/stock/{code}/finance/annual"
WISE_URL = "https://navercomp.wisereport.co.kr/v2/company/c1010001.aspx?cmp_cd={code}"
BATCH_SLEEP = 0.4      # 종목 간 간격(초)
REFRESH_DAYS = 25      # 이 안에 받은 종목은 건너뜀 (한 달에 한 번)


def source_url(code: str) -> str:
    return f"https://stock.naver.com/domestic/stock/{code}/price"


def fetch(code: str, http: httpx.Client) -> str | None:
    """기업개요 글(줄바꿈으로 이은 문장들). 없으면 None."""
    lines: list[str] = []
    r = http.get(FIN_URL.format(code=code))
    if r.status_code == 200 and r.text.strip():
        cs = (r.json() or {}).get("corporationSummary") or {}
        keys = sorted((k for k in cs if k.startswith("comment") and cs[k]),
                      key=lambda k: int(re.sub(r"\D", "", k) or 0))
        lines = [str(cs[k]) for k in keys]
    if not lines:
        r = http.get(WISE_URL.format(code=code))
        m = re.search(r'class="cmp_comment"(.*?)</ul>', r.text, re.S)
        if m:
            lines = [re.sub(r"<[^>]+>", "", li) for li in re.findall(r"<li[^>]*>(.*?)</li>", m.group(1), re.S)]
    lines = [html.unescape(x).strip() for x in lines]
    return "\n".join(x for x in lines if x) or None


def save(conn, code: str, summary: str) -> None:
    conn.execute(
        "INSERT INTO stock_summaries(code,summary,source,updated_at) VALUES(?,?,?,?) "
        "ON CONFLICT(code) DO UPDATE SET summary=excluded.summary, source=excluded.source, updated_at=excluded.updated_at",
        (code, summary, source_url(code), datetime.now(timezone.utc).isoformat()))
    conn.commit()


def _fresh(conn, code: str) -> bool:
    r = conn.execute("SELECT updated_at, summary FROM stock_summaries WHERE code=?", (code,)).fetchone()
    if not r or not r["updated_at"] or not r["summary"]:
        return False
    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(r["updated_at"]) < timedelta(days=REFRESH_DAYS)
    except ValueError:
        return False


def collect_overview_batch(codes: list[str] | None = None, force: bool = False,
                           limit: int | None = None) -> dict:
    """전 종목(거래정지 제외) 기업개요. 종목 하나 실패는 건너뛰고 실패 수로 집계."""
    http = httpx.Client(headers=HEADERS, timeout=10)
    conn = db.connect()
    try:
        targets = codes or [r[0] for r in conn.execute(
            "SELECT code FROM stocks WHERE COALESCE(is_suspended,0)=0 ORDER BY code")]
        if limit:
            targets = targets[:limit]
        total = len(targets)
        print(f"[overview] {total}종목" + (" [force]" if force else ""))
        db.progress_set(conn, "overview", phase="running", done=0, total=total, message="수집 중")
        fetched = skipped = empty = failed = 0
        for i, code in enumerate(targets, 1):
            if not force and _fresh(conn, code):
                skipped += 1
            else:
                try:
                    s = fetch(code, http)
                    if s:
                        save(conn, code, s)
                        fetched += 1
                    else:
                        empty += 1
                        print(f"[overview] ({i}/{total}) {code}: 개요 없음")
                except Exception as e:
                    failed += 1
                    print(f"[overview] ({i}/{total}) {code} 실패: {e}")
                time.sleep(BATCH_SLEEP)
            if i % 100 == 0 or i == total:
                db.progress_set(conn, "overview", done=i, total=total)
                print(f"[overview] {i}/{total} — 받음 {fetched}, 건너뜀 {skipped}, 없음 {empty}, 실패 {failed}")
        msg = f"받음 {fetched}, 건너뜀 {skipped}, 없음 {empty}, 실패 {failed}"
        db.progress_set(conn, "overview", phase="done", done=total, total=total, message=msg)
        print(f"[overview] 완료 — {msg}")
        return {"total": total, "fetched": fetched, "skipped": skipped, "empty": empty, "failed": failed}
    finally:
        conn.close()
        http.close()
