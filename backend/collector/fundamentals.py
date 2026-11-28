"""주식 기본정보 스냅샷 수집 — TR ka10001 (PER/PBR/시총/외국인소진율 등).

키움은 이 값들을 '현재 스냅샷'으로만 주므로 오늘 날짜로 하루 1건씩 누적한다.
(과거 이력 소급 불가 → 오늘부터 매일 쌓아 이력을 만든다.)
"""
from datetime import date

from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient
from . import session


def _num(v):
    return tr.to_int(v)


def _real(v):
    if v is None:
        return None
    s = str(v).replace(",", "").replace("+", "").strip()
    if not s or s == "-":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def collect_info_one(client: KiwoomClient, conn, code: str,
                     refresh_days: int = 0, force: bool = False) -> int:
    """기본정보 스냅샷 수집.

    refresh_days<=0 (온디맨드/조회): 오늘 확정 스냅샷 있으면 스킵.
    refresh_days>0 (나이틀리 배치): 최근 N일 내 확정 스냅샷 있으면 스킵 → 속도↑
      (EPS/BPS/ROE 등 재무값은 분기마다만 바뀌므로 매일 재수집 불필요).

    시총·PER 은 현재가로 계산되므로 장중 값은 그 시각의 스냅샷일 뿐이다.
    확정 기준시각(20:05 KST) 전에 받은 행은 is_final=0 으로 두고, 이후 실행이
    확정값으로 덮어쓴다. 예전에는 '오늘 행 있으면 스킵'이라 장중 첫 조회 시각의
    시총·PER 이 그날 값으로 굳었다.
    """
    from datetime import timedelta
    today = session.today_kst()
    past_cutoff = session.is_past_cutoff()
    row = conn.execute(
        "SELECT is_final FROM stock_info WHERE code=? AND date=?",
        (code, today)).fetchone()
    if row and row["is_final"] and not force:
        return 0  # 오늘 확정본이 이미 있음
    if not row and not force and refresh_days and refresh_days > 0:
        thr = (date.today() - timedelta(days=refresh_days)).strftime("%Y%m%d")
        if conn.execute(
                "SELECT 1 FROM stock_info WHERE code=? AND date>=? AND is_final=1",
                (code, thr)).fetchone():
            return 0
    payload, _, _ = client.request(tr.PATH_STKINFO, tr.TR_STOCK_INFO,
                                   {"stk_cd": code})
    conn.execute(
        "INSERT OR REPLACE INTO stock_info(code,date,per,pbr,eps,bps,roe,"
        "market_cap,listed_shares,float_shares,float_rate,for_exhaust_rt,"
        "high250,low250,face_value,"
        "sales,op_profit,net_profit,is_final) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (code, today,
         _real(payload.get("per")), _real(payload.get("pbr")),
         _real(payload.get("eps")), _real(payload.get("bps")),
         _real(payload.get("roe")), _num(payload.get("mac")),
         _num(payload.get("flo_stk")),
         _num(payload.get("dstr_stk")), _real(payload.get("dstr_rt")),
         _real(payload.get("for_exh_rt")),
         abs(_num(payload.get("250hgst"))), abs(_num(payload.get("250lwst"))),
         _num(payload.get("fav")), _num(payload.get("sale_amt")),
         _num(payload.get("bus_pro")), _num(payload.get("cup_nga")),
         1 if past_cutoff else 0))
    conn.commit()
    return 1
