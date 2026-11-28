"""투자자별 매매동향 수집 — TR ka10059 (일별 순매수 이력).

최초 수집 기간은 settings.INVESTOR_HISTORY_DAYS(기본 90일). 이후는 마지막 수집일
다음부터 이어서 쌓는다(오래된 행을 지우지 않음). 배치 진입점은 investor_batch.py.

일봉과 같은 확정 규칙을 따른다(`session.py`, `작업현황.md` §7-A):
당일 순매수는 장중 내내 바뀌고 마감 후에야 확정되므로, 확정 기준시각(20:05 KST)
전에 받은 값은 is_final=0(잠정)으로 저장하고 나중에 확정값이 덮어쓴다.
과거 버그: `d <= floor` 스킵 + INSERT OR IGNORE 라서 장중에 한 번 박히면 영원히
고쳐지지 않았다(2026-07-13은 전종목의 67%가 순매수 0으로 굳었다).
"""
from .. import settings
from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient
from . import session

# ka10059 순매수 필드 → investor_flows 컬럼
FLOW_MAP = {
    "individual": "ind_invsr", "foreign_": "frgnr_invsr", "institution": "orgn",
    "fin_invest": "fnnc_invt", "insurance": "insrnc", "trust": "invtrt",
    "etc_fin": "etc_fnnc", "bank": "bank", "pension": "penfnd_etc",
    "private_fund": "samo_fund", "nation": "natn", "etc_corp": "etc_corp",
    "dom_foreign": "natfor",
}


_UPSERT_SQL = (
    "INSERT INTO investor_flows"
    "(code,date,close,change_rate,volume,trade_value,"
    "individual,foreign_,institution,fin_invest,insurance,trust,"
    "etc_fin,bank,pension,private_fund,nation,etc_corp,dom_foreign,is_final) "
    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
    "ON CONFLICT(code,date) DO UPDATE SET "
    "close=excluded.close, change_rate=excluded.change_rate, "
    "volume=excluded.volume, trade_value=excluded.trade_value, "
    "individual=excluded.individual, foreign_=excluded.foreign_, "
    "institution=excluded.institution, fin_invest=excluded.fin_invest, "
    "insurance=excluded.insurance, trust=excluded.trust, "
    "etc_fin=excluded.etc_fin, bank=excluded.bank, pension=excluded.pension, "
    "private_fund=excluded.private_fund, nation=excluded.nation, "
    "etc_corp=excluded.etc_corp, dom_foreign=excluded.dom_foreign, "
    "is_final=excluded.is_final "
    # 확정값은 항상 덮어쓰고, 잠정값은 기존이 잠정일 때만 덮어쓴다
    "WHERE excluded.is_final=1 OR investor_flows.is_final=0"
)


def collect_investor_one(client: KiwoomClient, conn, code: str,
                         refetch_from: str | None = None,
                         cutoff: str | None = None) -> int:
    """refetch_from(포함) 이후는 있어도 다시 받는다. cutoff = 수집 하한(기본 90일 전)."""
    cutoff = cutoff or settings.investor_cutoff_date()
    if refetch_from and refetch_from < cutoff:
        cutoff = refetch_from  # 복구 요청이 더 과거면 하한도 그만큼 내린다
    row = conn.execute("SELECT MAX(date) AS d FROM investor_flows WHERE code=?",
                       (code,)).fetchone()
    last_date = row["d"] or ""
    floor = session.supp_floor(conn, last_date, cutoff, refetch_from)

    # 확정된 최신일까지 이미 확정 상태로 있으면 API 호출 없이 스킵
    if refetch_from is None and session.supp_up_to_date(
            conn, "investor_flows", code, last_date):
        return 0

    def stop_fn(page_rows: list) -> bool:
        # 응답은 최신→과거 순. 페이지 최과거가 floor 이하면 더 받을 필요 없음
        oldest = tr.pick(page_rows[-1], ("dt",))
        return bool(oldest) and str(oldest)[:8] <= floor

    body = {"dt": session.today_kst(), "stk_cd": code,
            "amt_qty_tp": "1", "trde_tp": "0", "unit_tp": "1000"}
    rows = client.request_all(tr.PATH_STKINFO, tr.TR_INVESTOR, body,
                              tr.INVESTOR_LIST_KEYS, stop_fn=stop_fn)
    today = session.today_kst()
    past_cutoff = session.is_past_cutoff()
    saved = 0
    for r in rows:
        d = tr.pick(r, ("dt",))
        if not d:
            continue
        d = str(d)[:8]
        # 확정된 과거분(floor 이하) 또는 수집 하한 이전은 건너뜀
        if d <= floor or d < cutoff:
            continue
        # 당일 순매수는 마감 후에야 확정된다
        is_final = 1 if (d < today or past_cutoff) else 0
        cols = {k: tr.to_int(r.get(src)) for k, src in FLOW_MAP.items()}
        conn.execute(
            _UPSERT_SQL,
            (code, d, abs(tr.to_int(r.get("cur_prc"))),
             _rate(r.get("flu_rt")), tr.to_int(r.get("acc_trde_qty")),
             tr.to_int(r.get("acc_trde_prica")),
             cols["individual"], cols["foreign_"], cols["institution"],
             cols["fin_invest"], cols["insurance"], cols["trust"],
             cols["etc_fin"], cols["bank"], cols["pension"],
             cols["private_fund"], cols["nation"], cols["etc_corp"],
             cols["dom_foreign"], is_final))
        saved += 1
    if saved:
        conn.commit()
    return saved


def _rate(v):
    s = str(v or "").replace("+", "").replace(",", "").strip()
    try:
        return float(s) / 100  # flu_rt 는 100배 정수(+822 = 8.22%)
    except ValueError:
        return None
