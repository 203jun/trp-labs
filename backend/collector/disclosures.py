"""공시 수집 — DART 웹 공시검색의 내부 주소 POST /dsab001/search.ax (키 불필요).

DART 공시검색 화면(html/search/SearchCompany_M2.html)이 목록을 그릴 때 부르는 주소를
직접 호출해 HTML 표 조각을 읽는다. 오픈API 키도 브라우저(Playwright)도 필요 없다.
(jstocks 는 같은 화면을 Playwright 로 열어 읽는다 — 2026-11-22 두 세션이 확인)

두 단계:
1) 회사코드 매핑(dart_corp): 종목코드 → DART 고유번호(corp_code). 검색 화면을
   종목코드로 열면 hidden textCrpCik 에 들어 있다. 매핑이 없는 종목만 조회하므로
   최초 1회(약 3,900종목, 간격 포함 30~40분)만 오래 걸리고 이후엔 신규 상장분만.
2) 시장 전체 공시: 회사명 없이 공시유형 전체 + 기간으로 조회(하루 약 500건 → 5~8페이지).
   유가·코스닥 행 중 매핑된 회사만 저장. 이어받기는 meta `dart_last_date`.

비공식 내부 주소라 DART 화면이 바뀌면 깨진다. 표가 없으면 예외를 올려
'조용히 0건'이 되지 않게 한다(jstocks 는 chromium 이 사라져 두 달 조용히 실패한 적 있음).
"""
import html as htmllib
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

from .. import db, settings

BASE = "https://dart.fss.or.kr"
PAGE_URL = BASE + "/html/search/SearchCompany_M2.html"
SEARCH_URL = BASE + "/dsab001/search.ax"
VIEW_URL = BASE + "/dsaf001/main.do?rcpNo={rcept_no}"
META_KEY = "dart_last_date"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120 Safari/537.36")
PAGE_SIZE = 100          # maxResults (100 확인됨)
REQ_SLEEP = 0.5          # 요청 간격(초) — 비공식 주소라 여유 있게
RETRIES = 4              # 일시 오류 재시도 횟수 (3·6·9초 간격)
MAP_RECHECK_DAYS = 7     # 매핑 실패(corp_code 없음, 예: DART 미등록 신규상장) 재시도 주기
MARKETS = {"kospi": "유가", "kosdaq": "코스닥"}   # 저장 대상 시장 태그


class DartError(RuntimeError):
    pass


def view_url(rcept_no: str) -> str:
    return VIEW_URL.format(rcept_no=rcept_no)


# ---------- HTTP ----------

class _Dart:
    def __init__(self):
        self.http = httpx.Client(headers={"User-Agent": UA}, timeout=30)
        page = self._get(PAGE_URL)  # 세션 쿠키 + 공시유형 목록
        self.types = sorted(set(re.findall(
            r'name="publicType"[^>]*value="([A-Z]\d{3})"', page)))
        if not self.types:
            raise DartError("공시검색 화면에서 공시유형을 찾지 못했습니다 — 화면 구조 변경 의심")

    def close(self):
        self.http.close()

    def _send(self, method: str, url: str, **kw) -> httpx.Response:
        """일시 오류(타임아웃·연결·5xx)는 RETRIES 번까지 간격을 늘려 재시도."""
        last = None
        for attempt in range(RETRIES):
            try:
                r = self.http.request(method, url, **kw)
                if r.status_code < 500:
                    return r
                last = f"HTTP {r.status_code}"
            except httpx.HTTPError as e:
                last = type(e).__name__
            time.sleep(3 * (attempt + 1))
        raise DartError(f"DART 요청 실패({RETRIES}회 재시도): {last}")

    def _get(self, url, params=None) -> str:
        r = self._send("GET", url, params=params)
        if r.status_code != 200:
            raise DartError(f"DART HTTP {r.status_code}")
        return r.text

    def search(self, *, page: int, start: str, end: str, crp_nm: str = "",
               all_types: bool = False, size: int = PAGE_SIZE) -> str:
        form = [("currentPage", str(page)), ("maxResults", str(size)),
                ("maxLinks", "10"), ("sort", "date"), ("series", "desc"),
                ("textCrpCik", ""), ("pageGubun", "corp"), ("textCrpNm", crp_nm),
                ("finalReport", "recent"), ("startDate", start), ("endDate", end)]
        if all_types:
            form += [("publicType", t) for t in self.types]
        r = self._send("POST", SEARCH_URL, content=urlencode(form), headers={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest", "Referer": PAGE_URL})
        if r.status_code != 200:
            raise DartError(f"DART HTTP {r.status_code}")
        if "<table" not in r.text:
            raise DartError("공시 목록 표가 없습니다 — 화면 구조 변경 또는 차단 의심")
        return r.text


# ---------- 파싱 ----------

def _clean(fragment: str) -> str:
    s = htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment))
    return re.sub(r"\s+", " ", s).strip()


