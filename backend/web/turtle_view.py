"""터틀 분석 (2027-01-02): 종목찾기 > 키움 조건식 탭의 '실시간 포착' 아래 카드.

'터틀' 조건식 목록(turtle_captures, collector/turtle.py)을 섹터(stock_class.sector)별로 묶어 보여 준다.
- 종목 순서: 수급(프로그램 순매수 금액)과 상승률의 순위를 합친 점수가 높은 순 (전체 목록 안 백분위 평균, 같으면 상승률)
- 섹터 순서: 포착 종목 수 많은 순, 같으면 섹터 안 최고 점수 순
- 섹터 옆: 오늘 섹터 평균 등락(분류된 전 종목 단순 평균) · 연속 상승일(그 날까지 섹터 평균이 + 인 거래일 수)
  지난 날은 daily_bars 확정 종가, 오늘(확정 전)은 turtle_sector_live(5분마다)
- 섹터 '오늘 왜 올랐나': claude.ai 가 MCP turtle_reason_start → 웹 검색 → save_turtle_reason 으로 씀(turtle_reasons)
DB 만 읽는다(키움 호출 없음). 쓰기는 save_reasons(MCP) 하나.
"""
import time

from fastapi import APIRouter, HTTPException, Query

from .. import db
from ..collector import session
from ..collector.turtle import (ETF_GROUP, FINAL_META, TURTLE_NAME, UPDATED_META, capture_dates, captures,
                                is_live)

router = APIRouter()
STREAK_LOOKBACK = 40          # 거래일 — 연속 상승일을 이만큼까지 센다
REASON_MAX = 400              # 자 — 이유 한 섹터 최대 길이
_series_cache: dict[str, tuple[float, dict]] = {}   # end_day → (만든 시각, {sector: [(date, avg)]})
SERIES_TTL = 600
BARS_MIN = 500                # 그 날 확정 일봉이 이만큼 넘으면 '확정'으로 보고 daily_bars 로 계산


def _d(s: str | None) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 and s.isdigit() else (s or "")


def _sector_of(conn) -> dict[str, str]:
    return {r[0]: r[1] for r in conn.execute("SELECT code, sector FROM stock_class")}


def _bar_series(conn, end_day: str) -> dict[str, list[tuple[str, float]]]:
    """daily_bars 확정 종가로 섹터별 일간 평균 등락 [(date, %)] (end_day 까지, 오래된 → 최근)."""
    hit = _series_cache.get(end_day)
    if hit and time.time() - hit[0] < SERIES_TTL:
        return hit[1]
    days = [r[0] for r in conn.execute(
        "SELECT date FROM trading_days WHERE date<=? ORDER BY date DESC LIMIT ?", (end_day, STREAK_LOOKBACK + 1))]
    out: dict[str, list[tuple[str, float]]] = {}
    if len(days) >= 2:
        start = days[-1]
        rows = conn.execute(
            "WITH m AS (SELECT c.code, c.sector FROM stock_class c JOIN stocks s ON s.code=c.code "
            "           WHERE COALESCE(s.is_suspended,0)=0), "
            "b AS (SELECT d.code, d.date, d.close, LAG(d.close) OVER (PARTITION BY d.code ORDER BY d.date) pc "
            "      FROM daily_bars d JOIN m ON m.code=d.code WHERE d.date>=? AND d.date<=? AND d.is_final=1) "
            "SELECT m.sector, b.date, AVG(MAX(-30.0, MIN(30.0, (b.close*1.0/b.pc-1)*100))) "
            "FROM b JOIN m ON m.code=b.code WHERE b.pc>0 AND b.date>? GROUP BY m.sector, b.date ORDER BY b.date",
            (start, end_day, start)).fetchall()
        for sec, d, avg in rows:
            out.setdefault(sec, []).append((d, round(avg, 3)))
    _series_cache[end_day] = (time.time(), out)
    return out


