"""FastAPI 웹서버 (읽기 전용 — 쓰기는 collector 담당).

실행: uvicorn backend.web.app:app --reload
"""
import asyncio

import contextlib
import json
import re
import sqlite3
import time
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import (FileResponse, JSONResponse, RedirectResponse,
                               StreamingResponse)
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .. import db, settings
from . import auth
from .realtime import hub


def _ensure_actions():
    """행동 규칙 표 + 처음 예시 규칙 (backend/web/actions.py)."""
    from .actions import ensure
    conn = db.connect()
    try:
        ensure(conn)
    finally:
        conn.close()


@contextlib.asynccontextmanager
async def _lifespan(_app: FastAPI):
    # 스키마 보강(새 테이블·컬럼). initdb 를 안 돌린 서버에서도 새 API가 동작하게.
    await asyncio.to_thread(db.init_db)
    await asyncio.to_thread(_ensure_actions)
    # 실시간 시세 WS는 서버 수명과 함께 유지된다 (구독 종목은 조회 시 등록)
    await hub.start()
    try:
        yield
    finally:
        await hub.stop()


app = FastAPI(title="TRP Labs", lifespan=_lifespan)

# 장부 API (backend/web/ledger.py) — 인증 게이트는 아래 미들웨어가 /api 전체에 건다
from .ledger import router as ledger_router  # noqa: E402
app.include_router(ledger_router)
# 주도섹터 API (backend/web/sector.py, 명세서 v1.5)
from .sector import router as sector_router  # noqa: E402
app.include_router(sector_router)
# MCP (claude.ai 커넥터, backend/web/mcp.py) — /mcp/<개인 토큰> 은 로그인 대신 토큰으로 막는다
from .mcp import router as mcp_router  # noqa: E402
app.include_router(mcp_router)
# 장부 생성(스터디, 형식 3) — /api/stocks/{code}/study (backend/web/study.py)
from .study import router as study_router  # noqa: E402
app.include_router(study_router)
# 기업정보 (종목별 기본 정보 7섹션) — /api/stocks/{code}/profiles (backend/web/profile.py)
from .profile import router as profile_router  # noqa: E402
app.include_router(profile_router)
from .card import router as card_router  # noqa: E402
app.include_router(card_router)
from .daily import router as daily_router, card_state as daily_card_state  # noqa: E402  매일 점검 결과 보기
app.include_router(daily_router)
from .turtle_view import router as turtle_router  # noqa: E402  터틀 분석(종목찾기 > 키움 조건식)
app.include_router(turtle_router)
from .signals import router as signals_router  # noqa: E402
app.include_router(signals_router)
from .classify import router as classify_router  # noqa: E402
app.include_router(classify_router)
from .levels import router as levels_router  # noqa: E402
app.include_router(levels_router)
from .plan import router as plan_router  # noqa: E402
app.include_router(plan_router)
from .market_brief import router as market_brief_router  # noqa: E402  아침 시황
app.include_router(market_brief_router)
from .market_close import router as market_close_router  # noqa: E402  마감 점검
app.include_router(market_close_router)
from .actions import router as actions_router  # noqa: E402  행동 규칙
app.include_router(actions_router)
from .touches import router as touches_router  # noqa: E402
app.include_router(touches_router)

FRONTEND_DIR = settings.ROOT_DIR / "frontend"

# 시드 계정 준비 (없을 때만 생성)
auth.seed_users()

# 인증 없이 접근 허용하는 경로 (로그인 페이지·정적자원·로그인 API)
_PUBLIC_PATHS = {"/login", "/api/login", "/api/me", "/api/logout",
                 "/favicon.ico"}


def _current_user(request: Request):
    """세션 사용자(DB 대조). 지워졌거나 비밀번호가 바뀐 계정이면 세션을 비운다."""
    user = auth.session_user(request.session.get("user"))
    if user is None and request.session.get("user"):
        request.session.clear()
    return user


def _client_ip(request: Request) -> str:
    """Caddy(리버스 프록시) 뒤라 실제 IP 는 X-Forwarded-For 에 있다. 로컬 프록시일 때만 믿는다."""
    host = request.client.host if request.client else ""
    if host in ("127.0.0.1", "::1"):
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return host


def _conn():
    return db.connect(readonly=True)


@app.get("/api/health")
def health():
    return {"ok": True, "db": settings.DB_PATH.exists()}


def _require_admin(request: Request) -> None:
    if (_current_user(request) or {}).get("role") != "admin":
        raise HTTPException(403, "관리자만 볼 수 있습니다.")


# 저녁 배치 단계 (run_evening_batch.sh 순서) — collect_progress.job 이름
EVENING_STEPS = [("master", "종목마스터"), ("conditions", "조건검색식"), ("daily", "일봉·주봉·월봉"),
                 ("index", "지수(코스피·코스닥)"), ("index_flow", "시장 수급(코스피·코스닥)"), ("disclosures", "공시"), ("reports", "증권사 리포트"), ("consensus", "컨센서스"),
                 ("investor", "투자자별 매매동향"), ("short", "공매도"), ("info", "기본정보"),
                 ("plan_realign", "카드 계획 선 다시 맞춤")]
# 주도섹터(sector)는 2026-12-19 저녁 배치에서 뺌 (주도섹터 안 씀). 배치 스크립트도 지움 — 계산 로직(web/sector.py)·
# cli sector-batch / investor-gross-batch 명령·화면은 남겨 둠(다시 쓰면 deploy/run_*_batch 스크립트를 새로 만들어 저녁 배치에 넣기)
BATCH_HOUR, BATCH_MIN = 20, 5   # deploy/systemd/trp-batch.timer 와 같게 유지


def _next_batch_run() -> str:
    """다음 저녁 배치 예정 시각(평일 20:05 KST). 휴장일은 배치가 돌고 바로 끝난다."""
    from datetime import datetime, timedelta
    from ..collector.session import KST
    t = datetime.now(KST)
    cand = t.replace(hour=BATCH_HOUR, minute=BATCH_MIN, second=0, microsecond=0)
    if cand <= t:
        cand += timedelta(days=1)
    while cand.weekday() >= 5:
        cand += timedelta(days=1)
    return cand.isoformat()


# ---- 설정 > [다시 받기]: 저녁 배치의 한 단계를 웹에서 다시 실행 ----
# 저녁 배치와 같은 스크립트(deploy/run_*_batch.sh|.ps1)를 백그라운드로 띄운다 → 잠금·로그·진행 기록이 똑같다.
# 키움 배치는 잠금 하나(kiwoom_batch)라 저녁 배치가 도는 중이면 "이미 실행 중"으로 끝난다(결과에 표시).
# 웹서버가 재시작(trp-update)되면 그 안에서 띄운 실행도 함께 멈춘다.
RERUN_SCRIPTS = {"master": "master", "conditions": "conditions", "daily": "daily", "index": "index", "index_flow": "index_flow",
                 "disclosures": "disclosures", "reports": "reports", "consensus": "consensus",
                 "investor": "investor", "short": "short", "info": "info", "plan_realign": "plan_realign"}
_reruns: dict[str, dict] = {}   # job → {proc, by, started_at, out, rc, finished_at, tail}
# 단계별 배치 잠금 (backend/collector/cli.py 의 batch_lock 이름). 키움 배치는 하나를 같이 쓴다.
STEP_LOCK = {"master": "kiwoom_batch", "conditions": "kiwoom_batch", "daily": "kiwoom_batch",
             "investor": "kiwoom_batch", "short": "kiwoom_batch", "info": "kiwoom_batch", "index_flow": "kiwoom_batch",
             "disclosures": "disclosures_batch", "reports": "reports_batch", "index": "index_batch",
             "consensus": "consensus_batch", "plan_realign": "plan_realign_batch"}


