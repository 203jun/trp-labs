"""FastAPI 웹서버 (읽기 전용 — 쓰기는 collector 담당).

실행: uvicorn backend.web.app:app --reload
"""
import asyncio

import contextlib
import json

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import (FileResponse, JSONResponse, RedirectResponse,
                               StreamingResponse)
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .. import db, settings
from . import auth
from .realtime import hub


@contextlib.asynccontextmanager
async def _lifespan(_app: FastAPI):
    # 실시간 시세 WS는 서버 수명과 함께 유지된다 (구독 종목은 조회 시 등록)
    await hub.start()
    try:
        yield
    finally:
        await hub.stop()


app = FastAPI(title="TRP Labs", lifespan=_lifespan)

FRONTEND_DIR = settings.ROOT_DIR / "frontend"

# 시드 계정 준비 (없을 때만 생성)
auth.seed_users()

# 인증 없이 접근 허용하는 경로 (로그인 페이지·정적자원·로그인 API)
_PUBLIC_PATHS = {"/login", "/api/login", "/api/me", "/api/logout",
                 "/favicon.ico"}


def _current_user(request: Request):
    return request.session.get("user")


def _conn():
    return db.connect(readonly=True)


@app.get("/api/health")
def health():
    return {"ok": True, "db": settings.DB_PATH.exists()}


@app.get("/api/collect/status")
def collect_status():
    """수집 진행상황 + 각 데이터 적재량."""
    conn = _conn()
    try:
        jobs = [dict(r) for r in conn.execute(
            "SELECT job, phase, done, total, cursor, message, updated_at "
            "FROM collect_progress")]
        counts = {}
        for label, sql in (
            ("종목수", "SELECT COUNT(*) FROM stocks"),
            ("수집대상", "SELECT COUNT(*) FROM stocks WHERE COALESCE(is_suspended,0)=0"),
            ("일봉_종목", "SELECT COUNT(DISTINCT code) FROM daily_bars"),
            ("일봉_행", "SELECT COUNT(*) FROM daily_bars"),
            ("기본정보_종목", "SELECT COUNT(DISTINCT code) FROM stock_info"),
            ("매매동향_종목", "SELECT COUNT(DISTINCT code) FROM investor_flows"),
            ("외국인_종목", "SELECT COUNT(DISTINCT code) FROM foreign_holding"),
        ):
            counts[label] = conn.execute(sql).fetchone()[0]
        # 전체 수집 소요시간 타이머
        started = db.meta_get(conn, "collect_all_started_at")
        finished = db.meta_get(conn, "collect_all_finished_at")
        timer = {
            "started_at": started or None,
            "finished_at": finished or None,
            # 시작만 있고 종료가 없으면 수집 중
            "running": bool(started) and not finished,
        }
        return {"jobs": jobs, "counts": counts, "timer": timer}
    finally:
        conn.close()


@app.get("/api/stocks/search")
def search_stocks(q: str = Query(min_length=1), limit: int = 10):
    """종목 자동완성: 이름 부분일치(앞부분 우선) + 코드 앞자리 일치."""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT code, name, market FROM stocks "
            "WHERE name LIKE ? OR name LIKE ? OR code LIKE ? "
            "ORDER BY CASE WHEN name LIKE ? THEN 0 ELSE 1 END, LENGTH(name), name "
            "LIMIT ?",
            (f"{q}%", f"%{q}%", f"{q}%", f"{q}%", limit)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.get("/api/stocks/{code}/daily")
def daily_bars(code: str, limit: int = 500, before: str | None = None):
    """일봉 + 지표. 최신순 limit개 (before=YYYYMMDD 이전) → 시간순 반환.

    is_final=0 인 봉은 장중 잠정치다(확정 종가 아님). 프론트에서 구분 표시.
    """
    conn = _conn()
    try:
        sql = ("SELECT b.date, b.open, b.high, b.low, b.close, b.volume, "
               "b.trade_value, b.is_final, i.atr14, i.trend110 "
               "FROM daily_bars b LEFT JOIN indicators_daily i "
               "ON i.code=b.code AND i.date=b.date WHERE b.code=?")
        params: list = [code]
        if before:
            sql += " AND b.date < ?"
            params.append(before)
        sql += " ORDER BY b.date DESC LIMIT ?"
        params.append(limit)
        rows = [dict(r) for r in conn.execute(sql, params)]
        if not rows:
            raise HTTPException(404, f"{code}: 일봉 데이터 없음")
        rows.reverse()
        return {"code": code, "bars": rows, "total": _count_daily(conn, code)}
    finally:
        conn.close()


def _count_daily(conn, code: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM daily_bars WHERE code=?", (code,)).fetchone()[0]


@app.get("/api/stocks/{code}/stream")
async def stock_stream(code: str, request: Request):
    """실시간 체결 SSE. 브라우저가 이 연결을 열고 있는 동안만 키움에 구독한다."""
    q = await hub.listen(code)

    async def gen():
        try:
            snap = hub.snapshot(code)
            if snap:  # 접속 직후 화면이 비지 않게 최신값 먼저
                yield f"data: {json.dumps(snap)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    tick = await asyncio.wait_for(q.get(), timeout=20)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"  # 프록시 idle timeout 방지
                    continue
                yield f"data: {json.dumps(tick)}\n\n"
        finally:
            await hub.unlisten(code, q)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",  # nginx 등에서 버퍼링 금지
    })


@app.get("/api/realtime/status")
def realtime_status():
    """실시간 연결 상태 (수집현황 페이지·디버깅용)."""
    from ..collector import session
    conn = _conn()
    try:
        return {**hub.status(), "in_session": session.in_session(conn)}
    finally:
        conn.close()