def sector_stats(conn, day: str) -> dict[str, dict]:
    """{sector: {change: 그 날 평균 %, streak: 연속 상승일, basis: 'bars'|'live'}}."""
    has_bars = conn.execute("SELECT COUNT(*) FROM daily_bars WHERE date=? AND is_final=1", (day,)).fetchone()[0] > BARS_MIN
    if has_bars:
        series, basis = _bar_series(conn, day), "bars"
    else:
        prev = conn.execute("SELECT MAX(date) FROM trading_days WHERE date<?", (day,)).fetchone()[0]
        series = {k: list(v) for k, v in (_bar_series(conn, prev) if prev else {}).items()}
        live = {r[0]: r[1] for r in conn.execute(
            "SELECT sector, avg_change FROM turtle_sector_live WHERE date=?", (day,))}
        for sec, avg in live.items():
            series.setdefault(sec, []).append((day, avg))
        basis = "live"
    out = {}
    for sec, pts in series.items():
        if not pts or pts[-1][0] != day:
            continue
        streak = 0
        for _, avg in reversed(pts):
            if avg is None or avg <= 0:
                break
            streak += 1
        out[sec] = {"change": pts[-1][1], "streak": streak, "basis": basis}
    return out


def _pct_rank(vals: list) -> list[float]:
    """값 목록 → 백분위(0~1, 큰 값이 1). None 은 0."""
    idx = [i for i, v in enumerate(vals) if v is not None]
    ranks = [0.0] * len(vals)
    if not idx:
        return ranks
    order = sorted(idx, key=lambda i: vals[i])
    n = len(order)
    for pos, i in enumerate(order):
        ranks[i] = (pos + 1) / n
    return ranks


def analysis(conn, date: str = "") -> dict:
    now = session.now_kst()
    today = now.strftime("%Y%m%d")
    dates = capture_dates(conn, 30)
    raw = "".join(ch for ch in str(date or "") if ch.isdigit())
    if raw and len(raw) != 8:
        raise ValueError("날짜는 YYYYMMDD 또는 YYYY-MM-DD")
    day = raw or (today if is_live(now) or today in dates else (dates[0] if dates else ""))
    rows = captures(conn, day) if day else []
    sec_of = _sector_of(conn)
    for r in rows:
        c = r["code"]
        r["sector"] = sec_of.get(c) or sec_of.get(c[:5] + "0") or ETF_GROUP   # 우선주는 보통주 분류
    pf = _pct_rank([r["program_net_amt"] for r in rows])
    pr = _pct_rank([r["change_rate"] for r in rows])
    for r, a, b in zip(rows, pf, pr):
        r["score"] = round((a + b) / 2, 4)
    stats = sector_stats(conn, day) if day else {}
    reasons = {r[0]: {"text": r[1], "at": r[2], "by": r[3]} for r in conn.execute(
        "SELECT sector, reason, written_at, written_by FROM turtle_reasons WHERE date=?", (day,))}
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["sector"], []).append(r)
    sectors = []
    for sec, items in groups.items():
        items.sort(key=lambda r: (-r["score"], -(r["change_rate"] if r["change_rate"] is not None else -999)))
        st = stats.get(sec, {})
        sectors.append({
            "sector": sec, "count": len(items), "top_score": items[0]["score"],
            "sector_change": st.get("change"), "streak": st.get("streak"),
            "reason": reasons.get(sec),
            "stocks": [{"code": r["code"], "name": r["name"], "change_rate": r["change_rate"],
                        "trade_value": r["trade_value"], "program_net_amt": r["program_net_amt"],
                        "program_net_qty": r["program_net_qty"], "price": r["price"],
                        "captured_at": (r["captured_at"] or "")[11:19] or None} for r in items]})
    sectors.sort(key=lambda s: (s["sector"] == ETF_GROUP, -s["count"], -s["top_score"]))
    if day == today and is_live(now):
        basis = "장중 (1분마다 갱신, 프로그램·섹터 평균은 5분마다)"
    elif day and (day < today or db.meta_get(conn, FINAL_META) == day):
        basis = "20:00 마감 기준"
    else:
        basis = "오늘 장중 기록 (20:00 마감 확정 전)"
    return {"condition": TURTLE_NAME, "date": _d(day), "basis": basis,
            "updated_at": db.meta_get(conn, UPDATED_META) if day == today else None,
            "dates": [_d(d) for d in dates], "count": len(rows), "sectors": sectors,
            "note": "종목 순서 = 수급(프로그램 순매수 금액)·상승률 순위 합 / 섹터 등락 = 분류된 전 종목 단순 평균 / "
                    "연속 상승 = 섹터 평균이 + 인 거래일 수(그 날 포함)"}