def _lock_busy(name: str) -> bool:
    """그 배치 잠금을 지금 누가 쥐고 있나 = 실제로 돌고 있나. 잠깐 잡아 보고 바로 놓는다.
    (배치가 죽으면 OS 가 잠금을 풀어 주므로, 'running' 기록이 남아 있어도 잠금이 비어 있으면 멈춘 것)"""
    import os
    path = settings.DB_PATH.parent / f"{name}.lock"
    if not path.exists():
        return False
    try:
        f = open(path, "a+")
    except OSError:
        return False
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        f.close()


def _rerun_state(job: str) -> dict | None:
    r = _reruns.get(job)
    if not r:
        return None
    if r.get("rc") is None and r["proc"].poll() is not None:
        from datetime import datetime, timezone
        r["rc"] = r["proc"].returncode
        r["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            lines = [ln.strip() for ln in r["out"].read_text(encoding="utf-8", errors="replace").splitlines()
                     if ln.strip() and not ln.startswith("=====")]
            r["tail"] = lines[-1][:300] if lines else ""
        except OSError:
            r["tail"] = ""
    return {"running": r.get("rc") is None, "by": r["by"], "started_at": r["started_at"],
            "rc": r.get("rc"), "finished_at": r.get("finished_at"), "tail": r.get("tail", "")}


