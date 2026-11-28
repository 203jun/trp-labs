"""일봉 배치 (서버에서 정해진 시각에 실행).

두 가지 모드:
- 기본(옵션 없음): 전종목 증분 = collect_daily_bulk. 오늘 이미 확정 완료면 건너뜀.
- 일봉을 받은 뒤 주봉·월봉을 일봉에서 다시 만든다(period.py, 키움 호출 없음).
- 지정(--code / --from / --to): 종목·기간을 정해 ka10081 로 받는다.
  그 기간의 거래일 봉이 이미 전부 확정 상태로 있으면 API 없이 건너뜀.

지정 모드는 '확정 가능한 날짜'까지만 받는다(장중 잠정값은 받지 않음).
"""
from datetime import datetime, timedelta

from .. import db
from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient
from . import session
from .daily import _ohlc, _save_bar, collect_daily_bulk
from .indicators import update_daily_indicators
from .period import rebuild_all, rebuild_period_bars

JOB = "daily_batch"


def parse_date(s: str) -> str:
    """'20261127' 또는 '2026-11-27' → '20261127'."""
    d = s.replace("-", "").strip()
    datetime.strptime(d, "%Y%m%d")  # 형식 오류면 ValueError
    return d


def _stock_from(conn, code: str) -> str:
    """종목별 기본 시작일: 마지막 확정 봉 다음 날. 봉이 없으면 '' (전체 이력)."""
    r = conn.execute("SELECT MAX(date) FROM daily_bars WHERE code=? AND is_final=1",
                     (code,)).fetchone()
    return _next_day(r[0]) if r and r[0] else ""


def _next_day(day: str) -> str:
    return (datetime.strptime(day, "%Y%m%d") + timedelta(days=1)).strftime("%Y%m%d")


def is_complete(conn, code: str, frm: str, to: str,
                table: str = "daily_bars") -> bool:
    """frm~to 의 모든 거래일 행이 확정(is_final=1) 상태로 있는가.

    table: daily_bars / investor_flows (code·date·is_final 컬럼을 가진 일별 테이블)
    """
    if not frm:
        return False  # 전체 이력 요청 — 확인 불가, 받는다
    r = conn.execute("SELECT listing_date FROM stocks WHERE code=?", (code,)).fetchone()
    listed = r[0] if r and r[0] else None
    if listed and listed > frm:
        frm = listed  # 상장 전 날짜는 봉이 없는 게 정상
    if frm > to:
        return True
    cal_min = conn.execute("SELECT MIN(date) FROM trading_days").fetchone()[0]
    if not cal_min:
        return False
    if frm < cal_min:
        # 캘린더(최근 약 600거래일) 이전 구간은 날짜별 확인이 불가하다.
        # ka10081 은 연속 구간으로 받으므로, 그 종목의 가장 오래된 봉이
        # 시작일(상장일이면 상장 후 10일 이내)까지 닿아 있으면 채워진 것으로 본다.
        first = conn.execute(f"SELECT MIN(date) FROM {table} WHERE code=? "
                             "AND is_final=1", (code,)).fetchone()[0]
        limit = _next_day(frm) if frm != listed else \
            (datetime.strptime(frm, "%Y%m%d") + timedelta(days=10)).strftime("%Y%m%d")
        if not first or first > limit:
            return False
        frm = cal_min  # 나머지는 캘린더로 날짜별 확인
    expected = len(session.trading_days_in(conn, session.prev_day(frm), to))
    have = conn.execute(
        f"SELECT COUNT(*) FROM {table} WHERE code=? AND date>=? AND date<=? "
        "AND is_final=1", (code, frm, to)).fetchone()[0]
    return have >= expected


