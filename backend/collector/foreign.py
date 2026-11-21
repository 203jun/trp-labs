"""외국인 보유/한도 수집 — TR ka10008 (일별 이력).

수집 기간은 settings.SUPP_HISTORY_YEARS(기본 1년)로 제한.

일봉·투자자동향과 같은 확정 규칙을 따른다(`session.py`, `작업현황.md` §7-A):
당일 보유수량은 마감 후에야 확정되므로 장중 값은 is_final=0(잠정)으로 저장하고
나중에 확정값이 덮어쓴다.
"""
from .. import settings
from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient
from . import session

_UPSERT_SQL = (
    "INSERT INTO foreign_holding"
    "(code,date,poss_qty,weight,acquirable_qty,limit_qty,limit_exh_rt,"
    "is_final) VALUES(?,?,?,?,?,?,?,?) "
    "ON CONFLICT(code,date) DO UPDATE SET "
    "poss_qty=excluded.poss_qty, weight=excluded.weight, "
    "acquirable_qty=excluded.acquirable_qty, limit_qty=excluded.limit_qty, "
    "limit_exh_rt=excluded.limit_exh_rt, is_final=excluded.is_final "
    "WHERE excluded.is_final=1 OR foreign_holding.is_final=0"
)


def collect_foreign_one(client: KiwoomClient, conn, code: str,
                        refetch_from: str | None = None) -> int:
    cutoff = settings.supp_cutoff_date()
    row = conn.execute("SELECT MAX(date) AS d FROM foreign_holding WHERE code=?",
                       (code,)).fetchone()
    last_date = row["d"] or ""
    floor = session.supp_floor(conn, last_date, cutoff, refetch_from)

    if refetch_from is None and session.supp_up_to_date(
            conn, "foreign_holding", code, last_date):
        return 0

    def stop_fn(page_rows: list) -> bool:
        oldest = tr.pick(page_rows[-1], ("dt",))
        return bool(oldest) and str(oldest)[:8] <= floor

    rows = client.request_all(tr.PATH_FRGNISTT, tr.TR_FOREIGN,
                              {"stk_cd": code}, tr.FOREIGN_LIST_KEYS,
                              stop_fn=stop_fn)
    today = session.today_kst()
    past_cutoff = session.is_past_cutoff()
    saved = 0
    for r in rows:
        d = tr.pick(r, ("dt",))
        if not d:
            continue
        d = str(d)[:8]
        if d <= floor or d < cutoff:
            continue
        is_final = 1 if (d < today or past_cutoff) else 0
        conn.execute(
            _UPSERT_SQL,
            (code, d, tr.to_int(r.get("poss_stkcnt")),
             _real(r.get("wght")), tr.to_int(r.get("gain_pos_stkcnt")),
             tr.to_int(r.get("frgnr_limit")), _real(r.get("limit_exh_rt")),
             is_final))
        saved += 1
    if saved:
        conn.commit()
    return saved


def _real(v):
    s = str(v or "").replace("+", "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None
