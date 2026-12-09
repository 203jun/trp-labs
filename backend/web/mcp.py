"""MCP 서버 (claude.ai '사용자 지정 커넥터'용, 시험판 — 조회 전용).

claude.ai 대화에서 Claude 가 TRP 데이터(종목·일봉·투자자동향·리포트·공시·장부)를 직접 읽게 한다.
- 주소: https://<서버>/mcp/<개인 토큰>   ← 이 주소 자체가 비밀번호. 사람마다 따로 발급.
  발급: python -m backend.collector.cli mcp-token 아이디   (다시 발급하면 이전 주소는 무효)
- 전송: MCP Streamable HTTP 의 '상태 없는 JSON 응답' 방식(POST 한 번 = JSON-RPC 한 번).
  GET(SSE 스트림)은 쓰지 않으므로 405.
- 이 시험판은 읽기만 한다. 장부 저장·매매/주문 관련 기능은 없다(키움 API 도 부르지 않음 — DB 만 읽음).
"""
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from .. import db
from . import ledger as ledger_mod

router = APIRouter()

SERVER_INFO = {"name": "trp-labs", "title": "TRP Labs", "version": "0.1"}
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
INSTRUCTIONS = (
    "TRP Labs 는 두 사람이 함께 쓰는 한국 주식 정보 시스템이다. 이 도구들은 TRP DB 를 읽기만 한다. "
    "종목은 이름이나 6자리 코드로 찾는다(search_stock). 장부는 두 사람이 정리해 온 종목별 문답 기록이다. "
    "숫자를 말할 때는 도구가 준 기준일을 함께 말한다.")


# ==================== 토큰 ====================

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _ensure_table(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS mcp_tokens ("
                 "username TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, "
                 "created_at TEXT, last_used_at TEXT)")


def issue_token(username: str) -> str:
    """새 토큰 발급(이전 토큰은 무효). 토큰 원문은 여기서 한 번만 돌려주고 DB 에는 해시만 남긴다."""
    token = secrets.token_urlsafe(32)
    conn = db.connect()
    try:
        _ensure_table(conn)
        if not conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise ValueError(f"계정 없음: {username}")
        conn.execute("INSERT OR REPLACE INTO mcp_tokens(username, token_hash, created_at) VALUES(?,?,?)",
                     (username, _hash(token), datetime.now(timezone.utc).isoformat(timespec="seconds")))
        conn.commit()
    finally:
        conn.close()
    return token


def revoke_token(username: str) -> bool:
    conn = db.connect()
    try:
        _ensure_table(conn)
        n = conn.execute("DELETE FROM mcp_tokens WHERE username=?", (username,)).rowcount
        conn.commit()
        return n > 0
    finally:
        conn.close()


def _token_user(token: str) -> str | None:
    if not token or len(token) < 20:
        return None
    conn = db.connect()
    try:
        _ensure_table(conn)
        row = conn.execute(
            "SELECT t.username FROM mcp_tokens t JOIN users u ON u.username=t.username "
            "WHERE t.token_hash=?", (_hash(token),)).fetchone()
        if row:
            conn.execute("UPDATE mcp_tokens SET last_used_at=? WHERE username=?",
                         (datetime.now(timezone.utc).isoformat(timespec="seconds"), row[0]))
            conn.commit()
        return row[0] if row else None
    finally:
        conn.close()


# ==================== 도구 ====================

def _d(s: str | None) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 and s.isdigit() else (s or "")


def _resolve(conn, stock: str) -> dict:
    """이름 또는 6자리 코드 → 종목 1개. 못 찾거나 여럿이면 ValueError(후보 포함)."""
    q = (stock or "").strip()
    if not q:
        raise ValueError("종목 이름이나 6자리 코드를 주세요.")
    row = conn.execute("SELECT code, name, market, sector FROM stocks WHERE code=? OR name=?",
                       (q, q)).fetchone()
    if row:
        return dict(row)
    cands = [f"{r['name']}({r['code']})" for r in conn.execute(
        "SELECT code, name FROM stocks WHERE name LIKE ? ORDER BY length(name), name LIMIT 10",
        (f"%{q}%",))]
    if len(cands) == 1:
        code = cands[0][-7:-1]
        return dict(conn.execute("SELECT code, name, market, sector FROM stocks WHERE code=?",
                                 (code,)).fetchone())
    raise ValueError(f"'{q}' 종목을 하나로 정할 수 없음. 후보: {', '.join(cands) or '없음'}")


def t_search_stock(conn, query: str) -> dict:
    q = (query or "").strip()
    rows = [dict(r) for r in conn.execute(
        "SELECT code, name, market, sector FROM stocks WHERE code=? OR name LIKE ? "
        "ORDER BY (name=?) DESC, length(name), name LIMIT 20", (q, f"%{q}%", q))]
    return {"count": len(rows), "stocks": rows}


def t_get_prices(conn, stock: str, days: int = 60) -> dict:
    s = _resolve(conn, stock)
    days = max(1, min(int(days or 60), 500))
    rows = [dict(r) for r in conn.execute(
        "SELECT date, open, high, low, close, volume, trade_value, is_final FROM daily_bars "
        "WHERE code=? ORDER BY date DESC LIMIT ?", (s["code"], days))]
    rows.reverse()
    for r in rows:
        r["date"] = _d(r["date"])
        r["잠정"] = not r.pop("is_final")
    info = conn.execute("SELECT * FROM stock_info WHERE code=?", (s["code"],)).fetchone()
    return {"stock": s, "unit": "원, 거래량=주, 거래대금=원(키움 원값)",
            "bars": rows, "stock_info": dict(info) if info else None}


def t_get_investor_flows(conn, stock: str, days: int = 20) -> dict:
    s = _resolve(conn, stock)
    days = max(1, min(int(days or 20), 250))
    rows = [dict(r) for r in conn.execute(
        "SELECT date, close, change_rate, individual, foreign_ AS foreign_net, institution, "
        "fin_invest, insurance, trust, etc_fin, bank FROM investor_flows "
        "WHERE code=? ORDER BY date DESC LIMIT ?", (s["code"], days))]
    rows.reverse()
    for r in rows:
        r["date"] = _d(r["date"])
    return {"stock": s, "note": "순매수 수량(주). 양수=순매수, 음수=순매도. 서버 배치가 매일 저녁 저장.",
            "rows": rows}


def t_get_reports_disclosures(conn, stock: str, days: int = 90) -> dict:
    s = _resolve(conn, stock)
    days = max(1, min(int(days or 90), 730))
    since = (datetime.now() - timedelta(days=days)).strftime("%Y%m%d")
    reports = [dict(r) for r in conn.execute(
        "SELECT date, broker, title, author, opinion, target_price, summary FROM reports "
        "WHERE code=? AND date>=? ORDER BY date DESC LIMIT 40", (s["code"], since))]
    for r in reports:
        r["date"] = _d(r["date"])
    discs = [dict(r) for r in conn.execute(
        "SELECT rcept_dt, title, submitter, rcept_no FROM disclosures "
        "WHERE code=? AND rcept_dt>=? ORDER BY rcept_dt DESC LIMIT 60", (s["code"], since))]
    for r in discs:
        r["rcept_dt"] = _d(r["rcept_dt"])
        r["url"] = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r.pop('rcept_no')}"
    watched = conn.execute("SELECT 1 FROM report_watch WHERE code=?", (s["code"],)).fetchone()
    return {"stock": s, "since": _d(since), "reports": reports, "disclosures": discs,
            "note": None if watched else "이 종목은 리포트 '매일 수집'이 꺼져 있어 리포트가 비어 있을 수 있음."}