def fetch_range(client: KiwoomClient, conn, code: str, frm: str, to: str) -> int:
    """ka10081 로 frm~to (frm='' 이면 전체 이력) 일봉을 확정값으로 저장."""
    def stop_fn(rows):  # 응답은 최신→과거 순. 가장 오래된 봉이 frm 이전이면 중단
        oldest = str(tr.pick(rows[-1], tr.BAR_FIELDS["date"]) or "")[:8]
        return bool(frm) and bool(oldest) and oldest < frm

    rows = client.request_all(
        tr.PATH_CHART, tr.TR_DAILY_CHART,
        {"stk_cd": code, "base_dt": to, "upd_stkpc_tp": "1"},
        tr.DAILY_LIST_KEYS, stop_fn=stop_fn)
    saved, first = 0, None
    for r in rows:
        d = str(tr.pick(r, tr.BAR_FIELDS["date"]) or "")[:8]
        if len(d) != 8 or d > to or (frm and d < frm):
            continue
        volume = tr.to_int(tr.pick(r, tr.BAR_FIELDS["volume"]))
        o, h, l, c = _ohlc(tr.pick(r, tr.BAR_FIELDS["open"]),
                           tr.pick(r, tr.BAR_FIELDS["high"]),
                           tr.pick(r, tr.BAR_FIELDS["low"]),
                           tr.pick(r, tr.BAR_FIELDS["close"]), volume)
        if not c:
            continue
        saved += _save_bar(conn, code, d, o, h, l, c, volume,
                           tr.to_int(tr.pick(r, tr.BAR_FIELDS["trade_value"])), True)
        first = d if first is None or d < first else first
    if saved:
        # 지표는 증분 계산이라 과거 구간을 채웠으면 그 이후를 지우고 다시 계산
        conn.execute("DELETE FROM indicators_daily WHERE code=? AND date>=?",
                     (code, first))
        conn.commit()
        update_daily_indicators(conn, code)
    return saved


def run_range(client: KiwoomClient, codes: list[str] | None, frm: str | None,
              to: str | None, force: bool = False, limit: int | None = None) -> dict:
    conn = db.connect()
    try:
        session.refresh_trading_days(client, conn)
        cap = session.confirmable_through()
        to = min(to or cap, cap)
        if frm and frm > to:
            print(f"[{JOB}] 받을 확정일 없음 (시작 {frm} > 확정가능 {to})")
            return {"total": 0, "skipped": 0, "fetched": 0, "failed": 0}
        if not codes:
            codes = [r[0] for r in conn.execute(
                "SELECT code FROM stocks WHERE COALESCE(is_suspended,0)=0 ORDER BY code")]
        if limit:
            codes = codes[:limit]
        total = len(codes)
        print(f"[{JOB}] {total}종목, 기간 {frm or '(종목별 마지막 봉 다음)'} ~ {to}"
              + (" [force]" if force else ""))
        db.progress_set(conn, JOB, phase="running", done=0, total=total,
                        message=f"{frm or '증분'}~{to}")
        skipped = fetched = failed = 0
        for i, code in enumerate(codes, 1):
            f = frm if frm is not None else _stock_from(conn, code)
            if not force and is_complete(conn, code, f, to):
                skipped += 1
                if not conn.execute("SELECT 1 FROM period_bars WHERE code=? LIMIT 1",
                                    (code,)).fetchone():
                    rebuild_period_bars(conn, code)  # 주봉·월봉 최초 생성
            else:
                try:
                    n = fetch_range(client, conn, code, f, to)
                    rebuild_period_bars(conn, code)
                    fetched += 1
                    print(f"[{JOB}] ({i}/{total}) {code}: {n}봉 저장")
                except Exception as e:
                    failed += 1
                    print(f"[{JOB}] ({i}/{total}) {code} 실패: {e}")
            if i % 100 == 0 or i == total:
                db.progress_set(conn, JOB, done=i, total=total)
        msg = f"수집 {fetched}, 건너뜀 {skipped}, 실패 {failed}"
        db.progress_set(conn, JOB, phase="done", done=total, total=total, message=msg)
        print(f"[{JOB}] 완료 — {msg}")
        return {"total": total, "skipped": skipped, "fetched": fetched, "failed": failed}
    finally:
        conn.close()


def run_daily_batch(client: KiwoomClient, codes=None, frm=None, to=None,
                    force=False, limit=None) -> dict:
    if codes or frm or to or limit:
        return run_range(client, codes, frm, to, force, limit)
    # 기본: 전종목 증분
    from .cli import _job_done_today
    if not force and _job_done_today("daily"):
        print(f"[{JOB}] 오늘 일봉 이미 확정 완료 — 건너뜀 (다시 하려면 --force)")
        return {"skipped_all": True, "failed": 0}
    r = collect_daily_bulk(client)
    if r.get("confirmed_through") or r.get("provisional"):
        conn = db.connect()
        try:
            rebuild_all(conn)  # 주봉·월봉 (일봉 있는 전종목)
        finally:
            conn.close()
    else:
        # 휴장일·이미 확정됨: 새 봉이 없으니 주봉·월봉도 그대로
        print(f"[{JOB}] 새로 확정된 일봉 없음 — 주봉·월봉 재계산 생략")
    r["failed"] = 0
    return r