@app.post("/api/settings/rerun/{job}")
def settings_rerun(job: str, request: Request):
    """저녁 배치의 한 단계를 지금 다시 실행 (관리자). 끝나면 배치 현황에 결과가 보인다."""
    import os
    import subprocess
    from datetime import datetime, timezone
    _require_admin(request)
    if job not in RERUN_SCRIPTS:
        raise HTTPException(400, "없는 단계입니다")
    st = _rerun_state(job)
    if st and st["running"]:
        raise HTTPException(409, "이미 다시 받는 중입니다")
    name = RERUN_SCRIPTS[job]
    deploy = settings.ROOT_DIR / "deploy"
    if os.name == "nt":
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-File", str(deploy / f"run_{name}_batch.ps1")]
    else:
        cmd = ["bash", str(deploy / f"run_{name}_batch.sh")]
    logs = settings.ROOT_DIR / "logs"
    logs.mkdir(exist_ok=True)
    out = logs / f"rerun_{job}.out"     # 마지막 줄을 결과로 보여 주려고 (자세한 로그는 각 배치 로그)
    with open(out, "w", encoding="utf-8") as f:
        kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" \
            else {"start_new_session": True}
        proc = subprocess.Popen(cmd, cwd=str(settings.ROOT_DIR), stdout=f, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, **kw)
    _reruns[job] = {"proc": proc, "out": out, "rc": None,
                    "by": (_current_user(request) or {}).get("username"),
                    "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    return {"started": True, "job": job}


@app.get("/api/settings/status")
def settings_status(request: Request):
    """설정 > 배치 현황: 저녁 배치 단계별 마지막 실행 + 데이터 적재량 (관리자)."""
    _require_admin(request)
    conn = _conn()
    try:
        prog = {r["job"]: dict(r) for r in conn.execute(
            "SELECT job, phase, done, total, message, updated_at FROM collect_progress")}
        steps = [{"job": j, "name": n, **(prog.get(j) or {"phase": "idle"}), "rerun": _rerun_state(j)}
                 for j, n in EVENING_STEPS]
        # '진행 중' 기록이 남았는데 잠금이 비어 있으면 = 중간에 멈춘 것(오류·강제 종료·재시작) → stale
        for st in steps:
            if st["phase"] == "running" and not (st["rerun"] or {}).get("running") \
                    and not _lock_busy(STEP_LOCK.get(st["job"], "")):
                st["phase"] = "stale"
        base = _missing_base(conn)
        for st in steps:                     # 누락 칸 (2026-12-26 — 예전 '누락 점검' 칸을 합침)
            st["missing"] = _missing_count(conn, st["job"], base) if base else None
            st["missing_note"] = MISSING_NOTE.get(st["job"], "")
        return {"steps": steps, "missing_base": base,
                "next_run": _next_batch_run(),
                "final_through": db.meta_get(conn, "daily_final_through")}
    finally:
        conn.close()


# ---- 설정 > 배치 현황: 실패·오류 배지를 누르면 그 단계 로그의 마지막 실행분에서 실패 줄만 (2026-12-26) ----
# 로그 = deploy/run_<단계>_batch.sh|.ps1 가 남기는 logs/<이름>_YYYYMMDD.log (저녁 배치·다시 받기 모두 같은 파일).
STEP_LOG = {j: f"{j}_batch" for j in RERUN_SCRIPTS} | {"plan_realign": "plan_realign"}
_FAIL_RE = re.compile(r"실패|오류|에러|error|exception|traceback|refused|timeout|거부", re.I)
_SUMMARY_RE = re.compile(r"완료 —|실패 0\b|=====")


@app.get("/api/settings/step-log")
def settings_step_log(request: Request, job: str):
    """그 단계 최근 로그 파일의 마지막 실행분('===== … 시작' 뒤)에서 실패·오류 줄(최대 50, 종목코드면 이름도).
    실패 줄이 없으면 마지막 20줄."""
    _require_admin(request)
    if job not in STEP_LOG:
        raise HTTPException(400, "없는 단계")
    return step_log(job)


def step_log(job: str) -> dict:
    """settings_step_log 본체 — 텔레그램 배치 알림(notify.batch_text)도 씀."""
    logs = Path(__file__).resolve().parents[2] / "logs"
    files = sorted(logs.glob(f"{STEP_LOG[job]}_[0-9]*.log"))
    if not files:
        return {"file": None, "lines": [], "tail": False, "started": None}
    f = files[-1]
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max((i for i, ln in enumerate(lines) if ln.startswith("=====") and "시작" in ln), default=0)
    run = lines[start:]
    fails = [ln for ln in run if _FAIL_RE.search(ln) and not _SUMMARY_RE.search(ln)]
    tail = not fails
    pick = (run[-20:] if tail else fails[:50])
    conn = _conn()
    try:
        codes = {c for ln in pick for c in re.findall(r"\b([0-9][0-9A-Z]{5})\b", ln)}
        names = {r["code"]: r["name"] for r in conn.execute(
            f"SELECT code, name FROM stocks WHERE code IN ({','.join('?' * len(codes))})", list(codes))} if codes else {}
    finally:
        conn.close()
    out = []
    for ln in pick:
        cs = [c for c in re.findall(r"\b([0-9][0-9A-Z]{5})\b", ln) if c in names]
        out.append({"text": ln, "name": names[cs[0]] if cs else None, "code": cs[0] if cs else None})
    return {"file": f"logs/{f.name}", "started": lines[start] if lines else None, "lines": out, "tail": tail,
            "more": max(0, len(fails) - 50)}


# 누락 점검 (2026-12-26, 배치 현황 표의 '누락' 칸으로 합침): 단계마다 데이터가 실제로 채워졌나.
#   일봉·매매동향·공매도 = 기준일(일봉 마지막 확정일) 줄이 없는 종목 (거래정지·그날 이후 상장 제외, 공매도는 조회해 본 종목 제외)
#   지수·시장 수급 = 코스피·코스닥 중 기준일 값이 없는 것 · 공시 = 마지막 수집일이 기준일 전이면 1
#   리포트·컨센서스 = 켠 종목 중 STALE_DAYS 일 넘게 못 받은 종목 · 기본정보 = INFO_STALE 거래일 넘게 안 받은 종목
MISSING_KINDS = {"daily": ("일봉", "daily_bars"), "investor": ("매매동향", "investor_flows"),
                 "short": ("공매도", "short_selling")}
STALE_DAYS = 3
INFO_STALE = 7
MISSING_NOTE = {"daily": "기준일 일봉이 없는 종목", "investor": "기준일 매매동향이 없는 종목", "short": "기준일 공매도를 조회하지 못한 종목",
                "index": "기준일 값이 없는 지수", "index_flow": "기준일 수급이 없는 지수", "disclosures": "마지막 수집일이 기준일 전",
                "reports": f"켠 종목 중 {STALE_DAYS}일 넘게 못 받은 종목", "consensus": f"켠 종목 중 {STALE_DAYS}일 넘게 못 받은 종목",
                "info": f"{INFO_STALE}거래일 넘게 안 받은 종목"}


def _missing_base(conn) -> str | None:
    """기준일 = 일봉 마지막 확정일(meta), 없으면 확정 일봉의 최대 날짜."""
    v = db.meta_get(conn, "daily_final_through")
    if v:
        return v
    return conn.execute("SELECT MAX(date) FROM daily_bars WHERE is_final=1").fetchone()[0]


def _missing_sql(table: str, base: str = "") -> str:
    # 공매도는 공매도가 없던 날 줄이 없으므로 조회해 본 종목(short_checked through ≥ 기준일)은 누락 아님 (2026-12-26)
    extra = ""
    if table == "short_selling" and base.isdigit():
        extra = f" AND NOT EXISTS (SELECT 1 FROM short_checked k WHERE k.code=s.code AND k.through >= '{base}')"
    return ("FROM stocks s WHERE COALESCE(s.is_suspended,0)=0 "
            "AND COALESCE(s.listing_date,'') <= ? "
            f"AND NOT EXISTS (SELECT 1 FROM {table} t WHERE t.code=s.code AND t.date=? "
            "AND t.is_final=1)" + extra)


def _missing_rows(conn, job: str, base: str, limit: int = 300) -> list[dict] | None:
    """그 단계의 누락 목록 [{code, name, note}] — 누락을 셀 수 없는 단계는 None."""
    from datetime import datetime, timedelta, timezone
    if job in MISSING_KINDS:
        return [{"code": r["code"], "name": r["name"], "note": r["type"] or ""} for r in conn.execute(
            f"SELECT s.code, s.name, s.type {_missing_sql(MISSING_KINDS[job][1], base)} ORDER BY s.code LIMIT ?",
            (base, base, limit))]
    if job in ("index", "index_flow"):
        t = "sector_bench" if job == "index" else "index_flows"
        have = {r[0] for r in conn.execute(f"SELECT code FROM {t} WHERE date=?", (base,))}
        return [{"code": c, "name": n, "note": f"{base[4:6]}.{base[6:]} 없음"} for c, n in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥"))
                if c not in have]
    if job == "disclosures":
        last = db.meta_get(conn, "dart_last_date") or ""
        return [] if last.replace("-", "") >= base else [{"code": "", "name": "공시", "note": f"마지막 수집 {last or '없음'}"}]
    if job in ("reports", "consensus"):
        cut = (datetime.now(timezone.utc) - timedelta(days=STALE_DAYS)).isoformat(timespec="seconds")
        return [{"code": r["code"], "name": r["name"], "note": f"마지막 수집 {(r['at'] or '없음')[:10]}"} for r in conn.execute(
            f"SELECT w.code, s.name, f.fetched_at at FROM {'report' if job == 'reports' else job}_watch w JOIN stocks s ON s.code=w.code "
            f"LEFT JOIN {job}_fetched f ON f.code=w.code WHERE f.fetched_at IS NULL OR f.fetched_at < ? ORDER BY w.code LIMIT ?",
            (cut, limit))]
    if job == "info":
        r = conn.execute("SELECT date FROM trading_days WHERE date<=? ORDER BY date DESC LIMIT 1 OFFSET ?",
                         (base, INFO_STALE)).fetchone()
        if not r:
            return []
        return [{"code": x["code"], "name": x["name"], "note": f"마지막 {x['d'] or '없음'}"} for x in conn.execute(
            "SELECT s.code, s.name, (SELECT MAX(date) FROM stock_info i WHERE i.code=s.code AND i.is_final=1) d FROM stocks s "
            "WHERE COALESCE(s.is_suspended,0)=0 AND COALESCE(s.listing_date,'') <= ? "
            "AND COALESCE((SELECT MAX(date) FROM stock_info i WHERE i.code=s.code AND i.is_final=1),'') < ? ORDER BY s.code LIMIT ?",
            (r[0], r[0], limit))]
    return None


def _missing_count(conn, job: str, base: str) -> int | None:
    if job in MISSING_KINDS:
        return conn.execute(f"SELECT COUNT(*) {_missing_sql(MISSING_KINDS[job][1], base)}", (base, base)).fetchone()[0]
    rows = _missing_rows(conn, job, base, 100000)
    return None if rows is None else len(rows)


@app.get("/api/settings/missing")
def settings_missing(request: Request, kind: str):
    """누락 목록 (최대 300) — 배치 현황 '누락' 숫자를 누르면 표시. kind = 단계 이름(job)."""
    _require_admin(request)
    conn = _conn()
    try:
        base = _missing_base(conn)
        if not base:
            return {"kind": kind, "base": None, "stocks": []}
        rows = _missing_rows(conn, kind, base)
        if rows is None:
            raise HTTPException(400, "누락을 세지 않는 단계")
        return {"kind": kind, "base": base, "note": MISSING_NOTE.get(kind, ""), "stocks": rows}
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


@app.get("/api/stocks/{code}/period")
def period_bars(code: str, tf: str = "W", limit: int = 1000000):
    """주봉(tf=W)·월봉(tf=M). 배치가 일봉에서 계산해 둔 period_bars 를 읽는다.

    응답 형식은 /daily 와 같다(date=그 주·월의 첫 거래일, 거래량·거래대금=합계).
    """
    tf = tf.upper()
    if tf not in ("W", "M"):
        raise HTTPException(400, "tf 는 W 또는 M")
    conn = _conn()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT date, open, high, low, close, volume, trade_value, is_final, "
            "atr14, trend110 FROM period_bars WHERE code=? AND tf=? "
            "ORDER BY date DESC LIMIT ?", (code, tf, limit))]
        if not rows:
            raise HTTPException(404, f"{code}: {'주봉' if tf == 'W' else '월봉'} 데이터 없음")
        rows.reverse()
        total = conn.execute("SELECT COUNT(*) FROM period_bars WHERE code=? AND tf=?",
                             (code, tf)).fetchone()[0]
        return {"code": code, "tf": tf, "bars": rows, "total": total}
    finally:
        conn.close()


