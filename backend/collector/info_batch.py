"""기본정보 배치 (ka10001 — 시총·PER·PBR·EPS·BPS·ROE·주식수, 서버 예약 실행용).

재무값(EPS·BPS·ROE·주식수)은 분기마다만 바뀌므로 매일 전종목을 받지 않는다.
- 기본: 스냅샷이 없거나 TRP_INFO_REFRESH_DAYS(5)일보다 오래된 종목만, 오래된 순으로
  하루 최대 '전체 ÷ 5' 종목 → 5일에 한 바퀴, 매일 약 800콜(15분 안팎)로 고르게 분산.
  아직 한 번도 받지 않은 종목은 상한과 무관하게 모두 받는다(최초 수집).
- 시총·PER·PBR 은 현재가에 따라 매일 바뀌지만, 화면(종목 헤더)이 최신 종가로 다시 계산한다.
- --code(그 종목만) / --force(오늘 받았어도 다시) / --limit N.
"""
import math

from .. import db, settings
from ..kiwoom.client import KiwoomClient
from . import session
from .fundamentals import collect_info_one

JOB = "info"


def run_info_batch(client: KiwoomClient, codes=None, force=False, limit=None) -> dict:
    conn = db.connect()
    try:
        days = settings.INFO_REFRESH_DAYS
        if codes:
            targets = list(codes)
        else:
            active = [r[0] for r in conn.execute(
                "SELECT code FROM stocks WHERE COALESCE(is_suspended,0)=0 ORDER BY code")]
            last = {r[0]: r[1] for r in conn.execute(
                "SELECT code, MAX(date) FROM stock_info WHERE is_final=1 GROUP BY code")}
            from datetime import date, timedelta
            thr = (date.today() - timedelta(days=days)).strftime("%Y%m%d")
            never = [c for c in active if c not in last]
            stale = sorted((c for c in active if c in last and last[c] < thr), key=lambda c: last[c])
            cap = math.ceil(len(active) / max(days, 1))
            targets = never + stale[:max(cap - len(never), 0)]
            print(f"[info] 대상 {len(targets)}종목 (미수집 {len(never)}, {days}일 지난 {len(stale)}중 "
                  f"오래된 순, 하루 상한 {cap})")
        if limit:
            targets = targets[:limit]
        total = len(targets)
        db.progress_set(conn, JOB, phase="running", done=0, total=total, message="수집 중")
        fetched = skipped = failed = 0
        for i, code in enumerate(targets, 1):
            try:
                n = collect_info_one(client, conn, code, 0, force=force)
                fetched += n
                skipped += 0 if n else 1
            except Exception as e:
                failed += 1
                print(f"[info] ({i}/{total}) {code} 실패: {e}")
            if i % 100 == 0 or i == total:
                db.progress_set(conn, JOB, done=i, total=total)
                print(f"[info] ({i}/{total})")
        msg = f"수집 {fetched}, 건너뜀 {skipped}, 실패 {failed}"
        db.progress_set(conn, JOB, phase="done", done=total, total=total, message=msg)
        print(f"[info] 완료 — {msg}")
        return {"total": total, "fetched": fetched, "skipped": skipped, "failed": failed}
    finally:
        conn.close()