@app.get("/api/stocks/{code}/minute")
async def minute_bars(code: str, limit: int = 500, before: str | None = None):
    """1분봉 + 지표 (M5). 조회 시점에 온디맨드 수집(과거분 캐시, 이후 증분)."""
    def _collect():
        from ..collector.minute import collect_minute_one
        from ..kiwoom.client import KiwoomClient
        client = KiwoomClient()
        wconn = db.connect()
        try:
            collect_minute_one(client, wconn, code)
        finally:
            wconn.close()
            client.close()
    try:
        await asyncio.to_thread(_collect)
    except Exception:
        pass  # 수집 실패해도 기존 캐시로 응답 (장 외 시간 등)

    conn = _conn()
    try:
        sql = ("SELECT b.dt, b.open, b.high, b.low, b.close, b.volume, "
               "b.trade_value, i.atr14, i.trend110 "
               "FROM minute_bars b LEFT JOIN indicators_minute i "
               "ON i.code=b.code AND i.dt=b.dt WHERE b.code=?")
        params: list = [code]
        if before:
            sql += " AND b.dt < ?"
            params.append(before)
        sql += " ORDER BY b.dt DESC LIMIT ?"
        params.append(limit)
        rows = [dict(r) for r in conn.execute(sql, params)]
        if not rows:
            raise HTTPException(404, f"{code}: 분봉 데이터 없음 (수집 실패 또는 장 외)")
        rows.reverse()
        total = conn.execute(
            "SELECT COUNT(*) FROM minute_bars WHERE code=?", (code,)).fetchone()[0]
        return {"code": code, "bars": rows, "total": total}
    finally:
        conn.close()


@app.get("/api/stocks/{code}/investor")
async def investor_flows(code: str, date_from: str | None = None,
                         date_to: str | None = None, limit: int = 60):
    """투자자별 매매동향 (일별 순매수). 조회 시 당일분 온디맨드 수집(투자자+외국인).

    배치·온디맨드 공통 스킵 로직 덕에 이미 최신이면 API 호출 없이 즉시 반환.
    """
    def _collect():
        from ..collector.investor import collect_investor_one
        from ..collector.foreign import collect_foreign_one
        from ..kiwoom.client import KiwoomClient
        client = KiwoomClient()
        wconn = db.connect()
        try:
            collect_investor_one(client, wconn, code)
            collect_foreign_one(client, wconn, code)
        finally:
            wconn.close()
            client.close()
    try:
        await asyncio.to_thread(_collect)
    except Exception:
        pass  # 수집 실패해도 기존 데이터로 응답 (장 외 시간 등)

    conn = _conn()
    try:
        sql = ("SELECT date, close, change_rate, volume, trade_value, "
               "individual, foreign_, institution, fin_invest, insurance, "
               "trust, etc_fin, bank, pension, private_fund "
               "FROM investor_flows WHERE code=?")
        params: list = [code]
        if date_from:
            sql += " AND date >= ?"
            params.append(date_from.replace("-", ""))
        if date_to:
            sql += " AND date <= ?"
            params.append(date_to.replace("-", ""))
        sql += " ORDER BY date DESC LIMIT ?"
        params.append(min(limit, 500))
        rows = [dict(r) for r in conn.execute(sql, params)]
        return {"code": code, "rows": rows}
    finally:
        conn.close()


# ---- 조건검색식 (WebSocket 기반, 조회 전용) ----

@app.get("/api/conditions")
def list_conditions():
    """전체 조건식 목록 + 노출(enabled) 상태 (관리자 패널용)."""
    conn = _conn()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT cond_id, name, enabled FROM conditions "
            "ORDER BY CAST(cond_id AS INTEGER)")]
    finally:
        conn.close()


@app.post("/api/conditions/enable")
def enable_condition(cond_id: str = Body(...), enabled: bool = Body(...)):
    """조건식 노출 on/off (카드 표시 여부)."""
    conn = db.connect()  # 쓰기
    try:
        conn.execute("UPDATE conditions SET enabled=? WHERE cond_id=?",
                     (1 if enabled else 0, cond_id))
        conn.commit()
        return {"cond_id": cond_id, "enabled": enabled}
    finally:
        conn.close()


@app.get("/api/conditions/results")
async def condition_results():
    """노출(enabled) 조건식별 현재 결과 종목 리스트 (WS 스냅샷)."""
    conn = _conn()
    try:
        enabled = [dict(r) for r in conn.execute(
            "SELECT cond_id, name FROM conditions WHERE enabled=1 "
            "ORDER BY CAST(cond_id AS INTEGER)")]
    finally:
        conn.close()
    if not enabled:
        return {"cards": []}

    from ..kiwoom.client import KiwoomClient
    from ..kiwoom.ws import KiwoomWS
    client = KiwoomClient()
    token = client.ensure_token()
    client.close()

    cards = []
    try:
        async with KiwoomWS(token) as ws:
            await ws.condition_list()  # CNSRREQ 전 CNSRLST 필수 (세션 등록)
            for cond in enabled:
                try:
                    stocks = await ws.condition_results(cond["cond_id"])
                except Exception as e:
                    stocks = []
                    cond["error"] = str(e)
                cards.append({"cond_id": cond["cond_id"], "name": cond["name"],
                              "stocks": stocks})
    except Exception as e:
        raise HTTPException(502, f"조건검색 WS 오류: {e}")
    return {"cards": cards}


