"""종목 마스터 수집 — TR ka10099.

- 상장주식수/상장일/업종/종목구분/state 까지 전부 저장
- 거래정지 종목은 저장하되 is_suspended=1 로 표시 → 이후 수집 대상에서 제외
- 완전 상장폐지 종목은 ka10099 응답에 애초에 포함되지 않음
  → 응답에서 사라진 종목은 상장폐지로 보고 종목과 모든 데이터를 삭제한다
    (2026-11-22 결정: 상폐 종목 데이터는 의미 없음). 응답이 비정상이면 삭제 생략.
"""
from datetime import datetime, timezone

from .. import db
from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient

# 수집 대상 종목구분: 코스피 일반주(거래소) + 코스닥. ETF/ETN/리츠/기타는 제외.
# (2026-11-28: 개별종목만 다루기로 하고 ETF 제외 — 배치 시간 약 30% 단축)
KEEP_TYPES = ("거래소", "코스닥")
# 개별종목이 아닌 것: 이름에 이 말이 들어가면 제외 (스팩 = 기업인수목적회사)
EXCLUDE_NAME_WORDS = ("스팩",)


def _excluded_name(name: str) -> bool:
    return any(w in (name or "") for w in EXCLUDE_NAME_WORDS)
# 이 데이터 테이블들에서 대상 외 종목을 함께 정리
DATA_TABLES = ("daily_bars", "period_bars", "minute_bars", "indicators_daily",
               "indicators_minute", "stock_info", "investor_flows",
               "short_selling", "stock_summaries", "stock_financials",
               "condition_results", "reports",
               "reports_fetched", "report_watch", "stock_tier", "consensus", "consensus_watch", "consensus_fetched", "disclosures", "dart_corp",
               "stock_class", "stock_class_themes")   # 분류 기록(stock_class_log)·매일 점검(daily_checks)은 남김
# 상장폐지 삭제 안전장치: 이번 응답 종목 수가 기존 대비 이 비율 미만이면
# (키움 응답 누락·장애로 의심) 아무것도 지우지 않는다
DELIST_MIN_RATIO = 0.9


def collect_master(client: KiwoomClient) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    conn = db.connect()
    saved = suspended = skipped = 0
    seen: set[str] = set()       # 이번 응답에 나온 모든 종목코드 (대상 외 포함)
    empty_market = False
    try:
        db.progress_set(conn, "master", phase="running", message="종목 마스터 수집 중")
        for mrkt_tp, market in tr.MARKET_CODES.items():
            rows = client.request_all(
                tr.PATH_STKINFO, tr.TR_STOCK_LIST,
                {"mrkt_tp": mrkt_tp}, tr.STOCK_LIST_KEYS)
            if not rows:
                empty_market = True
            for row in rows:
                code = tr.pick(row, tr.STOCK_CODE_FIELDS)
                name = tr.pick(row, tr.STOCK_NAME_FIELDS)
                if not code or not name:
                    continue
                seen.add(str(code).strip()[:6])
                # 대상 종목구분(KEEP_TYPES)만 저장 (ETF/ETN/리츠 등 제외), 스팩도 제외
                if row.get("marketName", "") not in KEEP_TYPES or _excluded_name(str(name)):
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
        # 대상 외(ETN/리츠 등) 종목과 그 데이터 정리
        removed = _cleanup_non_targets(conn)
        print(f"[master] 대상외 정리: 종목 {removed}건 삭제")
        # 상장폐지(응답에서 사라진 종목) 정리
        delisted = _cleanup_delisted(conn, seen, empty_market)
        db.progress_set(conn, "master", phase="done", done=saved, total=saved,
                        message=f"{saved}종목 (거래정지 {suspended}, 대상외 {skipped} 제외, "
                                f"상폐삭제 {len(delisted)})")
    finally:
        conn.close()
    return {"saved": saved, "suspended": suspended, "skipped": skipped,
            "delisted": delisted}


def _delete_codes(conn, codes: list[str]) -> None:
    """종목과 그 종목의 모든 데이터 삭제 (커밋은 호출자)."""
    for i in range(0, len(codes), 500):
        chunk = codes[i:i + 500]
        qmarks = ",".join("?" for _ in chunk)
        for t in DATA_TABLES:
            conn.execute(f"DELETE FROM {t} WHERE code IN ({qmarks})", chunk)
        conn.execute(f"DELETE FROM stocks WHERE code IN ({qmarks})", chunk)


def _cleanup_delisted(conn, seen: set[str], empty_market: bool) -> list[str]:
    """이번 ka10099 응답에 없는 종목 = 상장폐지 → 종목·데이터 삭제.

    응답이 비정상(한 시장이 0건, 또는 기존 대비 DELIST_MIN_RATIO 미만)이면
    전 종목이 상폐로 오판될 수 있으므로 삭제하지 않는다.
    """
    existing = {r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM stocks")}
    gone = sorted(c for c in existing if c not in seen)
    if not gone:
        return []
    if empty_market or len(seen) < len(existing) * DELIST_MIN_RATIO:
        print(f"[master] 경고: 응답 종목 수 비정상(응답 {len(seen)} / 기존 "
              f"{len(existing)}) → 상장폐지 삭제 생략 ({len(gone)}건 후보)")
        return []
    _delete_codes(conn, gone)
    conn.commit()
    names = ", ".join(f"{c} {existing[c]}" for c in gone[:20])
    more = f" 외 {len(gone) - 20}건" if len(gone) > 20 else ""
    print(f"[master] 상장폐지 삭제: {len(gone)}종목 — {names}{more}")
    return gone


def _cleanup_non_targets(conn) -> int:
    """stocks 에 남아있는 대상 외 종목(ETF/ETN/리츠·스팩 등)과 그 데이터 삭제."""
    placeholders = ",".join("?" for _ in KEEP_TYPES)
    victims = [r["code"] for r in conn.execute(
        f"SELECT code, name FROM stocks WHERE type NOT IN ({placeholders}) "
        "OR type IS NULL", KEEP_TYPES)]
    victims += [r["code"] for r in conn.execute("SELECT code, name FROM stocks")
                if _excluded_name(r["name"]) and r["code"] not in victims]
    if not victims:
        return 0
    _delete_codes(conn, victims)
    conn.commit()
    return len(victims)


def active_codes(conn) -> list[str]:
    """수집 대상 종목코드 (거래정지 제외), 코드순."""
    return [r["code"] for r in conn.execute(
        "SELECT code FROM stocks WHERE COALESCE(is_suspended,0)=0 ORDER BY code")]
