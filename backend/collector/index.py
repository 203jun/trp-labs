"""코스피·코스닥 지수 일봉 + 시장별 거래대금 합 — 시장분석 지수 차트용 (저녁 배치 '지수' 단계, 2026-12-20).

- 지수 일봉(시가·고가·저가·종가): 네이버 공개 주소(m.stock.naver.com/api/index/{KOSPI|KOSDAQ}/price, 키 불필요)
  → sector_bench (주도섹터가 쓰던 표·함수 sector.data.update_bench 를 그대로 씀). 처음엔 INDEX_DAYS 거래일, 그 뒤 증분.
- 거래대금: 네이버 지수 응답엔 없어서, 우리 일봉(daily_bars, 키움 수집분 확정 봉)을 stocks.market 별로 더해 index_tv 에.
  없는 날짜만 계산하고 마지막 날은 늘 다시(장중 잠정치였을 수 있음).
키움을 쓰지 않는다.
"""
from datetime import datetime, timedelta, timezone

from .. import db
from ..sector.data import update_bench

INDEX_DAYS = 2500        # 처음 받을 지수 일봉 수 (약 10년)
KST = timezone(timedelta(hours=9))


def update_tv(conn) -> int:
    """시장별 거래대금 합: index_tv 에 없는 날짜(+ 마지막 날)만 daily_bars 로 계산."""
    last = conn.execute("SELECT MAX(date) FROM index_tv").fetchone()[0]
    start = last or "00000000"          # 마지막 날부터 다시 (그날은 덮어씀)
    rows = conn.execute(
        "SELECT s.market, d.date, SUM(d.trade_value), COUNT(*) FROM daily_bars d JOIN stocks s ON s.code=d.code "
        "WHERE d.date>=? AND d.is_final=1 AND s.market IN ('KOSPI','KOSDAQ') GROUP BY d.date, s.market",
        (start,)).fetchall()
    conn.executemany("INSERT OR REPLACE INTO index_tv(code, date, tv, n) VALUES(?,?,?,?)",
                     [(m, d, tv or 0, n) for m, d, tv, n in rows])
    return len(rows)


def collect_index(days: int = INDEX_DAYS) -> dict:
    conn = db.connect()
    try:
        db.progress_set(conn, "index", phase="running", done=0, total=2, message="지수 일봉 받는 중 (네이버)")
        conn.commit()
        try:
            bench = update_bench(conn, days)
            db.progress_set(conn, "index", done=1, total=2, message="시장별 거래대금 계산 중")
            conn.commit()
            tv = update_tv(conn)
            conn.commit()
        except Exception as e:
            db.progress_set(conn, "index", phase="error", message=str(e)[:200])
            conn.commit()
            raise
        last = {c: conn.execute("SELECT MAX(date) FROM sector_bench WHERE code=?", (c,)).fetchone()[0]
                for c in ("KOSPI", "KOSDAQ")}
        msg = (f"지수 일봉 코스피 {bench.get('KOSPI', 0)}·코스닥 {bench.get('KOSDAQ', 0)}건 받음 "
               f"(마지막 {last['KOSPI']}), 거래대금 {tv}건")
        db.progress_set(conn, "index", phase="done", done=2, total=2, message=msg)
        conn.commit()
        print(f"[index-batch] {msg}")
        return {"bench": bench, "tv": tv, "last": last}
    finally:
        conn.close()
