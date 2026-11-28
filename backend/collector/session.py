"""장 세션 시각 판정 + 거래일 캘린더.

왜 필요한가:
- 일봉 종가는 '장이 끝난 뒤' 값만 확정이다. 장중에 받은 현재가를 종가로 저장하면
  틀린 값이 박히고, 그게 종가인지 잠정치인지 구분할 방법이 없다.
- '오늘 봉이 없다'와 '오늘은 휴장이었다'를 구분해야 결손일을 찾을 수 있다.
  종목별 MAX(date)를 시장 MAX(date)와 비교하는 방식은 중간에 빈 날을 못 찾는다
  (모든 종목이 최신일을 받으면 어제 결손이 영구히 숨는다).

확정 기준시각 = 20:05 KST (2026-11-28 변경, 이전 18:10).
KRX 정규장이 20:00까지로 늘었고 시간외 거래도 20:00이 마지막이다. 그 전에 받은
값은 장중 스냅샷이다. (구 체계 실측: 시간외 체결분이 빠지면 7/20 삼성전자
24,305,601 vs 확정 26,804,038 — 마감 전 값은 거래량이 모자란다.)
"""
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

# 장 마감(20:00, 시간외 포함) + 여유 5분. 배치 예약(trp-daily-batch.timer)과 같은 시각
FINAL_CUTOFF_HOUR = 20
FINAL_CUTOFF_MIN = 5

# 정규장 시작 (장전 시간외 08:30~08:40 은 일봉에 안 잡히므로 09:00 기준)
OPEN_HOUR = 9

# 거래일 캘린더 기준종목: 상장 이후 거래정지가 없는 종목이어야 한다.
CALENDAR_REF_CODE = "005930"  # 삼성전자

META_FINAL_THROUGH = "daily_final_through"  # 마지막으로 확정 완료한 거래일


def now_kst() -> datetime:
    return datetime.now(KST)


def today_kst() -> str:
    return now_kst().strftime("%Y%m%d")


def is_past_cutoff(when: datetime | None = None) -> bool:
    """그 날짜의 확정 기준시각(20:05 KST)을 지났는가."""
    w = when or now_kst()
    return (w.hour, w.minute) >= (FINAL_CUTOFF_HOUR, FINAL_CUTOFF_MIN)


def confirmable_through() -> str:
    """이 시점에 '확정 가능한' 마지막 날짜(YYYYMMDD).

    20:05 이전이면 어제까지, 지났으면 오늘까지. 휴장일 여부는 거래일
    캘린더에서 따로 걸러진다.
    """
    n = now_kst()
    if is_past_cutoff(n):
        return n.strftime("%Y%m%d")
    return (n.date() - timedelta(days=1)).strftime("%Y%m%d")


# ---------- 거래일 캘린더 ----------

def refresh_trading_days(client, conn) -> int:
    """기준종목 일봉 날짜를 trading_days 에 적재. 신규 저장 건수 반환."""
    from ..kiwoom import tr
    payload, _, _ = client.request(
        tr.PATH_CHART, tr.TR_DAILY_CHART,
        {"stk_cd": CALENDAR_REF_CODE, "base_dt": today_kst(),
         "upd_stkpc_tp": "1"})
    saved = 0
    for r in tr.pick_list(payload, tr.DAILY_LIST_KEYS):
        d = str(tr.pick(r, tr.BAR_FIELDS["date"]) or "")[:8]
        if len(d) != 8:
            continue
        cur = conn.execute(
            "INSERT OR IGNORE INTO trading_days(date) VALUES(?)", (d,))
        saved += cur.rowcount
    conn.commit()
    return saved


def in_session(conn) -> bool:
    """지금이 '오늘 봉이 아직 움직이는' 시간인가.

    오늘이 거래일이고 09:00 ~ 20:05(KST) 사이일 때만 True. 자정에 수집기가
    돌 때 잠정 봉을 쓰지 않게 하려고 시각만이 아니라 거래일까지 본다.
    """
    n = now_kst()
    if is_past_cutoff(n) or n.hour < OPEN_HOUR:
        return False
    row = conn.execute("SELECT 1 FROM trading_days WHERE date=?",
                       (n.strftime("%Y%m%d"),)).fetchone()
    return row is not None


def trading_days_in(conn, start: str, end: str) -> list[str]:
    """start < date <= end 인 거래일 목록 (오름차순)."""
    return [r[0] for r in conn.execute(
        "SELECT date FROM trading_days WHERE date>? AND date<=? ORDER BY date",
        (start, end))]


def last_trading_day(conn, upto: str) -> str | None:
    row = conn.execute(
        "SELECT MAX(date) FROM trading_days WHERE date<=?", (upto,)).fetchone()
    return row[0] if row and row[0] else None


def final_through(conn) -> str:
    """마지막으로 확정 완료한 거래일. 없으면 확정된 일봉의 최대 날짜로 추정."""
    from .. import db
    v = db.meta_get(conn, META_FINAL_THROUGH)
    if v:
        return v
    row = conn.execute(
        "SELECT MAX(date) FROM daily_bars WHERE is_final=1").fetchone()
    return (row[0] if row and row[0] else "00000000")


def set_final_through(conn, day: str) -> None:
    from .. import db
    if day > final_through(conn):
        db.meta_set(conn, META_FINAL_THROUGH, day)
        conn.commit()


def prev_day(day: str) -> str:
    """day 하루 전 (재수집 하한 계산용, 거래일 아니어도 무해)."""
    return (datetime.strptime(day, "%Y%m%d")
            - timedelta(days=1)).strftime("%Y%m%d")


# ---------- 보조 수집기(투자자동향·외국인보유) 공통 ----------
# 이들도 일봉과 같은 성질을 갖는다: 당일 값은 장중 내내 바뀌고 마감 후 확정된다.

def supp_floor(conn, last_date: str, cutoff: str,
               refetch_from: str | None) -> str:
    """이 값 이하 날짜는 확정된 것으로 보고 다시 쓰지 않는다.

    확정 지점(final_through) 이후는 매번 다시 받는다 — 장중에 잠정으로 박힌
    행을 확정값으로 덮기 위해서다.
    """
    if refetch_from:
        return prev_day(refetch_from)
    if not last_date:
        return cutoff
    return min(last_date, final_through(conn))


def supp_up_to_date(conn, table: str, code: str, last_date: str) -> bool:
    """그 종목이 확정 최신일까지 '확정 상태로' 채워져 있으면 True (API 스킵).

    잠정(is_final=0) 행이 남아 있으면 최신이어도 False — 확정값으로 바꿔야 한다.
    """
    if not last_date:
        return False
    through = final_through(conn)
    if last_date < through:
        return False
    row = conn.execute(
        f"SELECT COUNT(*) FROM {table} WHERE code=? AND is_final=0", (code,)
    ).fetchone()
    return row[0] == 0


def pending_final_days(conn) -> list[str]:
    """아직 확정하지 못한 거래일 목록 (오름차순).

    '마지막 확정일' 다음부터 '지금 확정 가능한 마지막 거래일'까지의 거래일.
    며칠 PC를 꺼놨어도 여기에 전부 잡힌다.
    """
    through = confirmable_through()
    last = last_trading_day(conn, through)
    if not last:
        return []
    return trading_days_in(conn, final_through(conn), last)
