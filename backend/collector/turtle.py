"""'터틀' 조건검색식 목록 기록 (조회 전용 — trp-turtle.timer + MCP get_turtle_captures 호출 때).

키움 조건검색식 중 이름이 정확히 '터틀' 인 것의 목록을 turtle_captures 에 날짜·종목당 한 줄로 둔다.
목록 = 지금(지난 날짜는 20:00 마감 때) 조건 안에 있는 종목. 조건에서 빠진 종목은 지운다.

장중 = 평일 09:00~20:00 (KRX 정규장 + NXT 애프터마켓). 사용자 결정 2027-01-02.
- 09:01~20:00 매분: 새 종목 추가(포착 시각을 알려고)·빠진 종목 삭제·전 종목 상승률·거래대금·시총 갱신(ka10095 한 번)
  5분마다: 프로그램 순매수(종목마다 ka90008)와 섹터 평균 등락(분류된 전 종목 ka10095)도 갱신
- 장중에 MCP 로 오늘 목록을 부르면: 그 순간 다시 조회해 전부 갱신 (backend/web/mcp.py)
- 20:01~20:05 마감 확정: 목록·값·섹터 평균을 20:00 기준으로 한 번 맞춤 → 지난 날짜는 이 값만 남는다

한 줄의 값:
- 포착 시각 / 포착 가격 : 처음 잡힌 스냅숏 시각(KST, 최대 1분 늦음)과 그때 현재가(조건검색 결과 FID 10).
  빠졌다 다시 들어오면 다시 들어온 시각
- 상승률(%)·거래대금(원, ka10095 trde_prica 백만원×1e6)·시가총액(원, mac 억원×1e8): 마지막 갱신 때 값
- 프로그램 순매수 수량(주)·금액(원, prm_netprps_amt 백만원×1e6): ka90008 가장 최근 행, 당일 누적
섹터 평균 등락(turtle_sector_live): stock_class.sector 별 분류된 종목(거래정지 제외) 등락률 단순 평균.

키움 TR 은 전부 조회 전용(CNSRLST·CNSRREQ·ka10095·ka90008). 주문·계좌 TR 은 쓰지 않는다.
휴장일은 ka10095 응답 날짜가 오늘이 아니어서 저장하지 않는다.
"""
import asyncio

from .. import db
from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient
from ..kiwoom.ws import KiwoomWS
from . import session

TURTLE_NAME = "터틀"            # 조건식 이름 (정확히 일치). 조건식 선택에서 끌 수 없게 고정된다.
WATCH_FROM = (9, 1)             # 09:01 부터 (09:00 정각 스냅숏은 장 전 값일 수 있음)
WATCH_UNTIL = (20, 0)           # 20:00 까지 (NXT 애프터마켓 끝)
FINAL_FROM, FINAL_UNTIL = (20, 1), (20, 5)   # 마감 확정 회차 (실패하면 05분까지 매분 재시도)
FINAL_META = "turtle_final_date"             # 마감 확정을 마친 마지막 날(YYYYMMDD)
UPDATED_META = "turtle_updated_at"           # 마지막으로 값을 갱신한 시각(ISO)
SLOW_EVERY = 5                  # 분 — 프로그램 순매수·섹터 평균은 이 간격으로 (키움 호출량)
PATH_MRKCOND = "/api/dostk/mrkcond"
TR_PROGRAM_TIME = "ka90008"     # 종목시간별프로그램매매추이
PROGRAM_TIME_KEY = "stk_tm_prm_trde_trnsn"
ETF_GROUP = "ETF·기타"          # 종목 분류가 없는 것(ETF·신규 상장 등) 묶음 이름


def signed_int(v) -> int | None:
    """키움 부호 숫자 → int. '--37848'(음수가 한 번 더 붙음)·'+197'·'-12' 모두 처리. 빈 값은 None."""
    s = str(v if v is not None else "").replace(",", "").strip()
    if not s:
        return None
    neg = "-" in s
    digits = s.lstrip("+-")
    if not digits:
        return None
    try:
        n = int(float(digits))
    except ValueError:
        return None
    return -n if neg else n


def signed_float(v) -> float | None:
    s = str(v if v is not None else "").replace(",", "").strip()
    if not s:
        return None
    neg = "-" in s
    digits = s.lstrip("+-")
    try:
        n = float(digits)
    except ValueError:
        return None
    return -n if neg else n