def t_list_ledgers(conn) -> dict:
    rows = [dict(r) for r in conn.execute(
        "SELECT l.id, l.kind, l.target, l.organized_at, l.updated_by, l.updated_at, "
        "(SELECT COUNT(*) FROM ledger_items i WHERE i.ledger_id=l.id) AS questions "
        "FROM ledgers l ORDER BY l.kind, l.target")]
    return {"count": len(rows), "ledgers": rows}


def t_get_ledger(conn, target: str) -> dict:
    q = (target or "").strip()
    lg = None
    if q.isdigit() and len(q) != 6:
        lg = conn.execute("SELECT * FROM ledgers WHERE id=?", (int(q),)).fetchone()
    if not lg:
        lg = conn.execute("SELECT * FROM ledgers WHERE target=? ORDER BY kind='종목' DESC", (q,)).fetchone()
    if not lg:   # 종목 코드·이름으로 연결된 장부
        try:
            s = _resolve(conn, q)
            lg = conn.execute("SELECT l.* FROM ledger_stocks ls JOIN ledgers l ON l.id=ls.ledger_id "
                              "WHERE ls.code=? ORDER BY l.kind='종목' DESC", (s["code"],)).fetchone()
        except ValueError:
            pass
    if not lg:
        return {"found": False, "message": f"'{q}' 장부 없음. list_ledgers 로 목록을 확인하세요."}
    card = conn.execute("SELECT raw, saved_by, saved_at FROM ledger_cards WHERE ledger_id=? "
                        "ORDER BY id DESC LIMIT 1", (lg["id"],)).fetchone()
    return {"found": True, "id": lg["id"], "kind": lg["kind"], "target": lg["target"],
            "updated_by": lg["updated_by"], "updated_at": lg["updated_at"],
            "markdown": ledger_mod.to_markdown(dict(lg), ledger_mod._items(conn, lg["id"])),
            "card": dict(card) if card else None}