def parse_rows(page: str) -> list[dict]:
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        m_rcp = re.search(r"rcpNo=(\d+)", row)
        m_corp = re.search(r"openCorpInfoNew\('(\d+)'", row)
        if not m_rcp or not m_corp:
            continue
        tds = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(tds) < 5:
            continue
        m_mkt = re.search(r'class="tagCom_([a-z]+)"', tds[1])
        m_dt = re.search(r"(\d{4})\.(\d\d)\.(\d\d)", tds[4])
        if not m_dt:
            continue
        m_name = re.search(r"<a[^>]*openCorpInfoNew[^>]*>(.*?)</a>", tds[1], re.S)
        out.append({
            "rcept_no": m_rcp.group(1),
            "corp_code": m_corp.group(1),
            "corp_name": _clean(m_name.group(1)) if m_name else "",
            "market": m_mkt.group(1) if m_mkt else "",
            "title": _clean(re.sub(r"<!--.*?-->", "", tds[2], flags=re.S)),
            "submitter": _clean(tds[3]) or None,
            "rcept_dt": "".join(m_dt.groups()),
            "rm": _clean(tds[5]) if len(tds) > 5 else None,
        })
    return out


def total_pages(page: str) -> int:
    m = re.search(r"\[\d+/(\d+)\]", page)
    return int(m.group(1)) if m else 1


# ---------- 1) 회사코드 매핑 ----------

def _lookup_corp(dart: _Dart, code: str) -> str | None:
    """종목코드 → corp_code. 공시검색 화면을 종목코드로 열면 서버가 hidden input
    textCrpCik 에 회사코드를 미리 채워 준다(0.1초 내외, 공시가 없는 회사도 나옴).
    결과 목록으로 찾는 방식은 공시가 많은 회사(삼성전자 16초)가 느려 쓰지 않는다."""
    page = dart._get(PAGE_URL, params={"textCrpNM": code})
    m = re.search(r'name="textCrpCik"[^>]*value="(\d+)"', page)
    return m.group(1) if m else None


def _lookup_corp_by_name(dart: _Dart, name: str) -> str | None:
    """회사명으로 공시 목록 검색 → 행의 회사명이 정확히 같고 회사가 하나면 그 코드.
    영문 섞인 신형 종목코드(예: 0001A0)는 화면이 코드로 회사를 못 찾아서 쓴다."""
    today = date.today()
    start = today.replace(year=today.year - 3)
    rows = parse_rows(dart.search(page=1, start=f"{start:%Y%m%d}",
                                  end=f"{today:%Y%m%d}", crp_nm=name, size=30))
    target = name.replace(" ", "")
    corps = {r["corp_code"] for r in rows
             if r["corp_name"].replace(" ", "") == target and r["market"] in MARKETS}
    return corps.pop() if len(corps) == 1 else None


def _common_code(conn, code: str) -> str | None:
    """우선주 → 보통주 코드. DART 는 보통주 코드로만 회사를 찾는다.
    끝자리를 0으로 바꾼 코드가 있고 우선주 이름이 보통주 이름으로 시작할 때만 인정
    (예: 000087 하이트진로2우B → 000080 하이트진로, 005935 삼성전자우 → 005930)."""
    if code.endswith("0"):
        return None
    base = code[:-1] + "0"
    names = {r["code"]: r["name"] for r in conn.execute(
        "SELECT code, name FROM stocks WHERE code IN (?,?)", (code, base))}
    if base in names and names.get(code, "").startswith(names[base]):
        return base
    return None