def turtle_cond_id(conn) -> str | None:
    row = conn.execute("SELECT cond_id FROM conditions WHERE name=?", (TURTLE_NAME,)).fetchone()
    return row[0] if row else None


def is_live(now=None) -> bool:
    """오늘 목록이 아직 움직이는 시간(평일 09:01~20:00)인가."""
    n = now or session.now_kst()
    return n.weekday() < 5 and WATCH_FROM <= (n.hour, n.minute) <= WATCH_UNTIL


def is_final_window(now=None) -> bool:
    """마감 확정 회차(평일 20:01~20:05 — 20:00 기준으로 목록·값을 한 번 맞춤)."""
    n = now or session.now_kst()
    return n.weekday() < 5 and FINAL_FROM <= (n.hour, n.minute) <= FINAL_UNTIL


async def _snapshot(token: str, cond_id: str) -> list[dict]:
    """조건식 스냅숏. 키움은 같은 키로 새 WS 로그인이 오면 먼저 있던 연결(웹의 실시간 시세)을 닫고,
    그쪽이 곧바로 다시 붙으면서 이 연결이 끊길 수 있다 → 한 번만 다시 시도."""
    for attempt in range(2):
        try:
            async with KiwoomWS(token) as ws:
                await ws.condition_list()   # CNSRREQ 전 CNSRLST 필수 (세션 등록)
                return await ws.condition_results(cond_id)
        except Exception:
            if attempt:
                raise
            await asyncio.sleep(2)


def _quotes(client: KiwoomClient, codes: list[str]) -> tuple[str, dict]:
    """ka10095 → (응답 날짜, {code: (거래대금 원, 시가총액 원, 등락률 %)})."""
    out, day = {}, ""
    for i in range(0, len(codes), tr.MULTI_QUOTE_MAX):
        batch = codes[i:i + tr.MULTI_QUOTE_MAX]
        payload, _, _ = client.request(tr.PATH_STKINFO, tr.TR_MULTI_QUOTE, {"stk_cd": "|".join(batch)})
        for r in payload.get(tr.MULTI_QUOTE_KEY, []):
            code = (r.get("stk_cd") or "").strip()
            if not code:
                continue
            day = day or str(r.get("dt") or "")[:8]
            tv = signed_int(r.get("trde_prica"))
            mac = signed_int(r.get("mac"))
            out[code] = (abs(tv) * 1_000_000 if tv is not None else None,
                         abs(mac) * 100_000_000 if mac is not None else None,
                         signed_float(r.get("flu_rt")))
    return day, out


def _program(client: KiwoomClient, code: str, day: str) -> tuple[int | None, int | None]:
    """ka90008 가장 최근 행 → (프로그램 순매수 수량 주, 금액 원). 당일 누적. 실패하면 (None, None)."""
    try:
        payload, _, _ = client.request(PATH_MRKCOND, TR_PROGRAM_TIME,
                                       {"amt_qty_tp": "2", "stk_cd": code, "date": day})
    except Exception as e:
        print(f"[turtle] {code} 프로그램 조회 실패: {e}")
        return None, None
    rows = payload.get(PROGRAM_TIME_KEY) or []
    if not rows:
        return None, None
    amt = signed_int(rows[0].get("prm_netprps_amt"))
    return signed_int(rows[0].get("prm_netprps_qty")), (amt * 1_000_000 if amt is not None else None)