def _count_daily(conn, code: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM daily_bars WHERE code=?", (code,)).fetchone()[0]


@app.get("/api/stocks/{code}/profile")
def stock_profile(code: str):
    """종목 헤더 카드: 이름·시장·업종·규모·상태 + 최근 종가/전일대비 (DB 일봉 최신 2개)."""
    conn = _conn()
    try:
        s = conn.execute("SELECT code, name, market, type, sector, size_class, "
                         "is_suspended, is_managed FROM stocks WHERE code=?", (code,)).fetchone()
        if not s:
            raise HTTPException(404, f"{code}: 종목 없음")
        bars = conn.execute("SELECT date, close, is_final FROM daily_bars WHERE code=? "
                            "ORDER BY date DESC LIMIT 2", (code,)).fetchall()
        t = conn.execute("SELECT tier, set_by, set_at FROM stock_tier WHERE code=?",
                         (code,)).fetchone()
    finally:
        conn.close()
    out = dict(s)
    out["tier"] = t["tier"] if t else None          # focus(초관심) / wait(관심) / check(체크) / None(없음)
    out["tier_by"] = t["set_by"] if t else None
    if bars:
        out.update(date=bars[0]["date"], close=bars[0]["close"], is_final=bars[0]["is_final"])
        if len(bars) > 1 and bars[1]["close"]:
            prev = bars[1]["close"]
            out.update(change=bars[0]["close"] - prev,
                       change_rate=round((bars[0]["close"] - prev) / prev * 100, 2))
    return out


@app.post("/api/stocks/{code}/tier")
def set_stock_tier(code: str, request: Request, tier: str = Body(..., embed=True)):
    """종목 등급 설정 (두 사람 공용): focus=초관심 / wait=관심 / check=체크 / none=없음.

    초관심·관심·체크 → 리포트·컨센서스 매일 수집 + (등급이 없다가 생길 때) 그 자리에서 1회 수집.
    없음 → 수집 안 함 (받은 데이터는 유지). 2026-12-26 토글 대신 등급 (체크도 수집).
    """
    from datetime import datetime, timezone
    from ..collector import consensus as cs
    from ..collector import reports as rp
    if tier not in ("focus", "wait", "check", "none"):
        raise HTTPException(400, "tier 는 focus / wait / check / none")
    user = (_current_user(request) or {}).get("username")
    conn = db.connect()  # 쓰기
    errors = []
    try:
        if not conn.execute("SELECT 1 FROM stocks WHERE code=?", (code,)).fetchone():
            raise HTTPException(404, f"{code}: 종목 없음")
        prev = conn.execute("SELECT tier FROM stock_tier WHERE code=?", (code,)).fetchone()
        keep = tier != "none"                 # stock_tier 줄 유지
        on = keep                             # 수집 = 등급이 있으면 (체크 포함)
        if keep:
            conn.execute(
                "INSERT INTO stock_tier(code,tier,set_by,set_at) VALUES(?,?,?,?) "
                "ON CONFLICT(code) DO UPDATE SET tier=excluded.tier, set_by=excluded.set_by, "
                "set_at=excluded.set_at",
                (code, tier, user, datetime.now(timezone.utc).isoformat()))
        else:
            conn.execute("DELETE FROM stock_tier WHERE code=?", (code,))
        conn.commit()
        rp.set_watch(conn, code, on, user)
        cs.set_watch(conn, code, on, user)
        if on and not prev:                   # 등급이 없다가 생길 때만 즉시 수집 (등급끼리 바꿀 때는 생략)
            for name, fn in (("리포트", lambda: rp.collect_reports_one(conn, code)),
                             ("컨센서스", lambda: cs.collect_consensus_one(conn, code))):
                try:
                    fn()
                except Exception as e:
                    errors.append(f"{name}를 받지 못했습니다: {e}")
    finally:
        conn.close()
    return {"code": code, "tier": None if tier == "none" else tier,
            "report_watch": on, "consensus_watch": on, "errors": errors}


@app.get("/api/tiers/codes")
def tier_codes():
    """등급 표시용 {종목코드: focus|wait|check} (모든 화면의 종목명 앞 ★☆○, common/header.js)."""
    conn = _conn()
    try:
        return {r["code"]: r["tier"] for r in conn.execute("SELECT code, tier FROM stock_tier")}
    finally:
        conn.close()


@app.get("/api/tiers")
def list_tiers():
    """초관심(focus)·관심(wait)·체크(check) 종목 목록 (관심종목 화면). 최근 종가·전일대비·10·20거래일 대비 포함, 바꾼 시각 최신순.
    cls_sector·cls_industry = 종목 분류(classify.py, 우선주는 보통주 것), cls_theme = 첫 번째 핵심 테마(없으면 관련 테마) — 화면이 이걸로 묶음. 없으면 None."""
    from .classify import pref_map
    conn = _conn()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT t.code, t.tier, t.set_by, t.set_at, t.pos, s.name, s.market, s.sector "
            "FROM stock_tier t JOIN stocks s ON s.code=t.code ORDER BY t.set_at DESC")]
        pref = pref_map(conn) if any(not r["code"].endswith("0") for r in rows) else {}
        for r in rows:
            c = conn.execute("SELECT sector, industry FROM stock_class WHERE code=?",
                             (pref.get(r["code"], r["code"]),)).fetchone()
            r["cls_sector"], r["cls_industry"] = (c["sector"], c["industry"]) if c else (None, None)
            # 묶음 = 첫 번째 핵심 테마, 없으면 첫 번째 관련 테마(저장 순서 = rowid) — 화면이 이걸로 묶음 (2026-12-25)
            th = conn.execute("SELECT theme FROM stock_class_themes WHERE code=? "
                              "ORDER BY level='core' DESC, rowid LIMIT 1",
                              (pref.get(r["code"], r["code"]),)).fetchone()
            mg = conn.execute("SELECT name FROM my_group WHERE code=?", (r["code"],)).fetchone()   # 내 묶음이 먼저 (2026-12-27)
            r["cls_theme"] = mg["name"] if mg else (th["theme"] if th else None)
            r["my_group"] = bool(mg)
            b = conn.execute("SELECT date, close FROM daily_bars WHERE code=? "
                             "ORDER BY date DESC LIMIT 21", (r["code"],)).fetchall()
            r["close"] = b[0]["close"] if b else None
            r["date"] = b[0]["date"] if b else None
            pct = lambda n: (round((b[0]["close"] - b[n]["close"]) / b[n]["close"] * 100, 2)
                             if len(b) > n and b[n]["close"] else None)
            r["change_rate"] = pct(1)
            r["chg10"], r["chg20"] = pct(10), pct(20)   # 10·20거래일 전 종가 대비
            r["spark"] = [x["close"] for x in reversed(b)]   # 최근 21거래일 종가 (옛날 → 최근, 작은 선 그래프)
            # 카드·계획이 없으면 {key,label,tip} — 모든 등급 (2026-12-27, 화면은 장부·카드 없음만 이름 옆 ✎)
            r["card"] = daily_card_state(conn, r["code"])
        group_order = [r[0] for r in conn.execute("SELECT name FROM tier_groups ORDER BY pos")]
    finally:
        conn.close()
    return {"focus": [r for r in rows if r["tier"] == "focus"],
            "wait": [r for r in rows if r["tier"] == "wait"],
            "check": [r for r in rows if r["tier"] == "check"],
            "group_order": group_order}


@app.put("/api/tiers/order")
def save_tier_order(groups: list[str] = Body(...), codes: list[str] = Body(...)):
    """관심종목 화면 순서 저장 (끌어서 정함, 두 사람 공용): groups = 묶음 이름 순서, codes = 화면 위→아래 종목 순서.
    stock_tier.pos = codes 안 자리, tier_groups = 통째 교체. 목록에 없는 종목은 그대로."""
    conn = db.connect()  # 쓰기
    try:
        conn.execute("DELETE FROM tier_groups")
        conn.executemany("INSERT OR IGNORE INTO tier_groups(name,pos) VALUES(?,?)",
                         [(g, i) for i, g in enumerate(groups[:500])])
        conn.executemany("UPDATE stock_tier SET pos=? WHERE code=?", [(i, c) for i, c in enumerate(codes[:2000])])
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


# 관심종목 화면 장중 현재가 (2026-12-25, 체크 포함): 장중(평일 08:00~20:00)에만 키움 ka10095(읽기 전용, 100종목/콜)로 한 번에.
# DB 에는 저장 안 함(일봉 오염 방지 — db._UNFINAL_FROM 사건) → 웹서버 메모리에 LIVE_TTL 초 보관, 그 안엔 다시 안 부름.
LIVE_TTL = 60
LIVE_FROM, LIVE_TO = 8 * 60, 20 * 60   # 장중 현재가를 받는 시간(분, KST 평일 08:00~20:00)
_live_cache: dict = {"at": 0.0, "codes": frozenset(), "res": None}
_live_lock = asyncio.Lock()