_STOCK = {"stock": {"type": "string", "description": "종목 이름(예: 효성중공업) 또는 6자리 코드"}}
TOOLS = [
    {"name": "search_stock", "title": "종목 찾기",
     "description": "이름 일부나 6자리 코드로 종목을 찾는다(코스피·코스닥 개별종목).",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
     "fn": t_search_stock},
    {"name": "get_prices", "title": "일봉",
     "description": "종목의 최근 일봉(시가·고가·저가·종가·거래량·거래대금)과 기본정보. 잠정=장중 미확정 값.",
     "inputSchema": {"type": "object", "properties": {**_STOCK, "days": {
         "type": "integer", "description": "최근 며칠 (기본 60, 최대 500)"}}, "required": ["stock"]},
     "fn": t_get_prices},
    {"name": "get_investor_flows", "title": "투자자별 매매동향",
     "description": "종목의 일별 투자자별 순매수(개인·외국인·기관 등).",
     "inputSchema": {"type": "object", "properties": {**_STOCK, "days": {
         "type": "integer", "description": "최근 며칠 (기본 20)"}}, "required": ["stock"]},
     "fn": t_get_investor_flows},
    {"name": "get_reports_disclosures", "title": "리포트·공시",
     "description": "종목의 최근 증권사 리포트(의견·목표가·요약)와 DART 공시 목록.",
     "inputSchema": {"type": "object", "properties": {**_STOCK, "days": {
         "type": "integer", "description": "최근 며칠 (기본 90)"}}, "required": ["stock"]},
     "fn": t_get_reports_disclosures},
    {"name": "list_ledgers", "title": "장부 목록",
     "description": "TRP 에 저장된 장부(종목·섹터·시황별 문답 정리) 목록.",
     "inputSchema": {"type": "object", "properties": {}}, "fn": t_list_ledgers},
    {"name": "get_ledger", "title": "장부 읽기",
     "description": "장부 하나를 마크다운으로 읽는다(최신 카드 포함). 대상 이름·종목 코드·장부 id 로 찾는다.",
     "inputSchema": {"type": "object", "properties": {"target": {
         "type": "string", "description": "장부 대상 이름(예: 효성중공업, 전력기기), 종목 코드, 또는 장부 id"}},
         "required": ["target"]},
     "fn": t_get_ledger},
]
for _t in TOOLS:
    _t["annotations"] = {"readOnlyHint": True, "openWorldHint": False}
_BY_NAME = {t["name"]: t for t in TOOLS}


# ==================== JSON-RPC ====================

def _result(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _call_tool(name: str, args: dict) -> dict:
    tool = _BY_NAME.get(name)
    if not tool:
        raise KeyError(name)
    conn = db.connect(readonly=True)
    try:
        out = tool["fn"](conn, **(args or {}))
        text = json.dumps(out, ensure_ascii=False, default=str)
        return {"content": [{"type": "text", "text": text}], "isError": False}
    except (ValueError, TypeError) as e:
        return {"content": [{"type": "text", "text": f"오류: {e}"}], "isError": True}
    finally:
        conn.close()


def _handle(msg: dict, user: str):
    """요청 하나 처리. 알림(id 없음)이면 None."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
    method, mid, params = msg["method"], msg.get("id"), msg.get("params") or {}
    if mid is None:
        return None   # notifications/initialized 등
    if method == "initialize":
        want = params.get("protocolVersion")
        return _result(mid, {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0],
                             "capabilities": {"tools": {"listChanged": False}},
                             "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS})
    if method == "ping":
        return _result(mid, {})
    if method == "tools/list":
        return _result(mid, {"tools": [{k: v for k, v in t.items() if k != "fn"} for t in TOOLS]})
    if method == "tools/call":
        try:
            return _result(mid, _call_tool(params.get("name"), params.get("arguments") or {}))
        except KeyError:
            return _error(mid, -32602, f"Unknown tool: {params.get('name')}")
    return _error(mid, -32601, f"Method not found: {method}")


@router.post("/mcp/{token}")
async def mcp_post(token: str, request: Request):
    user = _token_user(token)
    if not user:
        return JSONResponse({"detail": "invalid token"}, status_code=404)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(_error(None, -32700, "Parse error"), status_code=400)
    if isinstance(body, list):
        out = [r for r in (_handle(m, user) for m in body) if r is not None]
        return JSONResponse(out) if out else Response(status_code=202)
    res = _handle(body, user)
    return JSONResponse(res) if res is not None else Response(status_code=202)


@router.api_route("/mcp/{token}", methods=["GET", "DELETE"])
async def mcp_other(token: str):
    return Response(status_code=405, headers={"Allow": "POST"})