def apply_snapshot(client: KiwoomClient, stocks: list[dict], day: str, refresh_program: bool,
                   dry: bool = False, captured_at: str | None = None) -> dict:
    """스냅숏 한 번을 그 날 기록에 반영.

    - 새로 나타난 종목: 추가 (포착 시각 = 지금(또는 captured_at), 포착 가격 = 스냅숏 현재가)
    - 조건에서 빠진 종목: 삭제 (목록 = 지금 조건 안에 있는 종목)
    - 전 종목 상승률·거래대금·시총 갱신 (ka10095 한 번). 프로그램 순매수는 새 종목 + refresh_program 이면 전 종목.
    시세 날짜 ≠ day(휴장) 면 아무것도 안 씀.
    """
    conn = db.connect(readonly=True)
    try:
        stored = {r[0] for r in conn.execute("SELECT code FROM turtle_captures WHERE date=?", (day,))}
    finally:
        conn.close()
    snap = {s["code"]: s for s in stocks}
    gone = sorted(stored - snap.keys())
    codes = list(snap)
    qday, quotes = _quotes(client, codes) if codes else ("", {})
    if qday and qday != day and not dry:
        print(f"[turtle] 키움 시세 날짜 {qday} != {day} → 휴장으로 보고 저장 안 함")
        return {"skipped": "휴장"}
    at = captured_at or session.now_kst().isoformat(timespec="seconds")
    ins, upd, prog_upd = [], [], []
    for c in codes:
        tv, mac, rate = quotes.get(c, (None, None, None))
        if c in stored:
            upd.append((tv, mac, rate, day, c))
            if refresh_program:
                q, a = _program(client, c, qday or day)
                prog_upd.append((q, a, day, c))
        else:
            q, a = _program(client, c, qday or day)
            s = snap[c]
            ins.append((day, c, s.get("name") or "", at, s.get("price"), tv, q, mac, rate, a))
    if dry:
        for r in ins:
            print(f"[turtle] (저장 안 함) 새 {r[1]} {r[2]} 가격 {r[4]} {r[8]}% 거래대금 {r[5]} 프로그램 {r[6]}주/{r[9]}원 시총 {r[7]}")
        print(f"[turtle] (저장 안 함) 갱신 {len(upd)} · 빠짐 {len(gone)}")
        return {"snapshot": len(stocks), "new": len(ins), "updated": len(upd), "gone": len(gone), "dry": True}
    conn = db.connect()
    try:
        conn.executemany(
            "INSERT OR IGNORE INTO turtle_captures(date,code,name,captured_at,price,trade_value,"
            "program_net_qty,market_cap,change_rate,program_net_amt) VALUES(?,?,?,?,?,?,?,?,?,?)", ins)
        conn.executemany(
            "UPDATE turtle_captures SET trade_value=COALESCE(?,trade_value), market_cap=COALESCE(?,market_cap), "
            "change_rate=COALESCE(?,change_rate) WHERE date=? AND code=?", upd)
        conn.executemany(
            "UPDATE turtle_captures SET program_net_qty=COALESCE(?,program_net_qty), "
            "program_net_amt=COALESCE(?,program_net_amt) WHERE date=? AND code=?", prog_upd)
        if gone:
            conn.executemany("DELETE FROM turtle_captures WHERE date=? AND code=?", [(day, c) for c in gone])
        db.meta_set(conn, UPDATED_META, session.now_kst().isoformat(timespec="seconds"))
        conn.commit()
    finally:
        conn.close()
    for r in ins:
        print(f"[turtle] {r[3][11:19] or r[3]} 포착 {r[1]} {r[2]} 가격 {r[4]} {r[8]}% 거래대금 {r[5]} 프로그램 {r[6]}주 시총 {r[7]}")
    if gone:
        print(f"[turtle] 빠짐(삭제) {', '.join(gone)}")
    return {"snapshot": len(stocks), "new": len(ins), "updated": len(upd), "gone": len(gone)}


def sector_members(conn) -> dict[str, str]:
    """{code: sector} — 분류된 종목(거래정지 제외)."""
    return {r[0]: r[1] for r in conn.execute(
        "SELECT c.code, c.sector FROM stock_class c JOIN stocks s ON s.code=c.code "
        "WHERE COALESCE(s.is_suspended,0)=0")}


def update_sector_live(client: KiwoomClient, day: str) -> int:
    """섹터별 오늘 평균 등락률을 turtle_sector_live 에 (분류된 전 종목 ka10095, 100종목씩)."""
    conn = db.connect(readonly=True)
    try:
        members = sector_members(conn)
    finally:
        conn.close()
    qday, quotes = _quotes(client, sorted(members))
    if qday != day:
        return 0
    acc: dict[str, list[float]] = {}
    for code, sec in members.items():
        rate = (quotes.get(code) or (None, None, None))[2]
        if rate is not None:
            acc.setdefault(sec, []).append(max(-30.0, min(30.0, rate)))
    now = session.now_kst().isoformat(timespec="seconds")
    conn = db.connect()
    try:
        conn.execute("DELETE FROM turtle_sector_live WHERE date=?", (day,))
        conn.executemany(
            "INSERT INTO turtle_sector_live(date,sector,avg_change,n,updated_at) VALUES(?,?,?,?,?)",
            [(day, s, round(sum(v) / len(v), 3), len(v), now) for s, v in acc.items() if v])
        conn.commit()
    finally:
        conn.close()
    return len(acc)