def _live_window() -> bool:
    """장중 = 평일 LIVE_FROM~LIVE_TO (08:00~20:00, 프리·정규·애프터 마켓 — 사용자 기준 2026-12-29).
    session.in_session() 은 쓰지 않음: trading_days 는 저녁 배치(20:05)가 채워서 낮엔 오늘이 아직 없음 → 늘 False 였다.
    휴장일은 ka10095 응답 날짜(dt)가 오늘이 아니라서 걸러짐(값이 비면 live=false)."""
    from ..collector import session
    n = session.now_kst()
    return n.weekday() < 5 and LIVE_FROM <= n.hour * 60 + n.minute < LIVE_TO


def _fetch_live(codes: list[str]) -> dict:
    """키움 ka10095 로 통합(KRX+NXT, tr.LIVE_SUFFIX) 현재가 — {code: {price, change_rate}}. 블로킹(to_thread 에서).
    등락 = 오늘 전 마지막 일봉(KRX 확정 종가) 대비. DB 저장 안 함."""
    from ..collector import session
    from ..kiwoom import tr
    from ..kiwoom.client import KiwoomClient
    today = session.today_kst()
    client = KiwoomClient()
    raw = {}
    try:
        for i in range(0, len(codes), tr.MULTI_QUOTE_MAX):
            batch = codes[i:i + tr.MULTI_QUOTE_MAX]
            payload, _, _ = client.request(tr.PATH_STKINFO, tr.TR_MULTI_QUOTE,
                                           {"stk_cd": "|".join(c + tr.LIVE_SUFFIX for c in batch)})
            for r in payload.get(tr.MULTI_QUOTE_KEY, []):
                code = (r.get("stk_cd") or "").strip().split("_")[0]
                p = abs(tr.to_int(r.get("cur_prc")))
                if code and p and str(r.get("dt") or "")[:8] == today:   # 오늘 장 값만
                    raw[code] = p
    finally:
        client.close()
    rc = db.connect()
    try:
        out = {}
        for code, p in raw.items():
            b = rc.execute("SELECT close FROM daily_bars WHERE code=? AND date<? ORDER BY date DESC LIMIT 1",
                           (code, today)).fetchone()
            prev = b[0] if b else None
            out[code] = {"price": p, "prev": prev,
                         "change_rate": round((p - prev) / prev * 100, 2) if prev else None}
    finally:
        rc.close()
    return out


@app.get("/api/tiers/live")
async def tiers_live():
    """{live: bool, at: 'HH:MM', items: {code: {price, change_rate}}}. 장중이 아니면 live=false (화면은 DB 종가 그대로)."""
    from ..collector import session
    if not _live_window():
        return {"live": False, "items": {}}
    conn = _conn()
    try:
        codes = [r[0] for r in conn.execute("SELECT code FROM stock_tier")]
    finally:
        conn.close()
    if not codes:
        return {"live": False, "items": {}}
    async with _live_lock:
        c = _live_cache
        if c["res"] and time.monotonic() - c["at"] < LIVE_TTL and set(codes) <= c["codes"]:
            return c["res"]
        try:
            items = await asyncio.to_thread(_fetch_live, codes)
        except Exception as e:
            return {"live": False, "items": {}, "error": str(e)[:200]}
        res = {"live": bool(items), "at": session.now_kst().strftime("%H:%M"), "items": items}
        _live_cache.update(at=time.monotonic(), codes=frozenset(codes), res=res)
        return res


@app.get("/api/stocks/{code}/now")
async def stock_now(code: str):
    """종목상세 맨 위 가격을 관심종목 목록과 같은 통합 현재가로 (2026-12-29). 열 때 한 번, 그 뒤는 실시간 체결(_AL).
    관심종목 캐시에 있으면 그 값, 없으면 이 종목만 받음. {live, at, date, price, change_rate}"""
    from ..collector import session
    if not _live_window() or not (code.isdigit() and len(code) == 6):
        return {"live": False}
    c = _live_cache
    if c["res"] and time.monotonic() - c["at"] < LIVE_TTL and code in c["res"]["items"]:
        q, at = c["res"]["items"][code], c["res"]["at"]
    else:
        try:
            q = (await asyncio.to_thread(_fetch_live, [code])).get(code)
        except Exception as e:
            return {"live": False, "error": str(e)[:200]}
        at = session.now_kst().strftime("%H:%M")
    if not q:
        return {"live": False}
    return {"live": True, "at": at, "date": session.today_kst(), **q}


# ==================== 프롬프트 (읽기 전용 — 본문은 코드 backend/prompts/, 2026-12-19) ====================

@app.get("/api/prompts")
def list_prompts():
    """설정 → 프롬프트 탭: 프롬프트 목록(본문 포함) + 변수 + 서버가 뒤에 붙이는 고정 지시. 고치기는 코드로."""
    from .. import prompts
    items = [{**p, "body": prompts.body(p["key"])} for p in prompts.prompt_list()]
    return {"items": items,
            "vars": [{"name": n, "source": s, "desc": d} for n, s, d in prompts.VARS],
            "guides": prompts.fixed_guides()}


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


# 분봉 온디맨드 수집 중복 방지 (종목별 single-flight).
# 같은 종목을 여러 명이 동시에 열면 첫 요청만 키움에서 받고, 나머지는 그 수집이
# 끝나길 기다렸다가 DB를 읽는다. 끝난 지 MINUTE_FRESH_SEC 이내면 다시 받지 않는다.
# (2026-11-22: 10명 동시 조회 시 같은 분봉을 10번 받아 34초 걸리던 문제)
# 웹서버는 단일 프로세스(workers=1) 전제 — 실시간 WS 와 같은 전제.
MINUTE_FRESH_SEC = 5.0
_minute_locks: dict[str, asyncio.Lock] = {}
_minute_done_at: dict[str, float] = {}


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
    lock = _minute_locks.setdefault(code, asyncio.Lock())
    async with lock:
        if time.monotonic() - _minute_done_at.get(code, 0.0) > MINUTE_FRESH_SEC:
            try:
                await asyncio.to_thread(_collect)
            except Exception:
                pass  # 수집 실패해도 기존 캐시로 응답 (장 외 시간 등)
            finally:
                _minute_done_at[code] = time.monotonic()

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
def investor_flows(code: str, date_from: str | None = None,
                         date_to: str | None = None, limit: int = 60):
    """투자자별 매매동향 (일별 순매수). DB만 읽는다 — 수집은 서버 배치 전용.

    latest = 이 종목의 최신 수집일(기간 필터와 무관) → 화면 '기준일' 표시용.
    None 이면 아직 배치가 이 종목을 수집하지 않은 것.
    """
    conn = _conn()
    try:
        latest = conn.execute(
            "SELECT MAX(date) FROM investor_flows WHERE code=?",
            (code,)).fetchone()[0]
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
        return {"code": code, "latest": latest, "rows": rows}
    finally:
        conn.close()


# 공매도 강도: 그날 공매도 비중이 '그 종목 직전 60거래일' 평균에서 몇 표준편차 벗어났나.
# |z| ≥ SHORT_Z_STRONG 이면 화면에서 색칠 (jstocks supply_signal.py 기준: 열흘에 하루꼴).
SHORT_Z_WINDOW = 60
SHORT_Z_MIN = 20        # 직전 표본이 이보다 적으면 판단하지 않음 (신규 수집 직후 등)
SHORT_Z_STRONG = 2


