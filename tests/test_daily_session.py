"""일봉 확정 판정 검증 (API 키 불필요).

'언제 수집을 돌려도 종가를 빠뜨리지 않는가'가 이 파일이 지키는 성질이다.
과거 버그: 종목별 MAX(date)를 시장 MAX(date)와 비교해 결손일을 찾았기 때문에,
어제를 빠뜨린 채 오늘 봉이 들어오면 어제가 영구히 숨었다.

실행: python -m tests.test_daily_session
"""
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from backend.collector import session

SCHEMA = Path(__file__).resolve().parent.parent / "db" / "schema.sql"

# 2026-07-20(월) ~ 07-24(금), 07-27(월) ~ 07-28(화)
DAYS = ["20260720", "20260721", "20260722", "20260723", "20260724",
        "20260727", "20260728"]


def make_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.executemany("INSERT INTO trading_days(date) VALUES(?)",
                     [(d,) for d in DAYS])
    conn.commit()
    return conn


def at(when: str):
    """session.now_kst 를 고정 시각으로 바꾼다. 'YYYYMMDD HH:MM'."""
    fixed = datetime.strptime(when, "%Y%m%d %H:%M").replace(tzinfo=session.KST)
    session.now_kst = lambda: fixed  # type: ignore[assignment]


def set_through(conn, day: str):
    conn.execute("INSERT INTO meta(key,value) VALUES(?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (session.META_FINAL_THROUGH, day))
    conn.commit()


def check(label: str, got, want) -> bool:
    ok = got == want
    print(f"  {'OK ' if ok else '실패'} {label}: {got}"
          + ("" if ok else f"  (기대: {want})"))
    return ok


def main() -> int:
    real_now = session.now_kst
    conn = make_db()
    fails = 0
    try:
        print("[1] 금요일 장중(15:00) - 오늘은 아직 확정 대상이 아니다")
        at("20260724 15:00")
        set_through(conn, "20260723")
        fails += not check("pending", session.pending_final_days(conn), [])
        fails += not check("in_session", session.in_session(conn), True)

        print("[1-1] 정규장 연장 구간(19:00) - 아직 장중, 확정 대상 아님")
        at("20260724 19:00")
        fails += not check("pending", session.pending_final_days(conn), [])
        fails += not check("in_session", session.in_session(conn), True)

        print("[2] 금요일 마감 후(20:30) - 오늘을 확정해야 한다")
        at("20260724 20:30")
        fails += not check("pending", session.pending_final_days(conn),
                           ["20260724"])
        fails += not check("in_session", session.in_session(conn), False)

        print("[3] 주말에 실행 - 금요일이 여전히 확정 대상")
        at("20260726 11:00")
        fails += not check("pending", session.pending_final_days(conn),
                           ["20260724"])
        fails += not check("in_session", session.in_session(conn), False)

        print("[4] 며칠 껐다가 화요일 밤에 실행 - 빠진 날이 모두 잡혀야 한다")
        at("20260728 21:00")
        set_through(conn, "20260722")
        fails += not check("pending", session.pending_final_days(conn),
                           ["20260723", "20260724", "20260727", "20260728"])

        print("[5] 화요일 장중(10:00) - 월요일은 확정 대상, 화요일은 아니다")
        at("20260728 10:00")
        set_through(conn, "20260724")
        fails += not check("pending", session.pending_final_days(conn),
                           ["20260727"])

        print("[6] 확정 끝난 뒤 재실행 - 할 일이 없어야 한다 (중복 수집 방지)")
        at("20260728 21:00")
        set_through(conn, "20260728")
        fails += not check("pending", session.pending_final_days(conn), [])

        print("[7] 09:00 이전(08:00)은 장중이 아니다 - 잠정 저장 금지")
        at("20260728 08:00")
        fails += not check("in_session", session.in_session(conn), False)

        print("[8] 휴장일(토요일) 장중 시간대도 장중이 아니다")
        at("20260725 11:00")
        fails += not check("in_session", session.in_session(conn), False)

        # 투자자동향·외국인보유도 같은 확정 규칙을 쓴다 (supp_floor/supp_up_to_date)
        print("[9] 보조수집기: 확정 지점 이후는 매번 다시 받는다")
        at("20260728 21:00")
        set_through(conn, "20260724")
        # 마지막 저장일이 확정 지점보다 뒤 = 그 사이는 잠정일 수 있다
        fails += not check("supp_floor(최신=0728)",
                           session.supp_floor(conn, "20260728", "20250101", None),
                           "20260724")
        fails += not check("supp_floor(최신=0722)",
                           session.supp_floor(conn, "20260722", "20250101", None),
                           "20260722")
        fails += not check("supp_floor(신규종목)",
                           session.supp_floor(conn, "", "20250101", None),
                           "20250101")
        fails += not check("supp_floor(강제복구)",
                           session.supp_floor(conn, "20260728", "20250101",
                                              "20260713"),
                           "20260712")

        print("[10] 보조수집기: 잠정 행이 남아 있으면 최신이어도 스킵 안 함")
        conn.execute("INSERT INTO investor_flows(code,date,is_final) "
                     "VALUES('TESTAA','20260724',0)")
        conn.execute("INSERT INTO investor_flows(code,date,is_final) "
                     "VALUES('TESTBB','20260724',1)")
        conn.commit()
        fails += not check("잠정 있음 → 재수집",
                           session.supp_up_to_date(conn, "investor_flows",
                                                   "TESTAA", "20260724"), False)
        fails += not check("확정만 있음 → 스킵",
                           session.supp_up_to_date(conn, "investor_flows",
                                                   "TESTBB", "20260724"), True)
    finally:
        session.now_kst = real_now  # type: ignore[assignment]
        conn.close()

    print(f"\n{'전부 통과' if not fails else str(fails) + '건 실패'}")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
