"""증권사 리포트 수집 — navercomp.wisereport.co.kr 「최근리포트」 (2026-11-22~).

네이버 종목분석(WISEreport) 화면이 서버에서 그려 주는 표(table#tableCmpDetail)를
읽는다. 키 불필요. 종목당 최신 20건(화면 고정)이라 매일 돌려 DB에 이력을 쌓는다.
수집 대상은 초관심·관심·체크 종목(stock_tier)만 — 전종목 요청을 피한다 (2026-12-26 토글 → 등급).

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


class ReportSiteMissing(ReportSourceError):
    """사이트가 그 종목 리포트 화면을 에러 화면으로 넘김(예: ISC 095340 → ConsiderErrorPage) — 우리 실패 아님 (2026-12-26).
    배치는 '사이트 오류'로 따로 세고(실패 아님 → 배지 완료·텔레그램 안 감), 받은 것으로 기록(리포트 0건)."""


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
    if r.status_code in (301, 302, 303, 307) and "error" in (r.headers.get("location") or "").lower():
        raise ReportSiteMissing("사이트가 이 종목 리포트 화면을 열지 않음(에러 화면으로 넘김)")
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
    try:
        rows = fetch(code, client)
    except ReportSiteMissing:
        rows = []                      # 사이트에 화면이 없음 — 받은 것으로 기록(리포트 없음)
    return save(conn, code, rows)


def watched_codes(conn) -> list[str]:
    """수집 대상 = 초관심·관심·체크 종목 (2026-12-26 — 토글 대신 등급, report_watch 는 등급과 맞춰 두는 거울)."""
    return [r[0] for r in conn.execute("SELECT code FROM stock_tier WHERE tier IN ('focus','wait','check') ORDER BY code")]


def set_watch(conn, code: str, on: bool, user: str | None = None) -> None:
    if on:
        conn.execute(
            "INSERT INTO report_watch(code,enabled_by,enabled_at) VALUES(?,?,?) "
            "ON CONFLICT(code) DO NOTHING",
            (code, user, datetime.now(timezone.utc).isoformat()))
    else:
        conn.execute("DELETE FROM report_watch WHERE code=?", (code,))
    conn.commit()


def collect_reports_batch(codes: list[str] | None = None, force: bool = False,
                          limit: int | None = None) -> dict:
    """리포트 배치. 기본 대상 = 초관심·관심·체크 종목만.

    codes 를 주면 토글과 무관하게 그 종목. BATCH_REFRESH_HOURS 안에 받은 종목은
    건너뜀(force 면 다시). 종목 하나 실패는 건너뛰고 실패 수로 집계.
    """
    http = httpx.Client(headers=HEADERS, timeout=10)
    conn = db.connect()
    try:
        targets = codes or watched_codes(conn)
        if limit:
            targets = targets[:limit]
        total = len(targets)
        print(f"[reports] {total}종목" + (" (토글 on 종목)" if not codes else "")
              + (" [force]" if force else ""))
        db.progress_set(conn, "reports", phase="running", done=0, total=total,
                        message="수집 중")
        fetched = skipped = failed = site_err = 0
        for i, code in enumerate(targets, 1):
            if not force and fetched_within(conn, code, BATCH_REFRESH_HOURS):
                skipped += 1
            else:
                try:
                    n = save(conn, code, fetch(code, http))
                    fetched += 1
                    print(f"[reports] ({i}/{total}) {code}: {n}건")
                except ReportSiteMissing as e:
                    site_err += 1
                    save(conn, code, [])       # 받은 것으로 기록 → 누락·다음 날 재시도 대상 아님
                    print(f"[reports] ({i}/{total}) {code} 사이트 쪽 문제: {e}")
                except Exception as e:
                    failed += 1
                    print(f"[reports] ({i}/{total}) {code} 실패: {e}")
                time.sleep(BATCH_SLEEP)
            if i % 50 == 0 or i == total:
                db.progress_set(conn, "reports", done=i, total=total)
        msg = f"수집 {fetched}, 건너뜀 {skipped}, 실패 {failed}" + (f", 사이트 문제 {site_err}" if site_err else "")
        db.progress_set(conn, "reports", phase="done", done=total, total=total, message=msg)
        print(f"[reports] 완료 — {msg}")
        return {"total": total, "fetched": fetched, "skipped": skipped, "failed": failed, "site_err": site_err}
    finally:
        conn.close()
        http.close()
