"""'터틀' 조건검색식 목록 기록 (조회 전용 — trp-turtle.timer + MCP get_turtle_captures 호출 때).

키움 조건검색식 중 이름이 정확히 '터틀' 인 것의 목록을 turtle_captures 에 날짜·종목당 한 줄로 둔다.
목록 = 지금(과거 날짜는 15:30 마감 때) 조건 안에 있는 종목. 조건에서 빠진 종목은 지운다.

- 장중(평일 09:01~15:30) 1분마다: 새로 나타난 종목 추가(포착 시각을 알려고), 빠진 종목 삭제
- 장중에 MCP 로 오늘 목록을 부르면: 그 순간 다시 조회해 추가·삭제 + 남은 종목 값 갱신 (backend/web/mcp.py)
- 15:31~15:35 마감 확정: 목록·값을 15:30 마감 기준으로 한 번 맞춤 → 지난 날짜는 이 값만 남는다

한 줄의 값:
- 포착 시각  : 처음 잡힌 스냅숏 시각(KST, 최대 1분 늦음). 빠졌다 다시 들어오면 다시 들어온 시각
- 포착 가격  : 처음 잡힌 순간의 현재가(조건검색 결과 FID 10)
- 거래대금   : ka10095 trde_prica(백만원) × 1,000,000 → 원. 당일 누적 (장중 = 마지막 갱신 때, 지난 날 = 마감)
- 프로그램 순매수(주): ka90008 가장 최근 행 prm_netprps_qty, 당일 누적 (위와 같은 기준)
- 시가총액   : ka10095 mac(억원) × 100,000,000 → 원 (위와 같은 기준)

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
WATCH_UNTIL = (15, 30)          # 15:30 까지 (KRX 정규장)
FINAL_FROM, FINAL_UNTIL = (15, 31), (15, 35)   # 마감 확정 회차 (실패하면 35분까지 매분 재시도)
FINAL_META = "turtle_final_date"                # 마감 확정을 마친 마지막 날(YYYYMMDD)
PATH_MRKCOND = "/api/dostk/mrkcond"
TR_PROGRAM_TIME = "ka90008"     # 종목시간별프로그램매매추이
PROGRAM_TIME_KEY = "stk_tm_prm_trde_trnsn"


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


def turtle_cond_id(conn) -> str | None:
    row = conn.execute("SELECT cond_id FROM conditions WHERE name=?", (TURTLE_NAME,)).fetchone()
    return row[0] if row else None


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
    """ka10095 → (응답 날짜, {code: (거래대금 원, 시가총액 원)})."""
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
                         abs(mac) * 100_000_000 if mac is not None else None)
    return day, out


def _program_net_qty(client: KiwoomClient, code: str, today: str) -> int | None:
    """ka90008 가장 최근 행의 프로그램 순매수 수량(주, 당일 누적). 실패하면 None."""
    try:
        payload, _, _ = client.request(PATH_MRKCOND, TR_PROGRAM_TIME,
                                       {"amt_qty_tp": "2", "stk_cd": code, "date": today})
    except Exception as e:
        print(f"[turtle] {code} 프로그램 조회 실패: {e}")
        return None
    rows = payload.get(PROGRAM_TIME_KEY) or []
    return signed_int(rows[0].get("prm_netprps_qty")) if rows else None


def is_live(now=None) -> bool:
    """오늘 목록이 아직 움직이는 시간(평일 09:01~15:30)인가."""
    n = now or session.now_kst()
    return n.weekday() < 5 and WATCH_FROM <= (n.hour, n.minute) <= WATCH_UNTIL


def is_final_window(now=None) -> bool:
    """마감 확정 회차(평일 15:31~15:35 — 15:30 마감 기준으로 목록·값을 한 번 맞춤)."""
    n = now or session.now_kst()
    return n.weekday() < 5 and FINAL_FROM <= (n.hour, n.minute) <= FINAL_UNTIL


def apply_snapshot(client: KiwoomClient, stocks: list[dict], today: str,
                   refresh_all: bool, dry: bool = False) -> dict:
    """스냅숏 한 번을 오늘 기록에 반영.

    - 새로 나타난 종목: 추가 (포착 시각 = 지금, 포착 가격 = 스냅숏 현재가, 거래대금·프로그램·시총 = 지금 값)
    - 조건에서 빠진 종목: 삭제 (빠진 종목은 남기지 않음 — 목록 = 지금 조건 안에 있는 종목)
    - refresh_all=True 면 남아 있는 종목의 거래대금·프로그램 순매수·시총도 지금 값으로 갱신
      (포착 시각·포착 가격은 그대로). 장중 호출 때·15:30 마감 확정 때 씀.
    시세 날짜 ≠ today(휴장) 면 아무것도 안 씀.
    """
    conn = db.connect(readonly=True)
    try:
        stored = {r[0] for r in conn.execute("SELECT code FROM turtle_captures WHERE date=?", (today,))}
    finally:
        conn.close()
    snap = {s["code"]: s for s in stocks}
    gone = sorted(stored - snap.keys())
    new = [c for c in snap if c not in stored]
    targets = list(snap) if refresh_all else new
    day, quotes = _quotes(client, targets) if targets else ("", {})
    if day and day != today and not dry:
        print(f"[turtle] 키움 시세 날짜 {day} != 오늘 {today} → 휴장으로 보고 저장 안 함")
        return {"skipped": "휴장"}
    at = session.now_kst().isoformat(timespec="seconds")
    ins, upd = [], []
    for c in targets:
        tv, mac = quotes.get(c, (None, None))
        prog = _program_net_qty(client, c, day or today)
        if c in stored:
            upd.append((tv, prog, mac, today, c))
        else:
            s = snap[c]
            ins.append((today, c, s.get("name") or "", at, s.get("price"), tv, prog, mac))
    if dry:
        for r in ins:
            print(f"[turtle] (저장 안 함) 새 {r[1]} {r[2]} 가격 {r[4]} 거래대금 {r[5]} 프로그램 {r[6]}주 시총 {r[7]}")
        print(f"[turtle] (저장 안 함) 갱신 {len(upd)} · 빠짐 {len(gone)}")
        return {"snapshot": len(stocks), "new": len(ins), "updated": len(upd), "gone": len(gone), "dry": True}
    conn = db.connect()
    try:
        conn.executemany(
            "INSERT OR IGNORE INTO turtle_captures(date,code,name,captured_at,price,trade_value,"
            "program_net_qty,market_cap) VALUES(?,?,?,?,?,?,?,?)", ins)
        conn.executemany(
            "UPDATE turtle_captures SET trade_value=COALESCE(?,trade_value), "
            "program_net_qty=COALESCE(?,program_net_qty), market_cap=COALESCE(?,market_cap) "
            "WHERE date=? AND code=?", upd)
        if gone:
            conn.executemany("DELETE FROM turtle_captures WHERE date=? AND code=?", [(today, c) for c in gone])
        conn.commit()
    finally:
        conn.close()
    for r in ins:
        print(f"[turtle] {r[3][11:19]} 포착 {r[1]} {r[2]} 가격 {r[4]} 거래대금 {r[5]} 프로그램 {r[6]}주 시총 {r[7]}")
    if gone:
        print(f"[turtle] 빠짐(삭제) {', '.join(gone)}")
    return {"snapshot": len(stocks), "new": len(ins), "updated": len(upd), "gone": len(gone)}


def run_turtle_watch(client: KiwoomClient, force: bool = False, dry: bool = False) -> dict:
    """타이머 1회. 장중(09:01~15:30) = 새 종목 추가·빠진 종목 삭제(값 갱신은 새 종목만 — 호출량 절약).
    15:31~15:35 = 마감 확정(목록·값 전부 15:30 마감 기준으로, 하루 한 번 — 성공하면 meta 에 표시).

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
    stocks = asyncio.run(_snapshot(client.ensure_token(), cond_id))
    r = apply_snapshot(client, stocks, today, refresh_all=final, dry=dry)
    if final and not r.get("skipped"):
        conn = db.connect()
        try:
            db.meta_set(conn, FINAL_META, today)
            conn.commit()
        finally:
            conn.close()
        print(f"[turtle] {today} 15:30 마감 기준 확정 — {r}")
    return r