@app.get("/api/stocks/{code}/info")
async def stock_info(code: str):
    """종목 기본정보 (시총/PER/총주식수/유통주식수). 오늘 스냅샷 없으면 온디맨드 수집."""
    from datetime import date
    today = date.today().strftime("%Y%m%d")

    def _latest():
        conn = _conn()
        try:
            row = conn.execute(
                "SELECT date, per, market_cap, listed_shares, float_shares, "
                "float_rate, pbr, eps, roe, is_final FROM stock_info WHERE code=? "
                "ORDER BY date DESC LIMIT 1", (code,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    row = _latest()
    # 잠정(is_final=0) 행이면 다시 받는다 — 시총·PER 은 현재가 기반이라
    # 장중 첫 조회 값으로 굳으면 하루 종일 옛 가격이 표시된다
    if (row is None or row["date"] != today or row["float_shares"] is None
            or not row["is_final"]):
        # 오늘 데이터가 없거나 잠정이거나 유통주식수 미수집 → 키움 온디맨드
        def _collect():
            from ..collector.fundamentals import collect_info_one
            from ..kiwoom.client import KiwoomClient
            client = KiwoomClient()
            wconn = db.connect()
            try:
                # 오늘 행이 있어도 유통주식수가 비어있으면 다시 받아 채움
                wconn.execute("DELETE FROM stock_info WHERE code=? AND date=? "
                              "AND float_shares IS NULL", (code, today))
                wconn.commit()
                collect_info_one(client, wconn, code)
            finally:
                wconn.close()
                client.close()
        try:
            await asyncio.to_thread(_collect)
            row = _latest() or row
        except Exception:
            pass  # 수집 실패 → 최신 스냅샷으로 응답
    if row is None:
        raise HTTPException(404, "기본정보가 없습니다 (수집 전)")
    return {"code": code, **row}


# ---- 네이버 종목 데이터 (2026-11 개편 대응) ----
# finance.naver.com/item/main.naver 가 stock.naver.com(Npay 증권, JS 렌더링)으로
# 리다이렉트되면서 HTML의 summary_info / cop_analysis 가 사라졌다.
# → 모바일 JSON API(m.stock.naver.com)로 교체. HTML 긁기보다 개편에 강하다.
_NAVER_HDR = {"User-Agent": "Mozilla/5.0",
              "Referer": "https://m.stock.naver.com/"}


def _naver_stock_url(code: str) -> str:
    """사용자에게 보여줄 네이버 원본 링크 (신규 사이트)."""
    return f"https://stock.naver.com/domestic/stock/{code}/price"


async def _naver_finance_json(client, code: str, period: str) -> dict | None:
    """네이버 재무 JSON. period='annual'(연간 4기) | 'quarter'(분기 6기).

    응답: financeInfo{trTitleList(기간), rowList(항목)} + corporationSummary(기업개요).
    ETF·신규상장 등 데이터 없으면 None.
    """
    r = await client.get(
        f"https://m.stock.naver.com/api/stock/{code}/finance/{period}",
        headers=_NAVER_HDR)
    if r.status_code != 200 or not r.text.strip():
        return None
    return r.json()


@app.get("/api/stocks/{code}/summary")
async def stock_summary(code: str):
    """종목 요약 (네이버 기업개요). DB 캐시 7일, 없으면 온디맨드 수집."""
    import re
    from datetime import datetime, timedelta, timezone

    conn = _conn()
    try:
        row = conn.execute(
            "SELECT summary, source, updated_at FROM stock_summaries WHERE code=?",
            (code,)).fetchone()
    except Exception:
        row = None  # 테이블 미생성 (구 DB) → 아래에서 생성
    finally:
        conn.close()

    if row and row["updated_at"]:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(row["updated_at"])
        if age < timedelta(days=7):
            return {"code": code, "summary": row["summary"], "source": row["source"]}

    # 기업개요(WISEfn): 네이버 재무 JSON의 corporationSummary(comment1~N).
    # 비어 있으면 같은 원천인 wisereport 기업현황 페이지(cmp_comment)로 백업.
    import html as _html
    url = _naver_stock_url(code)
    summary = None
    try:
        import httpx
        async with httpx.AsyncClient(timeout=10) as client:
            d = await _naver_finance_json(client, code, "annual")
            cs = (d or {}).get("corporationSummary") or {}
            keys = sorted((k for k in cs if k.startswith("comment") and cs[k]),
                          key=lambda k: int(re.sub(r"\D", "", k) or 0))
            lines = [str(cs[k]) for k in keys]
            if not lines:
                r = await client.get(
                    "https://navercomp.wisereport.co.kr/v2/company/"
                    f"c1010001.aspx?cmp_cd={code}",
                    headers={"User-Agent": "Mozilla/5.0"})
                m = re.search(r'class="cmp_comment"(.*?)</ul>', r.text, re.S)
                if m:
                    lines = [re.sub(r"<[^>]+>", "", li) for li in
                             re.findall(r"<li[^>]*>(.*?)</li>", m.group(1), re.S)]
        lines = [_html.unescape(l).strip() for l in lines]
        summary = "\n".join(l for l in lines if l) or None
    except Exception:
        pass

    if not summary:
        # 수집 실패 시 캐시가 오래됐어도 있으면 반환
        if row and row["summary"]:
            return {"code": code, "summary": row["summary"], "source": row["source"]}
        return {"code": code, "summary": None, "source": url}

    wconn = db.connect()
    try:
        wconn.execute(
            "CREATE TABLE IF NOT EXISTS stock_summaries ("
            "code TEXT PRIMARY KEY, summary TEXT, source TEXT, updated_at TEXT)")
        wconn.execute(
            "INSERT INTO stock_summaries(code,summary,source,updated_at) "
            "VALUES(?,?,?,?) ON CONFLICT(code) DO UPDATE SET "
            "summary=excluded.summary, source=excluded.source, "
            "updated_at=excluded.updated_at",
            (code, summary, url,
             datetime.now(timezone.utc).isoformat()))
        wconn.commit()
    finally:
        wconn.close()
    return {"code": code, "summary": summary, "source": url}


@app.get("/api/stocks/{code}/financials")
async def stock_financials(code: str):
    """재무상태 (HTS 0663 유사 — 네이버 기업실적분석 표). DB 캐시 1일."""
    import json as _json
    import re
    from datetime import datetime, timedelta, timezone

    conn = _conn()
    try:
        row = conn.execute(
            "SELECT data, updated_at FROM stock_financials WHERE code=?",
            (code,)).fetchone()
    except Exception:
        row = None
    finally:
        conn.close()

    if row and row["updated_at"]:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(row["updated_at"])
        if age < timedelta(days=1):
            return {"code": code, **_json.loads(row["data"])}

    url = _naver_stock_url(code)
    parsed = None
    try:
        import httpx
        async with httpx.AsyncClient(timeout=10) as client:
            ann, qtr = await asyncio.gather(
                _naver_finance_json(client, code, "annual"),
                _naver_finance_json(client, code, "quarter"))

        def block(d):
            """(기간제목들, {항목: 값들}, 항목순서). 값은 trTitleList 순서로 정렬.

            주의: columns 딕셔너리 순서는 기간 순서가 아님(예 202512,202612,
            202312,...) → 반드시 trTitleList의 key 순서로 꺼내야 한다.
            """
            fi = (d or {}).get("financeInfo") or {}
            heads = fi.get("trTitleList") or []
            keys = [h.get("key") for h in heads]
            titles = [str(h.get("title") or "").rstrip(".")
                      + ("(E)" if h.get("isConsensus") == "Y" else "")
                      for h in heads]           # 추정치는 (E) → 프론트가 흐리게 표시
            rows, order = {}, []
            for r in fi.get("rowList") or []:
                cols = r.get("columns") or {}
                rows[r.get("title")] = [
                    str((cols.get(k) or {}).get("value") or "") for k in keys]
                order.append(r.get("title"))
            return titles, rows, order

        a_t, a_rows, a_order = block(ann)
        q_t, q_rows, q_order = block(qtr)
        labels = a_order + [l for l in q_order if l not in a_order]
        periods = a_t + q_t
        if periods and labels:
            rows_out = [{"label": l,
                         "values": a_rows.get(l, [""] * len(a_t))
                                   + q_rows.get(l, [""] * len(q_t))}
                        for l in labels]
            parsed = {"periods": periods, "annual_count": len(a_t),
                      "rows": rows_out, "source": url}
    except Exception:
        pass

    if parsed is None:
        if row and row["data"]:
            return {"code": code, **_json.loads(row["data"])}
        return {"code": code, "periods": [], "rows": [], "source": url}

    wconn = db.connect()
    try:
        wconn.execute(
            "CREATE TABLE IF NOT EXISTS stock_financials ("
            "code TEXT PRIMARY KEY, data TEXT, updated_at TEXT)")
        wconn.execute(
            "INSERT INTO stock_financials(code,data,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(code) DO UPDATE SET data=excluded.data, "
            "updated_at=excluded.updated_at",
            (code, _json.dumps(parsed, ensure_ascii=False),
             datetime.now(timezone.utc).isoformat()))
        wconn.commit()
    finally:
        wconn.close()
    return {"code": code, **parsed}


@app.get("/api/stocks/{code}/reports")
async def stock_reports(code: str):
    """최근 1년 증권사 리포트 (네이버 리서치).

    목록은 매번 새로 조회(요청 1회), 리포트별 상세(목표가/의견/PDF)는
    불변 데이터라 DB에 영구 캐시하고 신규 리포트만 상세를 받아온다.
    발행당시 주가는 DB 일봉 종가 사용 (추가 요청 없음).
    """
    import re
    from datetime import date, timedelta

    import httpx

    cutoff = (date.today() - timedelta(days=365)).strftime("%Y-%m-%d")
    ua = {"User-Agent": "Mozilla/5.0"}

    # 1) 리포트 목록 (최근 1년, 최대 3페이지)
    items = []
    try:
        async with httpx.AsyncClient(timeout=10, headers=ua) as client:
            for page in (1, 2, 3):
                r = await client.get(
                    f"https://m.stock.naver.com/api/research/stock/{code}"
                    f"?pageSize=100&page={page}")
                arr = r.json() if r.status_code == 200 else []
                if not isinstance(arr, list) or not arr:
                    break
                items += arr
                if arr[-1].get("writeDate", "") < cutoff:
                    break
    except Exception:
        pass
    items = [it for it in items if it.get("writeDate", "") >= cutoff]
    if not items:
        return {"code": code, "reports": []}

    # 2) 상세 캐시 확인 → 신규만 수집
    wconn = db.connect()
    try:
        wconn.execute(
            "CREATE TABLE IF NOT EXISTS stock_reports ("
            "research_id INTEGER PRIMARY KEY, code TEXT, target_price INTEGER, "
            "opinion TEXT, pdf_url TEXT)")
        cols = {r[1] for r in wconn.execute("PRAGMA table_info(stock_reports)")}
        if "src" not in cols:
            wconn.execute("ALTER TABLE stock_reports ADD COLUMN src TEXT")
        wconn.commit()
        ids = [int(it["researchId"]) for it in items]
        ph = ",".join("?" * len(ids))
        cached = {r["research_id"]: dict(r) for r in wconn.execute(
            f"SELECT * FROM stock_reports WHERE research_id IN ({ph})", ids)}

        # 신규 + 네이버 개편(2026-11) 이후 상세를 못 받아 전부 NULL로 캐시된 행은
        # 다시 받는다. JSON으로 한 번 받은 행(src='json')은 값이 없어도 재조회 안 함.
        def _need(rid):
            c = cached.get(rid)
            if c is None:
                return True
            return (c.get("src") != "json" and c.get("target_price") is None
                    and not c.get("opinion") and not c.get("pdf_url"))
        new_ids = [i for i in ids if _need(i)]
        if new_ids:
            sem = asyncio.Semaphore(8)

            async def fetch_detail(client, rid):
                # 구 company_read.naver 페이지는 개편으로 리다이렉트만 됨 → JSON API
                async with sem:
                    try:
                        r = await client.get(
                            f"https://m.stock.naver.com/api/research/company/{rid}",
                            headers=_NAVER_HDR)
                        if r.status_code != 200 or not r.text.strip():
                            return rid, None, None, None, False
                        rc = (r.json() or {}).get("researchContent") or {}
                    except Exception:
                        return rid, None, None, None, False
                try:
                    tp = int(str(rc.get("goalPrice") or "0").replace(",", "")) or None
                except ValueError:
                    tp = None
                op = (rc.get("opinion") or "").strip() or None
                pdf = rc.get("attachUrl") or None
                return rid, tp, op, pdf, True

            async with httpx.AsyncClient(timeout=10, headers=ua) as client:
                results = await asyncio.gather(
                    *(fetch_detail(client, rid) for rid in new_ids))
            for rid, tp, op, pdf, ok in results:
                if not ok:
                    continue  # 일시 오류는 캐시하지 않고 다음 조회 때 재시도
                wconn.execute(
                    "INSERT OR REPLACE INTO stock_reports"
                    "(research_id,code,target_price,opinion,pdf_url,src) "
                    "VALUES(?,?,?,?,?,'json')", (rid, code, tp, op, pdf))
                cached[rid] = {"research_id": rid, "target_price": tp,
                               "opinion": op, "pdf_url": pdf, "src": "json"}
            wconn.commit()

        # 3) 발행당시 주가 (해당일 또는 직전 거래일 종가)
        out = []
        for it in items:
            rid = int(it["researchId"])
            d8 = it.get("writeDate", "").replace("-", "")
            px = wconn.execute(
                "SELECT close FROM daily_bars WHERE code=? AND date<=? "
                "ORDER BY date DESC LIMIT 1", (code, d8)).fetchone()
            det = cached.get(rid, {})
            out.append({
                "id": rid, "date": it.get("writeDate"),
                "broker": it.get("brokerName"), "title": it.get("title"),
                "summary": it.get("previewContent"),
                "target_price": det.get("target_price"),
                "opinion": det.get("opinion"),
                "price_at": px["close"] if px else None,
                "link": f"https://stock.naver.com/research/company/{rid}",
                "pdf": det.get("pdf_url"),
            })
    finally:
        wconn.close()
    return {"code": code, "reports": out}


@app.get("/api/stocks/{code}/news")
async def stock_news(code: str):
    """최근 1주일 종목 뉴스 (네이버). 실시간성 데이터라 캐시 없이 조회."""
    from datetime import datetime, timedelta

    import httpx

    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y%m%d%H%M")
    out, seen = [], set()
    try:
        async with httpx.AsyncClient(
                timeout=10, headers={"User-Agent": "Mozilla/5.0"}) as client:
            for page in range(1, 11):  # 최대 60×10=600건 (대형주 안전판)
                r = await client.get(
                    f"https://m.stock.naver.com/api/news/stock/{code}"
                    f"?pageSize=60&page={page}")
                groups = r.json() if r.status_code == 200 else []
                if not isinstance(groups, list) or not groups:
                    break
                stop = False
                for g in groups:
                    items = g.get("items") or []
                    if not items:
                        continue
                    it = items[0]  # 그룹 대표 기사
                    dt = str(it.get("datetime", ""))
                    if dt and dt < cutoff:
                        stop = True
                        break
                    aid = it.get("id")
                    if aid in seen:
                        continue
                    seen.add(aid)
                    out.append({
                        "datetime": dt,
                        "title": it.get("titleFull") or it.get("title"),
                        "office": it.get("officeName"),
                        "summary": (it.get("body") or "").strip(),
                        "link": it.get("mobileNewsUrl"),
                        "related": max(0, len(items) - 1),
                    })
                if stop:
                    break
    except Exception:
        pass
    return {"code": code, "news": out}


@app.get("/api/stocks/{code}/aireport")
async def stock_aireport(code: str):
    """AI 투자판단 (요구사항 12: 규칙 기반 신호 + AI에 물어볼 복사용 프롬프트).

    외부 AI API를 쓰지 않고 DB의 수집 데이터로 신호를 계산한다.
    프롬프트는 사용자가 복사해 ChatGPT/Claude 등에 붙여넣는 용도.
    """
    import json as _json

    conn = _conn()
    try:
        name_row = conn.execute(
            "SELECT name FROM stocks WHERE code=?", (code,)).fetchone()
        name = name_row["name"] if name_row else code

        bars = [dict(r) for r in conn.execute(
            "SELECT b.date, b.open, b.high, b.low, b.close, b.trade_value, "
            "i.atr14, i.trend110 FROM daily_bars b "
            "LEFT JOIN indicators_daily i ON i.code=b.code AND i.date=b.date "
            "WHERE b.code=? ORDER BY b.date DESC LIMIT 260", (code,))][::-1]

        flows = [dict(r) for r in conn.execute(
            "SELECT date, individual, foreign_, institution FROM investor_flows "
            "WHERE code=? ORDER BY date DESC LIMIT 20", (code,))]

        info = conn.execute(
            "SELECT date, per, pbr, roe, market_cap FROM stock_info WHERE code=? "
            "ORDER BY date DESC LIMIT 1", (code,)).fetchone()

        try:
            tps = [r["target_price"] for r in conn.execute(
                "SELECT target_price FROM stock_reports WHERE code=? "
                "AND target_price IS NOT NULL", (code,))]
        except Exception:
            tps = []

        try:
            fin_row = conn.execute(
                "SELECT data FROM stock_financials WHERE code=?",
                (code,)).fetchone()
            fin = _json.loads(fin_row["data"]) if fin_row else None
        except Exception:
            fin = None
    finally:
        conn.close()

    if len(bars) < 30:
        raise HTTPException(404, "일봉 데이터가 부족합니다")

    def ma(n, offset=0):
        seg = bars[len(bars) - n - offset:len(bars) - offset]
        return sum(b["close"] for b in seg) / len(seg) if len(seg) == n else None

    cur = bars[-1]["close"]
    signals = []  # (label, verdict[1=긍정,-1=부정,0=중립], detail)

    # 1) 전체추세 (110봉 판정 지속일)
    t = bars[-1]["trend110"]
    if t is not None:
        run = 0
        for b in reversed(bars):
            if b["trend110"] == t:
                run += 1
            else:
                break
        run_txt = f"{run}일 이상" if run >= len(bars) else f"{run}일째"
        signals.append(("전체추세", 1 if t > 0 else -1,
                        f"{'상승' if t > 0 else '하락'}추세 {run_txt} 지속"))

    # 2) 이평 배열
    m5, m20, m60 = ma(5), ma(20), ma(60)
    if m5 and m20 and m60:
        if cur > m5 > m20 > m60:
            signals.append(("이평 배열", 1, "정배열 (주가>5>20>60일선)"))
        elif cur < m5 < m20 < m60:
            signals.append(("이평 배열", -1, "역배열 (주가<5<20<60일선)"))
        else:
            above = sum(1 for m in (m5, m20, m60) if cur > m)
            signals.append(("이평 배열", 0, f"혼조 (3개 이평선 중 {above}개 위)"))

    # 3) 수익률
    for n, lbl in ((20, "최근 1개월"), (60, "최근 3개월")):
        if len(bars) > n:
            chg = (cur - bars[-1 - n]["close"]) / bars[-1 - n]["close"] * 100
            signals.append((f"{lbl} 수익률", 1 if chg > 0 else -1 if chg < 0 else 0,
                            f"{chg:+.1f}%"))

    # 4) 52주 고저 대비 위치
    year = bars[-250:] if len(bars) >= 250 else bars
    hi = max(b["high"] for b in year); lo = min(b["low"] for b in year)
    pos = (cur - lo) / (hi - lo) * 100 if hi > lo else 50
    signals.append(("52주 밴드 위치", 1 if pos >= 70 else -1 if pos <= 30 else 0,
                    f"고점 {hi:,} / 저점 {lo:,} 사이 {pos:.0f}% 지점"))

    # 5) ATR14 변동성 방향 (+ ATR하락·주가안정 반등 관찰 패턴)
    atrs = [b["atr14"] for b in bars if b["atr14"] is not None]
    if len(atrs) >= 20:
        a_now, a_prev = atrs[-1], atrs[-20]
        vol_dir = "축소" if a_now < a_prev else "확대"
        signals.append(("변동성(ATR14)", 0,
                        f"20일 전 대비 {vol_dir} ({a_prev:,.0f}→{a_now:,.0f})"))
        # 반등 관찰 패턴: ATR 하락 + 주가가 저점권(밴드 30% 이하)에서 최근 10일 횡보
        if a_now < a_prev and pos <= 35 and len(bars) > 10:
            recent = [b["close"] for b in bars[-10:]]
            band = (max(recent) - min(recent)) / cur * 100
            if band < 7:
                signals.append(("반등 관찰 패턴", 1,
                                "ATR 하락 + 저점권 횡보 → 변동성 수축 후 반등 후보 (과거 관찰 패턴)"))

    # 6) 거래대금 추이
    if len(bars) >= 20:
        v5 = sum(b["trade_value"] for b in bars[-5:]) / 5
        v20 = sum(b["trade_value"] for b in bars[-20:]) / 20
        if v20:
            r = v5 / v20
            signals.append(("거래대금", 1 if r > 1.3 else -1 if r < 0.7 else 0,
                            f"최근 5일 평균이 20일 평균의 {r * 100:.0f}%"))

    # 7) 수급 (외국인/기관 순매수)
    if flows:
        f5 = sum((f["foreign_"] or 0) for f in flows[:5])
        i5 = sum((f["institution"] or 0) for f in flows[:5])
        v = 1 if (f5 > 0 and i5 > 0) else -1 if (f5 < 0 and i5 < 0) else 0
        signals.append(("수급(5일)", v,
                        f"외국인 {f5:+,} / 기관 {i5:+,}"))

    # 8) 목표가 컨센서스
    if tps:
        avg_tp = sum(tps) / len(tps)
        gap = (avg_tp - cur) / cur * 100
        signals.append(("목표가 괴리", 1 if gap > 15 else -1 if gap < 0 else 0,
                        f"리포트 {len(tps)}건 평균 {avg_tp:,.0f}원, 현재가 대비 {gap:+.1f}%"))

    # 9) 재무 방향 (연간 매출/영업이익 YoY)
    fin_lines = []
    if fin and fin.get("rows"):
        an = fin.get("annual_count", 4)
        periods = fin["periods"][:an]
        for row in fin["rows"]:
            if row["label"] in ("매출액", "영업이익", "당기순이익"):
                vals = row["values"][:an]
                fin_lines.append(f"{row['label']}: " + " → ".join(
                    f"{p} {v}" for p, v in zip(periods, vals) if v))
                nums = []
                for v in vals:
                    try:
                        nums.append(float(v.replace(",", "")))
                    except (ValueError, AttributeError):
                        nums.append(None)
                # 확정 실적 마지막 2개 비교 (추정치 제외)
                solid = [x for x, p in zip(nums, periods) if x is not None
                         and "(E)" not in p]
                if row["label"] == "영업이익" and len(solid) >= 2:
                    up = solid[-1] > solid[-2]
                    signals.append(("영업이익 방향", 1 if up else -1,
                                    f"직전 연간 대비 {'증가' if up else '감소'} "
                                    f"({solid[-2]:,.0f} → {solid[-1]:,.0f}억)"))

    score = sum(v for _, v, _ in signals)
    pos_n = sum(1 for _, v, _ in signals if v > 0)
    neg_n = sum(1 for _, v, _ in signals if v < 0)
    overall = ("긍정 우세" if score >= 2 else "부정 우세" if score <= -2 else "중립")

    # ---- AI에 물어볼 복사용 프롬프트 ----
    sig_txt = "\n".join(
        f"- {l}: {d} [{'긍정' if v > 0 else '부정' if v < 0 else '중립'}]"
        for l, v, d in signals)
    info_txt = ""
    if info:
        info_txt = (f"- PER {info['per']}, PBR {info['pbr']}, ROE {info['roe']}%, "
                    f"시가총액 {info['market_cap']:,}억원 (기준 {info['date']})")
    fin_txt = "\n".join(f"- {l}" for l in fin_lines) or "- (재무 데이터 없음)"
    prompt = f"""당신은 냉정한 주식 애널리스트입니다. 아래 데이터를 근거로 {name}({code})의 투자 매력도를 분석해 주세요.

[기본 정보]
{info_txt or '- (기본정보 없음)'}
- 현재가 {cur:,}원 / 52주 고점 {hi:,} / 저점 {lo:,} (밴드 내 {pos:.0f}% 위치)

[기술적 신호 (자동 계산)]
{sig_txt}

[연간 실적]
{fin_txt}

[요청]
1. 위 데이터에서 읽히는 강점 3가지와 약점(리스크) 3가지
2. 기술적 위치(추세·변동성·수급)에 대한 해석
3. 밸류에이션·실적 방향 평가
4. 종합 투자판단: 매수/중립/매도 중 하나와 그 근거, 유효한 손절 기준
5. 이 판단이 틀릴 수 있는 시나리오 1가지

주의: 이 데이터는 {bars[-1]['date']} 기준이며, 최신 뉴스·공시는 반영되지 않았으니 필요하면 별도로 확인하라고 안내해 주세요."""

    return {"code": code, "name": name, "date": bars[-1]["date"],
            "overall": overall, "score": score,
            "positive": pos_n, "negative": neg_n,
            "signals": [{"label": l, "verdict": v, "detail": d}
                        for l, v, d in signals],
            "prompt": prompt}


# ==================== 시장분석 (market) ====================
# 종목분석과 코드 분리: 아래 엔드포인트는 시장 전체 집계 전용.
# 실제 종목(거래소/코스닥)만 대상, ETF 제외.

def _latest_complete_date(conn, table: str, min_frac: float = 0.6) -> str:
    """활성종목의 min_frac 이상이 수집된 가장 최근 날짜.

    백그라운드 수집이 덜 끝난 '부분적인 오늘'을 건너뛰고, 전종목이 채워진
    완전한 날짜를 시장 집계(거래대금/순위/섹터)에 쓴다. 없으면 MAX(date).
    """
    active = conn.execute(
        "SELECT COUNT(*) FROM stocks WHERE COALESCE(is_suspended,0)=0"
    ).fetchone()[0]
    need = int(active * min_frac)
    row = conn.execute(
        f"SELECT date FROM {table} GROUP BY date HAVING COUNT(*)>=? "
        "ORDER BY date DESC LIMIT 1", (need,)).fetchone()
    if row:
        return row[0]
    return conn.execute(f"SELECT MAX(date) FROM {table}").fetchone()[0]


def _latest_trade_date(conn) -> str:
    # 일봉은 다종목 bulk로 빠르게 전종목 채워지지만, 혹시 수집 중이면 완전한 날 사용
    return _latest_complete_date(conn, "daily_bars")


@app.get("/api/market/overview")
async def market_overview():
    """상단 지수 등락 + 0780식 투자자 매매종합 (네이버, 항상 실시간).
    개인/외국인/기관 × 코스피/코스닥/선물. 콜/풋 옵션은 네이버 미제공."""
    import httpx

    ua = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
    out = {"indices": [], "flows": [], "bizdate": None}

    def _num(s):
        try:
            return float(str(s).replace(",", "").replace("+", ""))
        except (ValueError, AttributeError):
            return None

    try:
        async with httpx.AsyncClient(timeout=10, headers=ua) as client:
            for code, label in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
                r = await client.get(f"https://m.stock.naver.com/api/index/{code}/basic")
                if r.status_code == 200 and r.text.strip():
                    d = r.json()
                    out["indices"].append({
                        "label": label,
                        "close": d.get("closePrice"),
                        "change": d.get("compareToPreviousClosePrice"),
                        "rate": d.get("fluctuationsRatio"),
                        "dir": (d.get("compareToPreviousPrice") or {}).get("name"),
                    })
            for code, label in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥"),
                                ("FUT", "선물")):
                r = await client.get(f"https://m.stock.naver.com/api/index/{code}/trend")
                if r.status_code == 200 and r.text.strip():
                    d = r.json()
                    out["bizdate"] = d.get("bizdate")
                    out["flows"].append({
                        "label": label,
                        "individual": _num(d.get("personalValue")),
                        "foreign": _num(d.get("foreignValue")),
                        "institution": _num(d.get("institutionalValue")),
                    })
    except Exception as e:
        raise HTTPException(502, f"네이버 시장데이터 오류: {e}")
    return out


@app.get("/api/market/tradevalue")
def market_tradevalue():
    """거래대금 상위: 당일 15 + 최근 5거래일 누적 15 (섹터 포함, ETF 제외)."""
    conn = _conn()
    try:
        d = _latest_trade_date(conn)
        # 5거래일 범위
        dates = [r[0] for r in conn.execute(
            "SELECT DISTINCT date FROM daily_bars ORDER BY date DESC LIMIT 5")]
        d5 = dates[-1] if dates else d

        def rows(sql, params):
            return [{"code": r["code"], "name": r["name"], "market": r["market"],
                     "sector": r["sector"], "trade_value": r["tv"],
                     "close": r["close"], "rate": r["rate"]}
                    for r in conn.execute(sql, params)]

        today = rows(
            "SELECT b.code, s.name, s.market, "
            "COALESCE(NULLIF(s.sector,''),'기타') sector, b.trade_value tv, "
            "b.close, "
            "ROUND((b.close - pb.close)*100.0/pb.close, 2) rate "
            "FROM daily_bars b JOIN stocks s ON s.code=b.code "
            "LEFT JOIN daily_bars pb ON pb.code=b.code AND pb.date=("
            "  SELECT MAX(date) FROM daily_bars WHERE code=b.code AND date<b.date) "
            "WHERE b.date=? AND s.type IN ('거래소','코스닥') "
            "AND COALESCE(s.is_suspended,0)=0 "
            "ORDER BY b.trade_value DESC LIMIT 15", (d,))

        cum = rows(
            "SELECT b.code, s.name, s.market, "
            "COALESCE(NULLIF(s.sector,''),'기타') sector, "
            "SUM(b.trade_value) tv, MAX(b.close) close, NULL rate "
            "FROM daily_bars b JOIN stocks s ON s.code=b.code "
            "WHERE b.date>=? AND b.date<=? AND s.type IN ('거래소','코스닥') "
            "AND COALESCE(s.is_suspended,0)=0 "
            "GROUP BY b.code, s.name, s.market, sector "
            "ORDER BY tv DESC LIMIT 15", (d5, d))
        return {"date": d, "date_from": d5, "today": today, "cum5": cum}
    finally:
        conn.close()


_INV_COL = {"individual": "individual", "foreign": "foreign_",
            "institution": "institution"}
_INV_LABEL = {"individual": "개인", "foreign": "외국인", "institution": "기관"}


@app.get("/api/market/investor-rank")
def market_investor_rank(limit: int = 10):
    """투자자(개인/외국인/기관) × 시장(코스피/코스닥) × 방향(순매수/도) 상위."""
    conn = _conn()
    try:
        d = _latest_complete_date(conn, "investor_flows")
        result = {"date": d, "markets": {}}
        for market in ("KOSPI", "KOSDAQ"):
            block = {}
            for inv, col in _INV_COL.items():
                buy = [{"code": r["code"], "name": r["name"], "value": r["v"]}
                       for r in conn.execute(
                    f"SELECT f.code, s.name, f.{col} v FROM investor_flows f "
                    "JOIN stocks s ON s.code=f.code "
                    "WHERE f.date=? AND s.market=? AND s.type IN ('거래소','코스닥') "
                    f"AND f.{col} IS NOT NULL AND f.{col}>0 "
                    f"ORDER BY f.{col} DESC LIMIT ?", (d, market, limit))]
                sell = [{"code": r["code"], "name": r["name"], "value": r["v"]}
                        for r in conn.execute(
                    f"SELECT f.code, s.name, f.{col} v FROM investor_flows f "
                    "JOIN stocks s ON s.code=f.code "
                    "WHERE f.date=? AND s.market=? AND s.type IN ('거래소','코스닥') "
                    f"AND f.{col} IS NOT NULL AND f.{col}<0 "
                    f"ORDER BY f.{col} ASC LIMIT ?", (d, market, limit))]
                block[inv] = {"label": _INV_LABEL[inv], "buy": buy, "sell": sell}
            result["markets"][market] = block
        return result
    finally:
        conn.close()


@app.get("/api/market/sector-flow")
def market_sector_flow():
    """당일 섹터별 매수세 강도 (외국인+기관 순매수 합, 상위/하위)."""
    conn = _conn()
    try:
        d = _latest_complete_date(conn, "investor_flows")
        rows = [{"sector": r["sector"], "value": r["v"], "count": r["n"]}
                for r in conn.execute(
            "SELECT COALESCE(NULLIF(s.sector,''),'기타') sector, "
            "SUM(COALESCE(f.foreign_,0)+COALESCE(f.institution,0)) v, "
            "COUNT(*) n FROM investor_flows f JOIN stocks s ON s.code=f.code "
            "WHERE f.date=? AND s.type IN ('거래소','코스닥') AND COALESCE(s.sector,'')<>'' "
            "GROUP BY sector "
            "ORDER BY v DESC", (d,))]
        return {"date": d, "sectors": rows}
    finally:
        conn.close()


# 섹터 순위 추적용 지표 레지스트리.
# 지표를 바꾸거나 추가하려면 여기만 고치면 된다(화면은 label/unit만 받아 그린다).
# sql: (?, ?) = (시작일, 종료일) → 컬럼 date, sector, v 를 돌려줘야 함. v 큰 순 = 1위.
_SECTOR_METRICS = {
    "fi_net": {
        "label": "외국인+기관 순매수 합",
        "unit": "억원", "scale": 1 / 100,   # investor_flows 금액 단위 = 백만원
        "sql": (
            "SELECT f.date, COALESCE(NULLIF(s.sector,''),'기타') sector, "
            "SUM(COALESCE(f.foreign_,0)+COALESCE(f.institution,0)) v "
            "FROM investor_flows f JOIN stocks s ON s.code=f.code "
            "WHERE f.date>=? AND f.date<=? AND s.type IN ('거래소','코스닥') AND COALESCE(s.sector,'')<>'' "
            "GROUP BY f.date, sector "),
    },
}
_SECTOR_METRIC_DEFAULT = "fi_net"


@app.get("/api/market/sector-rank-history")
def market_sector_rank_history(days: int = 40, metric: str = _SECTOR_METRIC_DEFAULT):
    """섹터별 매수세 순위의 일별 추이 (기본 최근 40거래일 ≒ 2개월)."""
    m = _SECTOR_METRICS.get(metric)
    if not m:
        raise HTTPException(400, f"알 수 없는 지표: {metric}")
    days = max(5, min(days, 250))
    conn = _conn()
    try:
        end = _latest_complete_date(conn, "investor_flows")
        dates = [r[0] for r in conn.execute(
            "SELECT DISTINCT date FROM investor_flows WHERE date<=? "
            "ORDER BY date DESC LIMIT ?", (end, days))][::-1]
        if not dates:
            return {"metric": metric, "label": m["label"], "unit": m["unit"],
                    "dates": [], "sectors": []}
        by_date: dict[str, list] = {d: [] for d in dates}
        for r in conn.execute(m["sql"], (dates[0], dates[-1])):
            if r["date"] in by_date:
                by_date[r["date"]].append((r["sector"], r["v"] or 0))
        names = sorted({s for rows in by_date.values() for s, _ in rows})
        idx = {d: i for i, d in enumerate(dates)}
        series = {s: {"sector": s, "ranks": [None] * len(dates),
                      "values": [None] * len(dates)} for s in names}
        for d, rows in by_date.items():
            rows.sort(key=lambda x: x[1], reverse=True)
            for rank, (s, v) in enumerate(rows, 1):
                series[s]["ranks"][idx[d]] = rank
                series[s]["values"][idx[d]] = round(v * m["scale"], 1)
        # 최신일 순위 순으로 정렬 (최신일에 없는 섹터는 뒤로)
        out = sorted(series.values(),
                     key=lambda x: x["ranks"][-1] if x["ranks"][-1] else 999)
        return {"metric": metric, "label": m["label"], "unit": m["unit"],
                "dates": dates, "sectors": out}
    finally:
        conn.close()


# ==================== 로그인 / 세션 인증 ====================

@app.post("/api/login")
async def api_login(request: Request,
                    username: str = Body(...), password: str = Body(...)):
    user = auth.authenticate(username, password)
    if not user:
        raise HTTPException(401, "아이디 또는 비밀번호가 올바르지 않습니다.")
    request.session["user"] = user
    return {"ok": True, "user": user}


@app.post("/api/logout")
async def api_logout(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/api/me")
async def api_me(request: Request):
    user = _current_user(request)
    if not user:
        raise HTTPException(401, "login required")
    return {"user": user}


@app.middleware("http")
async def auth_and_cache(request: Request, call_next):
    """① 로그인 안 하면 아무 페이지·API도 못 봄 ② 정적파일 no-cache."""
    path = request.url.path
    public = (path in _PUBLIC_PATHS or path.startswith("/static"))
    if not public and not _current_user(request):
        if path.startswith("/api"):
            return JSONResponse({"detail": "login required"}, status_code=401)
        return RedirectResponse("/login")   # 페이지는 로그인으로

    response = await call_next(request)
    if path.startswith("/static") or path in ("/", "/login", "/market", "/status"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# 세션 미들웨어는 가장 바깥(마지막 add)에서 감싸야 request.session 이 위 미들웨어에서도 보임
app.add_middleware(SessionMiddleware, secret_key=auth.get_secret_key(),
                   max_age=60 * 60 * 24 * 14, same_site="lax")


# ---- 정적 프론트엔드 (frontend/ 디렉터리가 있으면 서빙) ----
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

    @app.get("/login")
    def login_page():
        return FileResponse(FRONTEND_DIR / "login.html")

    @app.get("/")
    def index(request: Request):
        # 로그인 안 했으면 로그인 페이지로 (메인=로그인)
        if not _current_user(request):
            return RedirectResponse("/login")
        return FileResponse(FRONTEND_DIR / "index.html")

    @app.get("/market")
    def market():
        return FileResponse(FRONTEND_DIR / "market.html")

    @app.get("/status")
    def status_page():
        return FileResponse(FRONTEND_DIR / "status.html")
