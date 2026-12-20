"""주도섹터 데이터 층 (명세서 2장). 외부 호출은 이 파일에서만.

- 키움 테마 스냅숏: ka90001(테마그룹별) · ka90002(테마구성종목) — 조회 전용 TR. 과거 조회가 안 되므로 매일 쌓는다.
- 비교 지수 일봉: 네이버 m.stock.naver.com/api/index/{KOSPI|KOSDAQ}/price
- 시장 합계(2.2): DB daily_bars 에서 계산 (KOSPI+KOSDAQ 보통주, ETF·ETN·리츠·우선주·스팩 제외)
"""
import time
from datetime import datetime, timezone

import httpx

# 시장 범위 (2.2). stocks.type: 거래소/코스닥/ETF/리츠…, 우선주 = 코드 끝자리 0 이 아님
UNIVERSE_SQL = ("SELECT code FROM stocks WHERE type IN ('거래소','코스닥') "
                "AND substr(code,6,1)='0' AND name NOT LIKE '%스팩%' "
                "AND name NOT LIKE '%리츠%'")

THEME_PATH = "/api/dostk/thme"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def snapshot_kiwoom_themes(client, conn, date: str, force: bool = False) -> dict:
    """오늘(date) 키움 테마그룹·구성종목 스냅숏. 이미 있으면 건너뜀."""
    if not force and conn.execute(
            "SELECT 1 FROM sector_kw_groups WHERE date=? LIMIT 1", (date,)).fetchone():
        n = conn.execute("SELECT COUNT(*) FROM sector_kw_groups WHERE date=?", (date,)).fetchone()[0]
        return {"skipped": True, "groups": n}
    groups = client.request_all(THEME_PATH, "ka90001", {
        "qry_tp": "0", "stk_cd": "", "date_tp": "1", "thema_nm": "",
        "flu_pl_amt_tp": "1", "stex_tp": "1"}, list_keys=("thema_grp",), max_pages=50)
    seen = {}
    for g in groups:
        cd = str(g.get("thema_grp_cd") or "").strip()
        if cd and cd not in seen:
            seen[cd] = g
    now = _now()
    conn.execute("DELETE FROM sector_kw_groups WHERE date=?", (date,))
    conn.execute("DELETE FROM sector_kw_members WHERE date=?", (date,))
    n_mem = 0
    for cd, g in seen.items():
        payload, _, _ = client.request(THEME_PATH, "ka90002",
                                       {"date_tp": "1", "thema_grp_cd": cd, "stex_tp": "1"})
        codes = {str(r.get("stk_cd") or "").strip()[-6:] for r in (payload.get("thema_comp_stk") or [])}
        codes.discard("")
        conn.execute("INSERT INTO sector_kw_groups(date,grp_cd,name,stk_num,fetched_at) VALUES(?,?,?,?,?)",
                     (date, cd, str(g.get("thema_nm") or "").strip(), len(codes), now))
        conn.executemany("INSERT OR IGNORE INTO sector_kw_members(date,grp_cd,code) VALUES(?,?,?)",
                         [(date, cd, c) for c in codes])
        n_mem += len(codes)
    conn.commit()
    return {"skipped": False, "groups": len(seen), "members": n_mem}


def _num(s) -> float | None:
    try:
        return float(str(s).replace(",", ""))
    except (TypeError, ValueError):
        return None


def update_bench(conn, need_days: int = 600) -> dict:
    """KOSPI·KOSDAQ 일봉 (네이버). 이미 있는 날짜까지만 받아 증분."""
    out = {}
    with httpx.Client(timeout=15, headers={"User-Agent": "Mozilla/5.0"}) as h:
        for code in ("KOSPI", "KOSDAQ"):
            have = conn.execute("SELECT MAX(date), COUNT(*) FROM sector_bench WHERE code=?",
                                (code,)).fetchone()
            last, cnt = have[0], have[1]
            incremental = bool(last) and cnt >= need_days   # 충분히 있으면 마지막 날짜까지만
            rows, page, stop = [], 1, False
            while page <= max(30, need_days // 60 + 2) and not stop:   # 60일씩, 10년 ≈ 42쪽
                r = h.get(f"https://m.stock.naver.com/api/index/{code}/price",
                          params={"pageSize": 60, "page": page})
                r.raise_for_status()
                items = r.json() or []
                if not items:
                    break
                for it in items:
                    d = str(it.get("localTradedAt", "")).replace("-", "")
                    if not d:
                        continue
                    if incremental and d < last:
                        stop = True
                        break
                    rows.append((code, d, _num(it.get("openPrice")), _num(it.get("highPrice")),
                                 _num(it.get("lowPrice")), _num(it.get("closePrice"))))
                if not incremental and len(rows) >= need_days:
                    break
                page += 1
                time.sleep(0.15)
            conn.executemany("INSERT OR REPLACE INTO sector_bench(code,date,open,high,low,close) "
                             "VALUES(?,?,?,?,?,?)", [r for r in rows if r[5] is not None])
            out[code] = len(rows)
    conn.commit()
    return out


def update_market(conn, dates: list) -> int:
    """시장 합계 (2.2 범위): 거래대금 합, 상승·하락 수, MA50 위 비율. 없는 날짜만 계산."""
    if not dates:
        return 0
    have = {r[0] for r in conn.execute("SELECT date FROM sector_market WHERE date>=?", (dates[0],))}
    # 마지막 날은 장중 잠정치였을 수 있어 항상 다시 계산
    todo = [d for d in dates if d not in have] + ([dates[-1]] if dates[-1] in have else [])
    if not todo:
        return 0
    lo = min(todo)
    # MA50 계산용 앞쪽 여유 (거래일 80일 ≈ 달력 120일)
    warm = conn.execute("SELECT date FROM sector_bench WHERE code='KOSPI' AND date<? "
                        "ORDER BY date DESC LIMIT 1 OFFSET 79", (lo,)).fetchone()
    start = warm[0] if warm else "19000101"
    sql = f"""
    WITH u AS ({UNIVERSE_SQL}),
    b AS (
      SELECT d.code, d.date, d.close, d.trade_value,
             LAG(d.close) OVER w AS prev,
             AVG(d.close) OVER (w ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS ma50,
             COUNT(*) OVER (w ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS n50
      FROM daily_bars d JOIN u ON u.code = d.code
      WHERE d.date >= ?
      WINDOW w AS (PARTITION BY d.code ORDER BY d.date)
    )
    SELECT date, SUM(trade_value),
           SUM(CASE WHEN prev IS NOT NULL AND close > prev THEN 1 ELSE 0 END),
           SUM(CASE WHEN prev IS NOT NULL AND close < prev THEN 1 ELSE 0 END),
           1.0 * SUM(CASE WHEN n50 >= 50 AND close > ma50 THEN 1 ELSE 0 END)
               / NULLIF(SUM(CASE WHEN n50 >= 50 THEN 1 ELSE 0 END), 0)
    FROM b WHERE date >= ? GROUP BY date
    """
    rows = conn.execute(sql, (start, lo)).fetchall()
    want = set(todo)
    rows = [tuple(r) for r in rows if r[0] in want]
    conn.executemany("INSERT OR REPLACE INTO sector_market(date,tv_total,n_up,n_down,above50) "
                     "VALUES(?,?,?,?,?)", rows)
    conn.commit()
    return len(rows)