def run_turtle_watch(client: KiwoomClient, force: bool = False, dry: bool = False) -> dict:
    """타이머 1회. 장중(09:01~20:00) 매분 = 추가·삭제·시세 갱신, 5분마다 프로그램·섹터 평균도.
    20:01~20:05 = 마감 확정(전부 20:00 기준으로, 하루 한 번 — 성공하면 meta 에 표시).

    force=True : 시간 확인 없이 장중 회차처럼 한 번. dry=True : 받아서 출력만(DB 안 씀, force 포함).
    """
    force = force or dry
    now = session.now_kst()
    today = now.strftime("%Y%m%d")
    final = is_final_window(now) and not dry
    if not (force or is_live(now) or final):
        return {"skipped": "장중 아님"}
    conn = db.connect(readonly=True)
    try:
        if final and db.meta_get(conn, FINAL_META) == today:
            return {"skipped": "오늘 마감 확정 끝"}
        cond_id = turtle_cond_id(conn)
        has_sector = conn.execute("SELECT 1 FROM turtle_sector_live WHERE date=? LIMIT 1", (today,)).fetchone()
    finally:
        conn.close()
    if cond_id is None:
        return {"skipped": f"조건식 '{TURTLE_NAME}' 없음 (conditions-batch 확인)"}
    if not dry:
        conn = db.connect()
        try:
            conn.execute("UPDATE conditions SET enabled=1 WHERE name=?", (TURTLE_NAME,))   # 고정(끌 수 없음)
            conn.commit()
        finally:
            conn.close()
    slow = final or force or now.minute % SLOW_EVERY == 0
    stocks = asyncio.run(_snapshot(client.ensure_token(), cond_id))
    r = apply_snapshot(client, stocks, today, refresh_program=slow, dry=dry)
    if not dry and not r.get("skipped") and (slow or not has_sector):
        r["sectors"] = update_sector_live(client, today)
    if final and not r.get("skipped"):
        conn = db.connect()
        try:
            db.meta_set(conn, FINAL_META, today)
            conn.commit()
        finally:
            conn.close()
        print(f"[turtle] {today} 20:00 기준 마감 확정 — {r}")
    return r


def run_turtle_eod(client: KiwoomClient) -> dict:
    """장 마감 뒤 보충: 지금 '터틀' 결과(= 마지막 장 마감 기준)를 그 장 날짜로 저장·갱신.

    실시간 기록이 없던 날(기록 시작 전·타이머 중단)을 메우는 용도. 새로 넣는 줄은 포착 시각을 알 수 없으므로
    captured_at 에 날짜만(YYYY-MM-DD) → MCP·화면이 '포착시각 모름(마감 기준 보충)'으로 표시.
    이미 있는 줄은 값만 마감 값으로 갱신. 장중(09:00~20:05)에는 거부.
    """
    now = session.now_kst()
    if now.weekday() < 5 and (9, 0) <= (now.hour, now.minute) <= FINAL_UNTIL:
        return {"skipped": "장중에는 보충 안 함 (20:05 뒤에)"}
    conn = db.connect(readonly=True)
    try:
        cond_id = turtle_cond_id(conn)
    finally:
        conn.close()
    if cond_id is None:
        return {"skipped": f"조건식 '{TURTLE_NAME}' 없음"}
    stocks = asyncio.run(_snapshot(client.ensure_token(), cond_id))
    if not stocks:
        return {"snapshot": 0, "new": 0}
    day, _ = _quotes(client, [stocks[0]["code"]])
    if len(day) != 8:
        return {"skipped": "시세 날짜를 못 받음"}
    r = apply_snapshot(client, stocks, day, refresh_program=True,
                       captured_at=f"{day[:4]}-{day[4:6]}-{day[6:]}")
    print(f"[turtle] {day} 마감 기준 보충 — {r}")
    return {**r, "date": day}


def captures(conn, date: str) -> list[dict]:
    """그 날(YYYYMMDD) 목록 (포착 시각 순)."""
    return [dict(r) for r in conn.execute(
        "SELECT code, name, captured_at, price, trade_value, program_net_qty, program_net_amt, "
        "market_cap, change_rate FROM turtle_captures WHERE date=? ORDER BY captured_at, code", (date,))]


def capture_dates(conn, limit: int = 20) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT date, COUNT(*) FROM turtle_captures GROUP BY date ORDER BY date DESC LIMIT ?", (limit,))]
