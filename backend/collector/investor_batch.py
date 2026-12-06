"""투자자별 매매동향 배치 (ka10059, 서버 예약 실행용).

- 기본(옵션 없음): 전종목 증분. 확정 최신일까지 확정 상태로 있는 종목은 API 없이 건너뜀.
  처음 받는 종목은 settings.INVESTOR_HISTORY_DAYS(기본 90일)치.
- --code: 그 종목만. --from: 그 날짜부터(그 기간이 이미 다 있으면 건너뜀).
- --force: 이미 있어도 다시 받기(--from 없으면 90일 전부터).
다종목 TR 이 없어 종목당 1콜 → 전종목 약 1시간.
"""
from .. import db, settings
from ..kiwoom.client import KiwoomClient
from . import session
from .daily_batch import is_complete
from .investor import collect_investor_one


def run_investor_batch(client: KiwoomClient, codes=None, frm=None,
                       force=False, limit=None) -> dict:
    return run_per_stock_batch(client, "investor", "investor_flows", collect_investor_one,
                               settings.investor_cutoff_date, codes, frm, force, limit)


def run_per_stock_batch(client: KiwoomClient, JOB: str, table: str, collect_one,
                        cutoff_fn, codes=None, frm=None, force=False, limit=None) -> dict:
    """종목당 1콜 일별 배치 공용(투자자동향·공매도). collect_one(client, conn, code,
    refetch_from=, cutoff=) -> 저장 건수. 기간 전체가 확정으로 있으면 스킵."""
    conn = db.connect()
    try:
        session.refresh_trading_days(client, conn)
        to = session.last_trading_day(conn, session.confirmable_through()) or ""
        if not codes:
            codes = [r[0] for r in conn.execute(
                "SELECT code FROM stocks WHERE COALESCE(is_suspended,0)=0 ORDER BY code")]
        if limit:
            codes = codes[:limit]
        total = len(codes)
        print(f"[{JOB}] {total}종목, 시작 {frm or '(증분 / 신규 ' + cutoff_fn() + '~)'}"
              f", 확정가능 {to}" + (" [force]" if force else ""))
        db.progress_set(conn, JOB, phase="running", done=0, total=total, message="수집 중")
        skipped = fetched = failed = 0
        for i, code in enumerate(codes, 1):
            try:
                if frm and not force and is_complete(conn, code, frm, to, table):
                    skipped += 1
                else:
                    refetch = (frm or cutoff_fn()) if force else frm
                    n = collect_one(client, conn, code, refetch_from=refetch,
                                             cutoff=frm)
                    if n:
                        fetched += 1
                        print(f"[{JOB}] ({i}/{total}) {code}: {n}일 저장")
                    else:
                        skipped += 1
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


def run_investor_gross_batch(client: KiwoomClient, codes=None, frm=None,
                             force=False, limit=None) -> dict:
    """주체별 매수·매도 금액 (주도섹터 관련 종목만, 종목당 2콜)."""
    from .investor_gross import collect_gross_one, gross_codes
    if not codes:
        conn = db.connect()
        try:
            codes = gross_codes(conn)
        finally:
            conn.close()
        if not codes:
            print("[investor_gross] 대상 종목 없음 (키움 테마 스냅숏·확정 구성종목이 아직 없음) — 건너뜀")
            return {"total": 0, "skipped": 0, "fetched": 0, "failed": 0}
    return run_per_stock_batch(client, "investor_gross", "investor_gross", collect_gross_one,
                               settings.investor_cutoff_date, codes, frm, force, limit)
