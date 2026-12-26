"""공매도 추이 수집 — TR ka10014 (일별 공매도량·비중·거래대금·평균가).

최초 수집 기간은 settings.SHORT_HISTORY_DAYS(기본 90일), 이후 마지막 수집일 다음부터 쌓는다.
투자자동향과 같은 확정 규칙(session.py): 확정 기준시각(20:05 KST) 전에 받은 당일 값은
is_final=0, 확정값이 덮어쓴다. 배치 진입점은 short_batch.py.

ovr_shrts_qty 는 '조회 시작일부터의 누적합'이라(잔고 아님) 저장하지 않는다.
"""
from datetime import datetime, timedelta

from .. import settings
from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient
from . import session

_UPSERT_SQL = (
    "INSERT INTO short_selling(code,date,close,change_rate,volume,short_qty,"
    "short_weight,short_value,short_avg,is_final) VALUES(?,?,?,?,?,?,?,?,?,?) "
    "ON CONFLICT(code,date) DO UPDATE SET close=excluded.close, "
    "change_rate=excluded.change_rate, volume=excluded.volume, "
    "short_qty=excluded.short_qty, short_weight=excluded.short_weight, "
    "short_value=excluded.short_value, short_avg=excluded.short_avg, "
    "is_final=excluded.is_final "
    "WHERE excluded.is_final=1 OR short_selling.is_final=0"
)


def _float(v):
    s = str(v or "").replace("+", "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def collect_short_one(client: KiwoomClient, conn, code: str,
                      refetch_from: str | None = None,
                      cutoff: str | None = None) -> int:
    """refetch_from(포함) 이후는 있어도 다시 받는다. cutoff = 수집 하한(기본 90일 전)."""
    cutoff = cutoff or settings.short_cutoff_date()
    if refetch_from and refetch_from < cutoff:
        cutoff = refetch_from
    last = conn.execute("SELECT MAX(date) FROM short_selling WHERE code=?",
                        (code,)).fetchone()[0] or ""
    # 공매도가 없던 날은 줄이 없으므로, 조회해 본 날(short_checked)까지 있는 것으로 본다 (2026-12-26)
    chk = conn.execute("SELECT through FROM short_checked WHERE code=?", (code,)).fetchone()
    if chk and chk[0] > last:
        last = chk[0]
    if refetch_from is None and session.supp_up_to_date(conn, "short_selling", code, last):
        return 0  # 확정 최신일까지 확정 상태로 있음(또는 조회해 봤는데 공매도 없음) → API 스킵
    if refetch_from:
        start = refetch_from
    elif not last:
        start = cutoff  # 처음 받는 종목
    else:
        # 확정 지점(final_through) 이후는 매번 다시 받는다 — 잠정값을 확정값으로 덮기 위해
        floor = session.supp_floor(conn, last, cutoff, None)
        nxt = (datetime.strptime(floor, "%Y%m%d") + timedelta(days=1)).strftime("%Y%m%d")
        start = max(cutoff, nxt)
    today = session.today_kst()
    rows = client.request_all(
        tr.PATH_SHSA, tr.TR_SHORT,
        {"stk_cd": code, "tm_tp": "1", "strt_dt": start, "end_dt": today},
        tr.SHORT_LIST_KEYS)
    past_cutoff = session.is_past_cutoff()
    saved = 0
    for r in rows:
        d = str(r.get("dt") or "")[:8]
        if len(d) != 8 or d < start or d > today:
            continue
        is_final = 1 if (d < today or past_cutoff) else 0
        conn.execute(_UPSERT_SQL, (
            code, d, abs(tr.to_int(r.get("close_pric"))), _float(r.get("flu_rt")),
            tr.to_int(r.get("trde_qty")), tr.to_int(r.get("shrts_qty")),
            _float(r.get("trde_wght")), tr.to_int(r.get("shrts_trde_prica")) * 1000,
            tr.to_int(r.get("shrts_avg_pric")), is_final))
        saved += 1
    through = session.final_through(conn)            # 조회 성공 = 확정 최신일까지 확인함 (그날 줄이 없으면 공매도 없음)
    if through and through != "00000000":
        conn.execute("INSERT INTO short_checked(code, through) VALUES(?,?) "
                         "ON CONFLICT(code) DO UPDATE SET through=MAX(through, excluded.through)", (code, through))
    conn.commit()
    return saved
