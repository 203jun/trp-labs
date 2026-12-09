"""투자자별 매수·매도 금액 수집 — TR ka10059 (조회 전용) 를 매수(trde_tp=1)·매도(trde_tp=2)로 두 번 부른다.

investor_flows(순매수)와 같은 확정 규칙: 확정 기준시각 전에 받은 당일 값은 is_final=0(잠정),
나중에 확정값이 덮어쓴다. 금액 단위 백만원, 매도는 양수로 저장 (매수 - 매도 = 순매수).
수집 대상은 주도섹터 관련 종목만 (gross_codes) — 전종목이면 종목당 2콜이라 2시간이 넘는다.
"""
from .. import settings
from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient
from . import session
from .investor import FLOW_MAP

SUBJ = list(FLOW_MAP)
_COLS = [f"b_{k}" for k in SUBJ] + [f"s_{k}" for k in SUBJ]
_UPSERT_SQL = (
    f"INSERT INTO investor_gross(code,date,{','.join(_COLS)},is_final) "
    f"VALUES({','.join('?' * (len(_COLS) + 3))}) "
    "ON CONFLICT(code,date) DO UPDATE SET "
    + ", ".join(f"{c}=excluded.{c}" for c in _COLS) + ", is_final=excluded.is_final "
    "WHERE excluded.is_final=1 OR investor_gross.is_final=0"
)


def gross_codes(conn) -> list[str]:
    """확정 구성종목(제외 아님) + 최신 키움 테마 스냅숏 종목 중 거래정지 아닌 종목."""
    snap = conn.execute("SELECT MAX(date) FROM sector_kw_members").fetchone()[0]
    rows = conn.execute(
        "SELECT code FROM sector_members WHERE cls!='exclude' "
        "UNION SELECT code FROM sector_kw_members WHERE date=?", (snap or "",)).fetchall()
    want = {r[0] for r in rows}
    live = {r[0] for r in conn.execute("SELECT code FROM stocks WHERE COALESCE(is_suspended,0)=0")}
    return sorted(want & live)


def collect_gross_one(client: KiwoomClient, conn, code: str,
                      refetch_from: str | None = None, cutoff: str | None = None) -> int:
    cutoff = cutoff or settings.investor_cutoff_date()
    if refetch_from and refetch_from < cutoff:
        cutoff = refetch_from
    last_date = conn.execute("SELECT MAX(date) FROM investor_gross WHERE code=?",
                             (code,)).fetchone()[0] or ""
    floor = session.supp_floor(conn, last_date, cutoff, refetch_from)
    if refetch_from is None and session.supp_up_to_date(conn, "investor_gross", code, last_date):
        return 0

    def stop_fn(page_rows: list) -> bool:
        oldest = tr.pick(page_rows[-1], ("dt",))
        return bool(oldest) and str(oldest)[:8] <= floor

    today = session.today_kst()
    got: dict[str, dict] = {}
    for side, tp in (("b", "1"), ("s", "2")):
        body = {"dt": today, "stk_cd": code, "amt_qty_tp": "1", "trde_tp": tp, "unit_tp": "1000"}
        for r in client.request_all(tr.PATH_STKINFO, tr.TR_INVESTOR, body,
                                    tr.INVESTOR_LIST_KEYS, stop_fn=stop_fn):
            d = tr.pick(r, ("dt",))
            if not d:
                continue
            d = str(d)[:8]
            if d <= floor or d < cutoff:
                continue
            row = got.setdefault(d, {})
            for k, src in FLOW_MAP.items():
                row[f"{side}_{k}"] = abs(tr.to_int(r.get(src)) or 0)
    past_cutoff = session.is_past_cutoff()
    saved = 0
    for d, row in got.items():
        if not all(c in row for c in _COLS):   # 매수·매도 한쪽만 온 날은 저장하지 않음
            continue
        is_final = 1 if (d < today or past_cutoff) else 0
        conn.execute(_UPSERT_SQL, (code, d, *[row[c] for c in _COLS], is_final))
        saved += 1
    if saved:
        conn.commit()
    return saved
