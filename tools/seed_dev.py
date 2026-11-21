"""개발용 가짜 데이터 시드 (키움 API 키 없이 화면 개발용).

실행:  python -m tools.seed_dev        # TEST 종목 3개 + 일봉 400개씩 생성
       python -m tools.seed_dev clean  # TEST 종목 데이터 삭제

실데이터 수집 전에 반드시 clean 할 것 (코드가 TEST로 시작해 실종목과 안 섞임).
"""
import random
import sys

from backend import db
from backend.collector.indicators import update_daily_indicators

SEED_STOCKS = [
    ("TEST01", "테스트전자", "KOSPI", 62000),
    ("TEST02", "테스트하이닉스", "KOSPI", 180000),
    ("TEST03", "테스트바이오", "KOSDAQ", 45000),
]


def gen_daily(code: str, start_price: int, n: int = 400):
    rng = random.Random(hash(code) & 0xFFFF)
    from datetime import date, timedelta
    bars = []
    d = date.today() - timedelta(days=int(n * 1.5))
    close = start_price
    while len(bars) < n:
        d += timedelta(days=1)
        if d.weekday() >= 5:  # 주말 제외
            continue
        drift = rng.gauss(0.0005, 0.025)
        o = int(close * (1 + rng.gauss(0, 0.008)))
        c = int(close * (1 + drift))
        h = max(o, c) + int(close * abs(rng.gauss(0, 0.01)))
        l = min(o, c) - int(close * abs(rng.gauss(0, 0.01)))
        v = rng.randint(100_000, 3_000_000)
        bars.append((code, d.strftime("%Y%m%d"), o, h, l, max(c, 100), v,
                     v * ((o + c) // 2)))
        close = max(c, 100)
    return bars


def main():
    db.init_db()
    conn = db.connect()
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "clean":
            for table in ("stocks", "daily_bars", "indicators_daily"):
                conn.execute(f"DELETE FROM {table} WHERE code LIKE 'TEST%'")
            conn.commit()
            print("TEST 데이터 삭제 완료")
            return
        for code, name, market, price in SEED_STOCKS:
            conn.execute(
                "INSERT OR REPLACE INTO stocks VALUES(?,?,?,datetime('now'))",
                (code, name, market))
            conn.execute("DELETE FROM daily_bars WHERE code=?", (code,))
            conn.execute("DELETE FROM indicators_daily WHERE code=?", (code,))
            conn.executemany(
                "INSERT INTO daily_bars(code,date,open,high,low,close,volume,"
                "trade_value) VALUES(?,?,?,?,?,?,?,?)", gen_daily(code, price))
            conn.commit()
            n = update_daily_indicators(conn, code)
            print(f"{code} {name}: 일봉 400개 + 지표 {n}개 생성")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
