"""증권사 리포트 수집 — navercomp.wisereport.co.kr 「최근리포트」 (2026-11-22~).

네이버 종목분석(WISEreport) 화면이 서버에서 그려 주는 표(table#tableCmpDetail)를
읽는다. 키 불필요. 종목당 최신 20건(화면 고정)이라 매일 돌려 DB에 이력을 쌓는다.

- 네이버 리서치 API(m.stock.naver.com/api/research)는 NH·KB·삼성·한투가 빠지고
  최신분이 늦어 교체했다.
- 출처에 리포트 고유번호·PDF 링크가 없다 → (종목, 일자, 증권사, 제목) 으로 중복 판정.
- 공식 API가 아니라 화면 구조가 바뀌면 깨진다. 표 자체가 없으면 예외를 올려
  '조용히 0건'이 되지 않게 한다(리포트가 없는 종목은 표는 있고 행만 없다).
"""
import html
import re
import time
from datetime import datetime, timedelta, timezone

import httpx

from .. import db

URL = "https://navercomp.wisereport.co.kr/v2/company/c1080001.aspx?cmp_cd={code}"
HEADERS = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/120 Safari/537.36")}
BATCH_SLEEP = 0.3          # 배치에서 종목 간 간격(초)
BATCH_REFRESH_HOURS = 20   # 배치: 이 시간 안에 받은 종목은 건너뜀 (하루 1회)


class ReportSourceError(RuntimeError):
    pass


def source_url(code: str) -> str:
    """사용자에게 보여줄 원본 화면 링크 (원문 PDF는 출처가 제공하지 않음)."""
    return URL.format(code=code)


# ---------- 파싱 ----------

_ROW_RE = re.compile(
    r'<td scope="row"[^>]*>\s*(\d\d/\d\d/\d\d)\s*</td>(.*?)</tr>', re.S)


def _text(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def _summary(raw: str, title: str) -> str | None:
    """data-content → 줄바꿈 텍스트. 첫 줄은 제목 반복이라 버린다."""
    s = html.unescape(raw)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    lines = [ln.strip() for ln in s.split("\n") if ln.strip()]
    if lines and lines[0] == title.strip():
        lines = lines[1:]
    return "\n".join(lines) or None


def _int(v: str | None) -> int | None:
    digits = re.sub(r"[^\d]", "", v or "")
    return int(digits) if digits else None


def parse(page: str) -> list[dict]:
    if 'id="tableCmpDetail"' not in page:
        raise ReportSourceError("리포트 표(tableCmpDetail)가 없습니다 — 화면 구조 변경 의심")
    out = []
    for yymmdd, body in _ROW_RE.findall(page):
        m_title = re.search(r"title='([^']*)'\s*data-original-title", body)
        title = html.unescape(m_title.group(1)).strip() if m_title else ""
        cells = {k: _text(v) for k, v in
                 re.findall(r"<td class='(c\d)[^']*'[^>]*>(.*?)</td>", body, re.S)}
        m_op = re.search(r"class='c5[^']*'.*?title='([^']*)'", body, re.S)
        m_tp = re.search(r"class='c6[^']*'.*?title='([^']*)'", body, re.S)
        m_sum = re.search(r'data-content="(.*?)"\s*id=', body, re.S)
        broker = cells.get("c4") or ""
        if not title or not broker:
            continue
        yy, mm, dd = yymmdd.split("/")
        out.append({
            "date": f"20{yy}{mm}{dd}",
            "title": title,
            "author": cells.get("c3") or None,
            "broker": broker,
            "opinion": (m_op.group(1).strip() or None) if m_op else None,
            "target_price": _int(m_tp.group(1)) if m_tp else None,
            "summary": _summary(m_sum.group(1), title) if m_sum else None,
            "pages": cells.get("c8") or None,
        })
    return out


# ---------- 수집/저장 ----------

def fetch(code: str, client: httpx.Client | None = None) -> list[dict]:
    own = client is None
    client = client or httpx.Client(headers=HEADERS, timeout=10)
    try:
        r = client.get(URL.format(code=code))
    finally:
        if own:
            client.close()
    if r.status_code != 200:
        raise ReportSourceError(f"리포트 화면 HTTP {r.status_code}")
    return parse(r.text)


def save(conn, code: str, rows: list[dict]) -> int:
    now = datetime.now(timezone.utc).isoformat()
    for x in rows:
        conn.execute(
            "INSERT INTO reports(code,date,broker,title,author,opinion,"
            "target_price,summary,pages,created_at) VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(code,date,broker,title) DO UPDATE SET "
            "author=excluded.author, opinion=excluded.opinion, "
            "target_price=excluded.target_price, summary=excluded.summary, "
            "pages=excluded.pages",
            (code, x["date"], x["broker"], x["title"], x["author"], x["opinion"],
             x["target_price"], x["summary"], x["pages"], now))
    conn.execute(
        "INSERT INTO reports_fetched(code,fetched_at) VALUES(?,?) "
        "ON CONFLICT(code) DO UPDATE SET fetched_at=excluded.fetched_at",
        (code, now))
    conn.commit()
    return len(rows)


def fetched_within(conn, code: str, hours: float) -> bool:
    row = conn.execute("SELECT fetched_at FROM reports_fetched WHERE code=?",
                       (code,)).fetchone()
    if not row:
        return False
    try:
        at = datetime.fromisoformat(row["fetched_at"])
    except (TypeError, ValueError):
        return False
    return datetime.now(timezone.utc) - at < timedelta(hours=hours)


def collect_reports_one(conn, code: str, refresh_hours: float = 0,
                        client: httpx.Client | None = None) -> int:
    """한 종목 리포트 수집·저장. refresh_hours 안에 받은 적 있으면 건너뜀."""
    if refresh_hours and fetched_within(conn, code, refresh_hours):
        return 0
    return save(conn, code, fetch(code, client))


def collect_reports_batch(resume: bool = True, limit: int | None = None) -> None:
    """전 종목(ETF 제외 — 리포트 없음) 배치. runner 의 커서·진척도 기록을 재사용."""
    from .runner import run_per_stock
    http = httpx.Client(headers=HEADERS, timeout=10)
    conn0 = db.connect()
    try:
        etf = {r["code"] for r in conn0.execute(
            "SELECT code FROM stocks WHERE type='ETF'")}
    finally:
        conn0.close()

    def one(_client, conn, code):
        if code in etf or fetched_within(conn, code, BATCH_REFRESH_HOURS):
            return 0
        n = save(conn, code, fetch(code, http))
        time.sleep(BATCH_SLEEP)
        return n

    try:
        run_per_stock(None, "reports", one, resume, limit)
    finally:
        http.close()
