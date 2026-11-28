"""투자자동향·외국인보유 구간 강제 재확정 (복구용).

일봉의 `daily-batch --from 날짜 --force` 와 같은 역할. 장중에 잠정치가 박혀 굳은 구간을
API 확정값으로 덮어쓴다.

오염 예: 2026-07-13 투자자동향은 전종목의 67%가 순매수 (0,0,0) 으로 굳었고,
07-24 는 43%가 장중 부분값이었다(SK하이닉스 거래량 108,089 vs 확정 167,707).
"""
from .. import db
from ..kiwoom.client import KiwoomClient
from .foreign import collect_foreign_one
from .investor import collect_investor_one

JOBS = {
    "investor": (collect_investor_one, "investor_flows"),
    "foreign": (collect_foreign_one, "foreign_holding"),
}


def repair_supp(client: KiwoomClient, from_date: str,
                jobs: tuple[str, ...] = ("investor", "foreign"),
                conn=None) -> dict:
    own = conn is None
    if own:
        conn = db.connect()
    try:
        codes = [r["code"] for r in conn.execute(
            "SELECT code FROM stocks ORDER BY code")]
        out = {}
        for job in jobs:
            fn, table = JOBS[job]
            total = len(codes)
            print(f"[{job}-repair] {from_date} 이후 {total}종목 재확정 시작")
            db.progress_set(conn, job, phase="running", done=0, total=total,
                            message=f"{from_date} 이후 복구")
            ok = 0
            for i, code in enumerate(codes):
                try:
                    if fn(client, conn, code, refetch_from=from_date):
                        ok += 1
                except Exception as e:
                    print(f"[{job}-repair] {code} 실패: {e}")
                if i % 100 == 0:
                    db.progress_set(conn, job, done=i, total=total,
                                    message=f"복구 {i}/{total}")
            db.progress_set(conn, job, phase="done", done=total, total=total,
                            message=f"복구 {ok}종목")
            print(f"[{job}-repair] 완료: {ok}/{total}종목 갱신")
            out[job] = ok
        return out
    finally:
        if own:
            conn.close()