def run_turtle_eod(client: KiwoomClient) -> dict:
    """장 마감 뒤 보충: 지금 '터틀' 결과(= 마지막 장 마감 기준)를 그 장 날짜로 저장.

    실시간 기록이 없던 날(기록 시작 전·타이머 중단)을 메우는 용도. 포착 시각은 알 수 없으므로
    captured_at 에 날짜만(YYYY-MM-DD) 넣는다 → MCP 가 '포착시각 모름(마감 기준 보충)'으로 표시.
    가격·거래대금·프로그램·시총은 마감 값. 그날 이미 있는 종목은 건드리지 않는다. 장중에는 거부.
    """
    now = session.now_kst()
    if now.weekday() < 5 and (9, 0) <= (now.hour, now.minute) <= (15, 40):
        return {"skipped": "장중에는 보충 안 함 (마감 뒤에)"}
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
    day, quotes = _quotes(client, [s["code"] for s in stocks])
    if len(day) != 8:
        return {"skipped": "시세 날짜를 못 받음"}
    conn = db.connect(readonly=True)
    try:
        seen = {r[0] for r in conn.execute("SELECT code FROM turtle_captures WHERE date=?", (day,))}
    finally:
        conn.close()
    at = f"{day[:4]}-{day[4:6]}-{day[6:]}"
    rows = []
    for s in stocks:
        if s["code"] in seen:
            continue
        tv, mac = quotes.get(s["code"], (None, None))
        rows.append((day, s["code"], s.get("name") or "", at, s.get("price"), tv,
                     _program_net_qty(client, s["code"], day), mac))
    conn = db.connect()
    try:
        conn.executemany(
            "INSERT OR IGNORE INTO turtle_captures(date,code,name,captured_at,price,trade_value,"
            "program_net_qty,market_cap) VALUES(?,?,?,?,?,?,?,?)", rows)
        conn.commit()
    finally:
        conn.close()
    print(f"[turtle] {day} 마감 기준 보충 — 스냅숏 {len(stocks)}종목, 새로 저장 {len(rows)}")
    return {"snapshot": len(stocks), "new": len(rows), "date": day}


def captures(conn, date: str) -> list[dict]:
    """그 날(YYYYMMDD) 포착 목록 (포착 시각 순)."""
    return [dict(r) for r in conn.execute(
        "SELECT code, name, captured_at, price, trade_value, program_net_qty, market_cap "
        "FROM turtle_captures WHERE date=? ORDER BY captured_at, code", (date,))]


def capture_dates(conn, limit: int = 20) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT date, COUNT(*) FROM turtle_captures GROUP BY date ORDER BY date DESC LIMIT ?", (limit,))]

