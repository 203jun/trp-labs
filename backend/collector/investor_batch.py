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

JOB = "investor"


def run_investor_batch(client: KiwoomClient, codes=None, frm=None,
                       force=False, limit=None) -> dict:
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
        print(f"[{JOB}] {total}종목, 시작 {frm or '(증분 / 신규 ' + settings.investor_cutoff_date() + '~)'}"
              f", 확정가능 {to}" + (" [force]" if force else ""))
        db.progress_set(conn, JOB, phase="running", done=0, total=total, message="수집 중")
        skipped = fetched = failed = 0
        for i, code in enumerate(codes, 1):
            try:
                if frm and not force and is_complete(conn, code, frm, to, "investor_flows"):
                    skipped += 1
                else:
                    refetch = (frm or settings.investor_cutoff_date()) if force else frm
                    n = collect_investor_one(client, conn, code, refetch_from=refetch,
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