@router.get("/api/turtle/analysis")
def api_analysis(date: str = Query("")):
    conn = db.connect(readonly=True)
    try:
        return analysis(conn, date)
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        conn.close()


# ---- MCP: 섹터별 '오늘 왜 올랐나' ----

REASON_GUIDE = (
    "터틀 조건식에 잡힌 종목을 섹터별로 묶은 표다. 섹터마다 '그 날 왜 올랐나'를 쓴다.\n"
    "1) 섹터마다 위쪽 종목(점수 높은 순) 2~3개와 섹터 이름으로 웹 검색해 그 날(date) 뉴스·공시·시장 재료를 찾는다.\n"
    "2) 한두 문장(200자 안쪽)으로 이유를 쓰고 끝에 근거(매체·날짜)를 괄호로 붙인다. 숫자는 표의 값이나 찾은 기사 값만 쓴다.\n"
    "3) 뚜렷한 재료를 못 찾으면 지어내지 말고 '뚜렷한 뉴스 없음 — 수급(프로그램 순매수) 중심 상승' 처럼 솔직히 쓴다.\n"
    "4) 섹터 평균이 마이너스인데 터틀 종목만 오른 경우는 '섹터 전체는 약세, 개별 재료' 라고 구분한다.\n"
    f"5) '{ETF_GROUP}' 묶음은 건너뛴다. 다 쓰면 사용자 확인 없이 save_turtle_reason(date, reasons=[{{sector, reason}}]) 로 한 번에 저장한다.")


def reason_start(conn, date: str = "") -> dict:
    a = analysis(conn, date)
    brief = []
    for s in a["sectors"]:
        if s["sector"] == ETF_GROUP:
            continue
        brief.append({"sector": s["sector"], "섹터평균등락": s["sector_change"], "연속상승일": s["streak"],
                      "기존이유": (s["reason"] or {}).get("text"),
                      "종목": [{"종목명": x["name"], "코드": x["code"], "상승률": x["change_rate"],
                               "거래대금_억": round(x["trade_value"] / 1e8) if x["trade_value"] else None,
                               "프로그램순매수_억": round(x["program_net_amt"] / 1e8, 1) if x["program_net_amt"] is not None else None}
                              for x in s["stocks"][:5]]})
    return {"date": a["date"], "basis": a["basis"], "instruction": REASON_GUIDE, "sectors": brief}


def save_reasons(date: str, reasons: list, user: str | None) -> dict:
    raw = "".join(ch for ch in str(date or "") if ch.isdigit())
    if len(raw) != 8:
        raise ValueError("date 는 YYYY-MM-DD")
    if not isinstance(reasons, list) or not reasons:
        raise ValueError("reasons 는 [{sector, reason}] 목록")
    now = session.now_kst().isoformat(timespec="seconds")
    conn = db.connect()
    try:
        valid = {r[0] for r in conn.execute("SELECT DISTINCT sector FROM stock_class")}
        saved, skipped = [], []
        for it in reasons:
            sec = str((it or {}).get("sector") or "").strip()
            text = str((it or {}).get("reason") or "").strip()[:REASON_MAX]
            if not sec or not text or sec not in valid:
                skipped.append(sec or "(빈 이름)")
                continue
            conn.execute(
                "INSERT INTO turtle_reasons(date,sector,reason,written_at,written_by) VALUES(?,?,?,?,?) "
                "ON CONFLICT(date,sector) DO UPDATE SET reason=excluded.reason, written_at=excluded.written_at, "
                "written_by=excluded.written_by", (raw, sec, text, now, f"ai:{user}" if user else "ai"))
            saved.append(sec)
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "date": _d(raw), "saved": saved, "skipped_unknown_sector": skipped}