def _short_z(conn, code: str) -> dict[str, float]:
    """날짜 → z (그날 비중 vs 직전 60거래일 평균·표준편차, 그날은 제외)."""
    ws = [(r[0], r[1]) for r in conn.execute(
        "SELECT date, short_weight FROM short_selling WHERE code=? "
        "AND short_weight IS NOT NULL ORDER BY date", (code,))]
    out = {}
    for i, (d, w) in enumerate(ws):
        prev = [x for _, x in ws[max(0, i - SHORT_Z_WINDOW):i]]
        if len(prev) < SHORT_Z_MIN:
            continue
        m = sum(prev) / len(prev)
        sd = (sum((x - m) ** 2 for x in prev) / len(prev)) ** 0.5
        if sd > 0:
            out[d] = round((w - m) / sd, 2)
    return out


@app.get("/api/stocks/{code}/short")
def short_selling(code: str, date_from: str | None = None,
                  date_to: str | None = None, limit: int = 60):
    """공매도 추이 (일별). DB만 읽는다 — 수집은 서버 배치(`cli short-batch`).

    latest = 이 종목 최신 수집일(None = 배치 수집 전). 기간 누적은 화면에서 계산.
    z = 공매도 강도(위 _short_z), z_strong = 색칠 기준.
    """
    conn = _conn()
    try:
        latest = conn.execute("SELECT MAX(date) FROM short_selling WHERE code=?",
                              (code,)).fetchone()[0]
        sql = ("SELECT date, close, change_rate, volume, short_qty, short_weight, "
               "short_value, short_avg FROM short_selling WHERE code=?")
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
        z = _short_z(conn, code) if rows else {}
        for r in rows:
            r["z"] = z.get(r["date"])
        return {"code": code, "latest": latest, "z_strong": SHORT_Z_STRONG,
                "z_window": SHORT_Z_WINDOW, "rows": rows}
    finally:
        conn.close()


# ---- 조건검색식 (WebSocket 기반, 조회 전용) ----

@app.get("/api/conditions")
def list_conditions():
    """전체 조건식 목록 + 노출(enabled) 상태 (관리자 패널용)."""
    from ..collector.turtle import TURTLE_NAME
    conn = _conn()
    try:
        out = []
        for r in conn.execute("SELECT cond_id, name, enabled FROM conditions "
                              "ORDER BY CAST(cond_id AS INTEGER)"):
            d = dict(r)
            if d["name"] == TURTLE_NAME:   # '터틀' = 포착 기록(MCP get_turtle_captures) 대상 → 항상 켜짐, 끌 수 없음
                d["enabled"], d["locked"] = 1, True
            out.append(d)
        return out
    finally:
        conn.close()


@app.post("/api/conditions/enable")
def enable_condition(cond_id: str = Body(...), enabled: bool = Body(...)):
    """조건식 노출 on/off (카드 표시 여부). '터틀' 은 고정 — 끄기 요청을 거부한다."""
    from ..collector.turtle import TURTLE_NAME
    conn = db.connect()  # 쓰기
    try:
        row = conn.execute("SELECT name FROM conditions WHERE cond_id=?", (cond_id,)).fetchone()
        if row and row[0] == TURTLE_NAME and not enabled:
            raise HTTPException(400, f"'{TURTLE_NAME}' 조건식은 고정이라 끌 수 없습니다")
        conn.execute("UPDATE conditions SET enabled=? WHERE cond_id=?",
                     (1 if enabled else 0, cond_id))
        conn.commit()
        return {"cond_id": cond_id, "enabled": enabled}
    finally:
        conn.close()


# 조건검색 결과 캐시: 조회마다 키움 WS 를 새로 열면 짧은 간격에서 키움이 연결을 끊는다
# (실측: 1초 간격 재연결 시 'Bye'). 결과를 잠깐 보관하고, WS 조회는 한 번에 하나만.
COND_CACHE_TTL = 30          # 초
COND_RETRY_DELAY = 1.5       # 연결이 끊겼을 때 재시도 전 대기(초)
_cond_cache: dict[str, tuple[float, list]] = {}   # cond_id → (조회 시각 epoch, 종목)
_cond_lock = asyncio.Lock()


async def _fetch_conditions(cond_ids: list[str]) -> dict[str, list | Exception]:
    """WS 한 세션으로 여러 조건식을 조회. 연결이 끊기면 남은 것만 한 번 재시도."""
    from ..kiwoom.client import KiwoomClient
    from ..kiwoom.ws import KiwoomWS
    client = KiwoomClient()
    token = client.ensure_token()
    client.close()
    out: dict[str, list | Exception] = {}
    todo = list(cond_ids)
    for attempt in range(2):
        try:
            async with KiwoomWS(token) as ws:
                await ws.condition_list()  # CNSRREQ 전 CNSRLST 필수 (세션 등록)
                while todo:
                    cid = todo[0]
                    try:
                        out[cid] = await ws.condition_results(cid)
                    except RuntimeError as e:      # 그 조건식만 실패(응답 오류)
                        out[cid] = e
                    todo.pop(0)
        except Exception as e:                     # 연결 끊김 등 → 남은 조건식 재시도
            if attempt == 0 and todo:
                await asyncio.sleep(COND_RETRY_DELAY)
                continue
            for cid in todo:
                out[cid] = e
        break
    return out


@app.get("/api/conditions/results")
async def condition_results(refresh: bool = False, refresh_id: str | None = None):
    """노출(enabled) 조건식별 현재 결과 종목 (WS 스냅샷, 30초 캐시).

    refresh=1 : 전부 새로 조회 / refresh_id=X : 그 조건식만 새로 조회(체크 직후 등).
    실패한 조건식은 error 를 담아 돌려준다(빈 목록으로 숨기지 않음). '터틀' 은 고정(항상 포함).
    """
    from ..collector.turtle import TURTLE_NAME
    conn = _conn()
    try:
        enabled = [dict(r) for r in conn.execute(
            "SELECT cond_id, name FROM conditions WHERE enabled=1 OR name=? "
            "ORDER BY CAST(cond_id AS INTEGER)", (TURTLE_NAME,))]
    finally:
        conn.close()
    if not enabled:
        return {"cards": []}

    async with _cond_lock:
        now = time.time()
        need = [c["cond_id"] for c in enabled
                if refresh or c["cond_id"] == refresh_id
                or c["cond_id"] not in _cond_cache
                or now - _cond_cache[c["cond_id"]][0] > COND_CACHE_TTL]
        errors: dict[str, str] = {}
        if need:
            got = await _fetch_conditions(need)
            for cid, v in got.items():
                if isinstance(v, Exception):
                    errors[cid] = str(v) or type(v).__name__
                else:
                    _cond_cache[cid] = (time.time(), v)

    cards = []
    for c in enabled:
        cid = c["cond_id"]
        hit = _cond_cache.get(cid)
        card = {"cond_id": cid, "name": c["name"], "stocks": hit[1] if hit else [],
                "fetched_at": hit[0] if hit else None}
        if cid in errors:
            card["error"] = errors[cid]
            card["stale"] = hit is not None   # 이전 결과를 보여주는 중
        cards.append(card)
    return {"cards": cards}