def map_corps(dart: _Dart, conn, limit: int | None = None,
              codes: list[str] | None = None) -> int:
    """매핑 없는 종목(ETF 제외)의 corp_code 조회·저장. 처리한 종목 수 반환."""
    thr = (datetime.now(timezone.utc) - timedelta(days=MAP_RECHECK_DAYS)).isoformat()
    todo = [r["code"] for r in conn.execute(
        "SELECT s.code FROM stocks s LEFT JOIN dart_corp d ON d.code=s.code "
        "WHERE COALESCE(s.type,'')<>'ETF' AND (d.code IS NULL OR "
        "(d.corp_code IS NULL AND d.checked_at < ?)) ORDER BY s.code", (thr,))]
    if codes:
        todo = [c for c in todo if c in set(codes)]
    if limit is not None:
        todo = todo[:limit]
    if not todo:
        return 0
    names = {r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM stocks")}
    print(f"[disclosures] 회사코드 매핑 {len(todo)}종목 (최초 1회는 오래 걸림)")
    for i, code in enumerate(todo, 1):
        try:
            corp = _lookup_corp(dart, code)
            if corp is None and (base := _common_code(conn, code)):
                time.sleep(REQ_SLEEP)
                corp = _lookup_corp(dart, base)        # 우선주 → 보통주
            if corp is None and names.get(code):
                time.sleep(REQ_SLEEP)
                corp = _lookup_corp_by_name(dart, names[code])  # 신형 코드 등
        except DartError as e:
            print(f"[disclosures] {code} 매핑 실패: {e}")
            corp = None
        conn.execute(
            "INSERT INTO dart_corp(code,corp_code,checked_at) VALUES(?,?,?) "
            "ON CONFLICT(code) DO UPDATE SET corp_code=excluded.corp_code, "
            "checked_at=excluded.checked_at",
            (code, corp, datetime.now(timezone.utc).isoformat()))
        conn.commit()
        if i % 50 == 0 or i == len(todo):
            db.progress_set(conn, "disclosures", done=i, total=len(todo),
                            message=f"회사코드 매핑 {i}/{len(todo)}")
            print(f"[disclosures] 매핑 {i}/{len(todo)}")
        time.sleep(REQ_SLEEP)
    return len(todo)


# ---------- 2) 시장 전체 공시 ----------

def collect_disclosures(map_limit: int | None = None, frm: str | None = None,
                        to: str | None = None, codes: list[str] | None = None,
                        force: bool = False) -> dict:
    """시장 전체 공시 수집.

    기본: 마지막 수집일(meta dart_last_date)부터 오늘까지. 처음이면 DISCLOSURE_HISTORY_DAYS.
    frm/to: 기간 지정(YYYYMMDD). codes: 그 종목만 매핑·저장. force: 마지막 수집일 무시하고
    기본 기간(90일) 전부 다시. 이어받기 지점은 기본 기간으로 돌았을 때만 갱신한다.
    """
    conn = db.connect()
    dart = None
    saved = calls = 0
    try:
        db.progress_set(conn, "disclosures", phase="running", done=0, total=0,
                        message="DART 접속 중")
        dart = _Dart()
        mapped = map_corps(dart, conn, map_limit, codes)

        # corp_code → 대표 종목코드 (보통주·우선주가 같은 회사면 가장 작은 코드)
        corp2code: dict[str, str] = {}
        for r in conn.execute("SELECT code, corp_code FROM dart_corp "
                              "WHERE corp_code IS NOT NULL ORDER BY code"):
            corp2code.setdefault(r["corp_code"], r["code"])

        today = date.today()
        last = None if force else db.meta_get(conn, META_KEY)
        start = (datetime.strptime(last, "%Y%m%d").date() if last
                 else today - timedelta(days=settings.DISCLOSURE_HISTORY_DAYS))
        s, e = frm or f"{start:%Y%m%d}", to or f"{today:%Y%m%d}"
        if s > e:
            raise DartError(f"시작일 {s} 이 종료일 {e} 보다 뒤입니다")
        only = set(codes) if codes else None
        print(f"[disclosures] 공시 {s} ~ {e}" + (f" (종목 {len(only)}개)" if only else ""))
        now = datetime.now(timezone.utc).isoformat()
        page, pages = 1, 1
        while page <= pages:
            body = dart.search(page=page, start=s, end=e, all_types=True)
            calls += 1
            pages = total_pages(body)
            for x in parse_rows(body):
                code = corp2code.get(x["corp_code"])
                if (not code or x["market"] not in MARKETS
                        or not (s <= x["rcept_dt"] <= e)
                        or (only and code not in only)):
                    continue
                conn.execute(
                    "INSERT INTO disclosures(rcept_no,code,corp_code,rcept_dt,title,"
                    "submitter,rm,created_at) VALUES(?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(rcept_no) DO UPDATE SET title=excluded.title, "
                    "submitter=excluded.submitter, rm=excluded.rm",
                    (x["rcept_no"], code, x["corp_code"], x["rcept_dt"], x["title"],
                     x["submitter"], x["rm"] or None, now))
                saved += 1
            conn.commit()
            if page % 20 == 0 or page == pages:
                db.progress_set(conn, "disclosures", done=page, total=pages,
                                message=f"공시 {page}/{pages}페이지, {saved}건")
                print(f"[disclosures] {page}/{pages}페이지 누적 {saved}건")
            page += 1
            time.sleep(REQ_SLEEP)
        # 끝까지 성공했을 때만 이어받기 지점 갱신 (중간 실패 → 다음 실행이 같은 구간부터)
        if not (frm or to or codes):  # 지정 실행은 이어받기 지점을 건드리지 않는다
            db.meta_set(conn, META_KEY, e)
        db.progress_set(conn, "disclosures", phase="done", done=pages, total=pages,
                        message=f"{saved}건 저장 (매핑 {mapped}종목, 요청 {calls}회)")
        conn.commit()
        return {"saved": saved, "calls": calls, "mapped": mapped, "from": s}
    except Exception as ex:
        db.progress_set(conn, "disclosures", phase="error", message=str(ex)[:200])
        conn.commit()
        raise
    finally:
        if dart:
            dart.close()
        conn.close()
