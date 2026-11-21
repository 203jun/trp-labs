"""종목 마스터 수집 — TR ka10099.

- 상장주식수/상장일/업종/종목구분/state 까지 전부 저장
- 거래정지 종목은 저장하되 is_suspended=1 로 표시 → 이후 수집 대상에서 제외
- 완전 상장폐지 종목은 ka10099 응답에 애초에 포함되지 않음
"""
from datetime import datetime, timezone

from .. import db
from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient

# 수집 대상 종목구분: 코스피 일반주(거래소) + 코스닥 + ETF. ETN/리츠/기타는 제외.
KEEP_TYPES = ("거래소", "코스닥", "ETF")
# 이 데이터 테이블들에서 대상 외 종목을 함께 정리
DATA_TABLES = ("daily_bars", "minute_bars", "indicators_daily",
               "indicators_minute", "stock_info", "investor_flows",
               "foreign_holding")


def collect_master(client: KiwoomClient) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    conn = db.connect()
    saved = suspended = skipped = 0
    try:
        db.progress_set(conn, "master", phase="running", message="종목 마스터 수집 중")
        for mrkt_tp, market in tr.MARKET_CODES.items():
            rows = client.request_all(
                tr.PATH_STKINFO, tr.TR_STOCK_LIST,
                {"mrkt_tp": mrkt_tp}, tr.STOCK_LIST_KEYS)
            for row in rows:
                code = tr.pick(row, tr.STOCK_CODE_FIELDS)
                name = tr.pick(row, tr.STOCK_NAME_FIELDS)
                if not code or not name:
                    continue
                # 코스피/코스닥 일반 종목만 (ETF/ETN/리츠 제외)
                if row.get("marketName", "") not in KEEP_TYPES:
                    skipped += 1
                    continue
                code = str(code).strip()[:6]
                state = row.get("state", "") or ""
                is_susp = 1 if "거래정지" in state else 0
                is_mgd = 1 if "관리종목" in state else 0
                suspended += is_susp
                conn.execute(
                    "INSERT INTO stocks(code,name,market,type,sector,size_class,"
                    "listed_shares,listing_date,is_suspended,is_managed,state,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(code) DO UPDATE SET name=excluded.name, "
                    "market=excluded.market, type=excluded.type, sector=excluded.sector, "
                    "size_class=excluded.size_class, listed_shares=excluded.listed_shares, "
                    "listing_date=excluded.listing_date, is_suspended=excluded.is_suspended, "
                    "is_managed=excluded.is_managed, state=excluded.state, "
                    "updated_at=excluded.updated_at",
                    (code, str(name).strip(), market,
                     row.get("marketName", ""), row.get("upName", ""),
                     row.get("upSizeName", ""),
                     tr.to_int(row.get("listCount")), row.get("regDay", ""),
                     is_susp, is_mgd, state, now))
                saved += 1
            conn.commit()
            print(f"[master] {market}: {len(rows)}건 수신")
        # 대상 외(ETF/ETN/리츠 등) 종목과 그 데이터 정리
        removed = _cleanup_non_targets(conn)
        db.progress_set(conn, "master", phase="done", done=saved, total=saved,
                        message=f"{saved}종목 (거래정지 {suspended}, ETF등 {skipped} 제외)")
        print(f"[master] 대상외 정리: 종목 {removed}건 삭제")
    finally:
        conn.close()
    return {"saved": saved, "suspended": suspended, "skipped": skipped}


def _cleanup_non_targets(conn) -> int:
    """stocks 에 남아있는 ETF/ETN/리츠 등 대상 외 종목과 그 데이터 삭제."""
    placeholders = ",".join("?" for _ in KEEP_TYPES)
    victims = [r["code"] for r in conn.execute(
        f"SELECT code FROM stocks WHERE type NOT IN ({placeholders}) "
        "OR type IS NULL", KEEP_TYPES)]
    if not victims:
        return 0
    qmarks = ",".join("?" for _ in victims)
    for t in DATA_TABLES:
        conn.execute(f"DELETE FROM {t} WHERE code IN ({qmarks})", victims)
    conn.execute(f"DELETE FROM stocks WHERE code IN ({qmarks})", victims)
    conn.commit()
    return len(victims)


def active_codes(conn) -> list[str]:
    """수집 대상 종목코드 (거래정지 제외), 코드순."""
    return [r["code"] for r in conn.execute(
        "SELECT code FROM stocks WHERE COALESCE(is_suspended,0)=0 ORDER BY code")]