@app.get("/api/stocks/{code}/info")
def stock_info(code: str):
    """종목 기본정보 (시총/PER/총주식수/유통주식수) 최신 스냅샷.

    DB만 읽는다 — 수집은 서버 배치(`cli info-batch`, 5일에 한 바퀴). date 가 화면 '기준일'.
    """
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT date, per, market_cap, listed_shares, float_shares, "
            "float_rate, pbr, eps, bps, roe, is_final FROM stock_info WHERE code=? "
            "ORDER BY date DESC LIMIT 1", (code,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(404, "기본정보가 없습니다 (수집 전)")
    return {"code": code, **dict(row)}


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


REPORT_LIMIT = 20       # 리포트: 최신 20건 (요구사항 10 변경, 2026-11-22)
NEWS_LIMIT = 20         # 뉴스: 최신 20건 …
NEWS_MAX_DAYS = 183     # … 단 최근 6개월 이내 (요구사항 11 변경, 2026-11-22)
@app.get("/api/stocks/{code}/reports")
def stock_reports(code: str):
    """증권사 리포트 최신 REPORT_LIMIT건 — DB(reports)만 읽는다.

    출처: navercomp.wisereport 「최근리포트」(collector/reports.py, `cli reports-batch`).
    watch = '매일 수집' 토글(전체 공용). on 인 종목만 저녁 배치가 받는다.
    fetched_at = 이 종목을 마지막으로 받은 시각. None 이면 '수집 전'.
    발행당시 주가는 DB 일봉 종가(해당일 또는 직전 거래일).
    """
    from ..collector import reports as rp

    conn = _conn()
    try:
        watch = conn.execute("SELECT 1 FROM report_watch WHERE code=?",
                             (code,)).fetchone() is not None
        nm = conn.execute("SELECT name FROM stocks WHERE code=?", (code,)).fetchone()
        f = conn.execute("SELECT fetched_at FROM reports_fetched WHERE code=?",
                         (code,)).fetchone()
        rows = conn.execute(
            "SELECT id, date, broker, author, title, opinion, target_price, "
            "summary, pages FROM reports WHERE code=? "
            "ORDER BY date DESC, id DESC LIMIT ?", (code, REPORT_LIMIT)).fetchall()
        out = []
        for r in rows:
            px = conn.execute(
                "SELECT close FROM daily_bars WHERE code=? AND date<=? "
                "ORDER BY date DESC LIMIT 1", (code, r["date"])).fetchone()
            d = r["date"]
            out.append({
                "id": r["id"], "date": f"{d[:4]}-{d[4:6]}-{d[6:8]}",
                "broker": r["broker"], "author": r["author"], "title": r["title"],
                "summary": r["summary"], "opinion": r["opinion"],
                "target_price": r["target_price"], "pages": r["pages"],
                "price_at": px["close"] if px else None,
                "link": rp.source_url(code),
            })
    finally:
        conn.close()
    return {"code": code, "fetched_at": f["fetched_at"] if f else None,
            "name": nm["name"] if nm else None, "watch": watch, "reports": out}


@app.get("/api/stocks/{code}/consensus")
def stock_consensus(code: str):
    """컨센서스(연간·분기, 실적+추정) — DB만 읽는다. watch = 재무상태 컨센서스 토글.

    출처: WiseReport c1050001 JSON (collector/consensus.py, `cli consensus-batch`).
    """
    from ..collector import consensus as cs
    conn = _conn()
    try:
        watch = conn.execute("SELECT 1 FROM consensus_watch WHERE code=?",
                             (code,)).fetchone() is not None
        f = conn.execute("SELECT fetched_at FROM consensus_fetched WHERE code=?",
                         (code,)).fetchone()
        rows = [dict(r) for r in conn.execute(
            f"SELECT freq, period, is_est, {', '.join(cs.COLS)} FROM consensus "
            "WHERE code=? ORDER BY freq, period", (code,))]
    finally:
        conn.close()
    return {"code": code, "watch": watch, "fetched_at": f["fetched_at"] if f else None,
            "source": cs.source_url(code),
            "annual": [r for r in rows if r["freq"] == "A"],
            "quarter": [r for r in rows if r["freq"] == "Q"]}


DISCLOSURE_LIMIT = 20


@app.get("/api/stocks/{code}/disclosures")
def stock_disclosures(code: str):
    """공시 최신 DISCLOSURE_LIMIT건 — DB(disclosures)만 읽는다 (DART 웹 배치 전용).

    회사(corp_code) 기준으로 찾는다 → 우선주 화면에서도 보통주 회사의 공시가 나온다.

    collected_through = 공시 배치가 마지막으로 받은 날짜(전체 공통). None 이면 아직
    한 번도 수집되지 않은 것 → 화면에서 '수집 전' 표시.
    """
    from ..collector.disclosure_signal import classify
    from ..collector.disclosures import META_KEY, view_url
    conn = _conn()
    try:
        through = db.meta_get(conn, META_KEY)
        m = conn.execute("SELECT corp_code FROM dart_corp WHERE code=?",
                         (code,)).fetchone()
        if m and m["corp_code"]:
            where, key = "corp_code=?", m["corp_code"]
        else:
            # 회사코드 매핑 전 종목 → '공시 없음'이 아니라 '수집 전'으로 보이게
            where, key, through = "code=?", code, None
        rows = conn.execute(
            "SELECT rcept_no, rcept_dt, title, submitter, rm FROM disclosures "
            f"WHERE {where} ORDER BY rcept_dt DESC, rcept_no DESC LIMIT ?",
            (key, DISCLOSURE_LIMIT)).fetchall()
    finally:
        conn.close()
    return {"code": code, "collected_through": through, "disclosures": [
        {"date": f"{r['rcept_dt'][:4]}-{r['rcept_dt'][4:6]}-{r['rcept_dt'][6:8]}",
         "title": r["title"], "submitter": r["submitter"], "rm": r["rm"],
         "signal": classify(r["title"]),  # 호재/악재/검토/None (제목 키워드 규칙)
         "link": view_url(r["rcept_no"])} for r in rows]}


@app.get("/api/stocks/{code}/news")
async def stock_news(code: str):
    """종목 뉴스 최신 NEWS_LIMIT건, 최근 NEWS_MAX_DAYS일 이내 (네이버).
    실시간성 데이터라 캐시 없이 조회."""
    from datetime import datetime, timedelta

    import httpx

    cutoff = (datetime.now() - timedelta(days=NEWS_MAX_DAYS)).strftime("%Y%m%d%H%M")
    out, seen = [], set()
    try:
        async with httpx.AsyncClient(
                timeout=10, headers={"User-Agent": "Mozilla/5.0"}) as client:
            # 응답은 '기사 그룹' 단위 → 대표기사 중복 제거 후 20건이 안 차면 다음 페이지
            for page in range(1, 4):
                r = await client.get(
                    f"https://m.stock.naver.com/api/news/stock/{code}"
                    f"?pageSize={NEWS_LIMIT}&page={page}")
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
                    if len(out) >= NEWS_LIMIT:
                        stop = True
                        break
                if stop:
                    break
    except Exception:
        pass
    return {"code": code, "news": out}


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


@app.get("/api/market/index-chart")
async def market_index_chart(code: str = "KOSPI", tf: str = "D"):
    """시장분석 지수 차트: 코스피·코스닥 일·주·월봉 + 시장별 거래대금 합.
    일봉 = DB sector_bench (저녁 배치 '지수' 단계, collector/index.py — 네이버), 거래대금 = DB index_tv (우리 일봉 합).
    DB 마지막 날보다 새 날(오늘 장중)은 네이버에서 그때 받아 잠정 봉으로 붙임(live=True, 거래대금 없음). 주·월봉은 일봉을 묶음."""
    import httpx
    code = code.upper()
    if code not in ("KOSPI", "KOSDAQ") or tf not in ("D", "W", "M"):
        raise HTTPException(400, "code=KOSPI|KOSDAQ, tf=D|W|M")
    conn = _conn()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT date, open, high, low, close FROM sector_bench WHERE code=? ORDER BY date", (code,))]
        tv = {r["date"]: r["tv"] for r in conn.execute("SELECT date, tv FROM index_tv WHERE code=?", (code,))}
        # 시장 수급(억원, 키움 ka10051 — 저녁 배치 '시장 수급' 단계, collector/index_flow.py)
        flows = {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
            "SELECT date, frgn, orgn, ind FROM index_flows WHERE code=? ORDER BY date", (code,))}
    finally:
        conn.close()
    db_last = rows[-1]["date"] if rows else None       # 배치로 확정된 마지막 날
    live = None
    try:
        async with httpx.AsyncClient(timeout=5, headers={"User-Agent": "Mozilla/5.0",
                                                         "Referer": "https://m.stock.naver.com/"}) as client:
            r = await client.get(f"https://m.stock.naver.com/api/index/{code}/price", params={"pageSize": 2, "page": 1})
            if r.status_code == 200:
                num = lambda v: float(str(v).replace(",", "")) if v not in (None, "") else None  # noqa: E731
                for it in r.json() or []:
                    d = str(it.get("localTradedAt", "")).replace("-", "")[:8]
                    if d and (not rows or d > rows[-1]["date"]) and num(it.get("closePrice")) is not None:
                        live = {"date": d, "open": num(it.get("openPrice")), "high": num(it.get("highPrice")),
                                "low": num(it.get("lowPrice")), "close": num(it.get("closePrice"))}
                        break
    except Exception:
        live = None                       # 네이버가 안 되면 DB 까지만
    if live:
        for k in ("open", "high", "low"):
            live[k] = live[k] if live[k] is not None else live["close"]
        rows.append({**live, "live": True})
    for r in rows:
        r["tv"] = tv.get(r["date"])
        fl = flows.get(r["date"])
        r["f"], r["g"], r["i"] = fl if fl else (None, None, None)
    # 표: 최근 60거래일 날짜별(화면이 폭에 들어가는 만큼만 보여 줌) + 누적 5·20·60일 (차트 봉 단위와 상관없이 늘 일 단위)
    fdays = sorted(flows)
    def _sum(n):
        sel = [flows[d] for d in fdays[-n:]]
        return [round(sum(x[k] or 0 for x in sel)) for k in range(3)] if len(sel) >= n else None
    flow_table = {"days": [{"date": d, "v": [round(x or 0) for x in flows[d]]} for d in fdays[-60:]],
                  "sums": {n: _sum(n) for n in (5, 20, 60)}} if fdays else None
    if tf != "D":
        from datetime import date as _date, timedelta as _td
        def key(d):
            y, m, dd = int(d[:4]), int(d[4:6]), int(d[6:8])
            if tf == "M":
                return f"{y:04d}{m:02d}01"
            x = _date(y, m, dd)
            return (x - _td(days=x.weekday())).strftime("%Y%m%d")      # 그 주 월요일
        out = []
        for r in rows:
            k = key(r["date"])
            if out and out[-1]["key"] == k:
                o = out[-1]
                o["high"], o["low"], o["close"] = max(o["high"], r["high"]), min(o["low"], r["low"]), r["close"]
                o["tv"] = (o["tv"] or 0) + (r["tv"] or 0) if (o["tv"] is not None or r["tv"] is not None) else None
                for k in ("f", "g", "i"):
                    o[k] = (o[k] or 0) + (r[k] or 0) if (o[k] is not None or r[k] is not None) else None
                o["live"] = o.get("live") or r.get("live")
                o["last"] = r["date"]
            else:
                out.append({**r, "key": k, "last": r["date"]})
        rows = [{**{k: v for k, v in o.items() if k not in ("key",)}, "date": o["key"]} for o in out]
    tvs = [r for r in rows if r.get("tv")]
    return {"code": code, "tf": tf, "bars": rows,
            "first": rows[0]["date"] if rows else None, "last_final": db_last,
            "live": bool(live), "tv_from": tvs[0]["date"] if tvs else None, "flow_table": flow_table}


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
    keys = [f"ip:{_client_ip(request)}", f"user:{username.strip().lower()}"]
    left = auth.login_blocked(keys)
    if left:
        raise HTTPException(429, f"로그인 시도가 너무 많습니다. {left // 60 + 1}분 뒤 다시 시도하세요.")
    user = auth.authenticate(username, password)
    if not user:
        auth.login_failed(keys)
        raise HTTPException(401, "아이디 또는 비밀번호가 올바르지 않습니다.")
    auth.login_succeeded(keys)
    request.session.clear()            # 로그인 전 세션 값은 버린다
    request.session["user"] = user
    return {"ok": True, "user": {"username": user["username"], "role": user["role"]}}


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
    if path.startswith("/.well-known/") or path in ("/register", "/authorize", "/token"):
        # claude.ai 커넥터가 OAuth 필요 여부를 묻는 주소들. 로그인 화면으로 돌리면 claude.ai 가
        # '인증 필요'로 오해하므로 그냥 없음(404) — MCP 는 주소 안의 토큰으로 인증한다(mcp.py).
        return JSONResponse({"detail": "not found"}, status_code=404)
    public = (path in _PUBLIC_PATHS or path.startswith("/static")
              or path.startswith("/mcp/"))   # MCP 는 주소 안의 개인 토큰으로 인증(mcp.py)
    if not public and not _current_user(request):
        if path.startswith("/api"):
            return JSONResponse({"detail": "login required"}, status_code=401)
        return RedirectResponse("/login")   # 페이지는 로그인으로

    response = await call_next(request)
    if path.startswith("/static") or path in ("/", "/login", "/stock", "/market", "/sector", "/ledger", "/prompts", "/settings"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# 세션 미들웨어는 가장 바깥(마지막 add)에서 감싸야 request.session 이 위 미들웨어에서도 보임
# 로그인 유지 7일. TRP_COOKIE_SECURE=1(서버 .env) 이면 HTTPS 에서만 쿠키 전송 —
# 로컬 http://127.0.0.1 개발에서는 0(기본)이어야 로그인이 된다.
app.add_middleware(SessionMiddleware, secret_key=auth.get_secret_key(),
                   max_age=60 * 60 * 24 * 7, same_site="lax",
                   https_only=settings.COOKIE_SECURE)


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

    @app.get("/stock")
    def stock_page(view: str | None = None):
        """종목상세 (/stock?code=005930): 검색 + 차트~AI 상세 패널.
        ?view=chart (매일 점검 📈 팝업 안 iframe) 만 우리 사이트 안 iframe 허용 — Caddy 기본 DENY 대신 SAMEORIGIN."""
        if view == "chart":
            return FileResponse(FRONTEND_DIR / "stock.html", headers={
                "X-Frame-Options": "SAMEORIGIN", "Content-Security-Policy": "frame-ancestors 'self'"})
        return FileResponse(FRONTEND_DIR / "stock.html")

    @app.get("/market")
    def market():
        return FileResponse(FRONTEND_DIR / "market.html")

    @app.get("/sector")
    def sector_page():
        """주도섹터 (명세서 v1.5): 시장 국면·테마 신호등·보유 종목 손절 점검. 한 페이지 + 팝업."""
        return FileResponse(FRONTEND_DIR / "sector.html")

    @app.get("/ledger")
    def ledger_page():
        """장부 (두 사람 공용): 종목·섹터·시황 장부 붙여넣기·열람·추적 모아 보기."""
        return FileResponse(FRONTEND_DIR / "ledger.html")

    @app.get("/prompts")
    def prompts_page():
        """프롬프트는 설정 안으로 옮김 (2026-12-11) — 예전 주소는 설정의 프롬프트 탭으로."""
        return RedirectResponse("/settings?tab=prompts")

    @app.get("/settings")
    def settings_page(request: Request):
        """설정 (로그인 사용자 모두, 2026-12-11): 장부 목록 · 프롬프트 탭은 모두, 배치·수집 대상 탭은 관리자만
        (관리자 API /api/settings/* 는 그대로 관리자 전용)."""
        return FileResponse(FRONTEND_DIR / "settings.html")

    @app.get("/status")
    def status_page():
        return RedirectResponse("/settings")  # 예전 '수집현황' 주소
