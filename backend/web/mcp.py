"""MCP 서버 (claude.ai '사용자 지정 커넥터'용, 시험판 — 조회 전용).

claude.ai 대화에서 Claude 가 TRP 데이터(종목·일봉·투자자동향·리포트·공시·장부)를 직접 읽게 한다.
- 주소: https://<서버>/mcp/<개인 토큰>   ← 이 주소 자체가 비밀번호. 사람마다 따로 발급.
  발급: python -m backend.collector.cli mcp-token 아이디   (다시 발급하면 이전 주소는 무효)
- 전송: MCP Streamable HTTP 의 '상태 없는 JSON 응답' 방식(POST 한 번 = JSON-RPC 한 번).
  GET(SSE 스트림)은 쓰지 않으므로 405.
- 쓰기는 장부 저장(save_ledger)·기업정보 저장(save_profile)·HTML 자료 저장(save_html)·카드 저장(save_card)뿐. 매매/주문 관련 기능은 없다(키움 API 도 부르지 않음 — DB 만 씀).
- 장부 생성(스터디): study_start → 문답 → "장부 마감" → study_finish → "저장" → save_ledger (study.py)
- 기업정보: profile_start(공통 + 섹션 프롬프트) → 작성 → "저장" → save_profile (profile.py)
- HTML 자료: html_start(프롬프트 'HTML 자료' + 장부 + 기업정보) → 의도·목차·작성 → "저장" → save_html (ledger.py)
- 터틀 포착: get_turtle_captures(날짜) — 조건검색식 '터틀' 장중 포착 기록(turtle_captures, collector/turtle.py 가 1분마다 저장) 읽기 전용
- 카드: card_start(프롬프트 '카드 만들기' + 장부·기업정보·리포트공시·가격위치·이전 카드 + 계획 칸 고정 지시·가격대 후보) → 초안·대조·점검 → "저장" → save_card (card.py)
- 계획 칸: 가격선(위 2·위 1·아래 1·아래 2)은 카드 만들기·주간 갱신 AI 가 서버 가격대 후보에서 고름(±2% 검사, 빠진 칸은 서버 자동 선) + 알림 선(plan.py, 2026-12-31). 가격대 후보 보기: get_levels (levels.py)
- 스터디 시작 프롬프트 뒤에도 가격대 후보(고정 지시)를 붙인다
"""
import hashlib
import json
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from .. import db
from . import card as card_mod, classify as class_mod, daily as daily_mod, ledger as ledger_mod, profile, study
from . import levels as levels_mod, market_brief as market_mod, market_close as close_mod, plan as plan_mod, refresh as refresh_mod
from .plan import PLAN_SCHEMA

router = APIRouter()


class _MaskToken(logging.Filter):
    """uvicorn 접속 기록(journald)에 /mcp/<토큰> 이 그대로 남지 않게 /mcp/**** 로 가린다."""
    _re = re.compile(r"/mcp/[^\s\"?]+")

    def filter(self, record):
        if record.args and isinstance(record.args, tuple):
            record.args = tuple(self._re.sub("/mcp/****", a) if isinstance(a, str) else a
                                for a in record.args)
        elif isinstance(record.msg, str) and "/mcp/" in record.msg:
            record.msg = self._re.sub("/mcp/****", record.msg)
        return True


logging.getLogger("uvicorn.access").addFilter(_MaskToken())

SERVER_INFO = {"name": "trp-labs", "title": "TRP Labs", "version": "0.10"}
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
INSTRUCTIONS = (
    "TRP Labs 는 두 사람이 함께 쓰는 한국 주식 정보 시스템이다. 이 도구들은 TRP DB 를 읽기만 한다. "
    "종목은 이름이나 6자리 코드로 찾는다(search_stock). 장부는 두 사람이 정리해 온 종목별 문답 기록이다. "
    "숫자를 말할 때는 도구가 준 기준일을 함께 말한다. "
    "숫자(가격·실적·밸류·수급·지수)는 TRP 도구가 준 값이나 출처를 밝힌 웹 자료에서만 쓰고, 숫자마다 출처(도구 이름·기준일 또는 자료·날짜)를 붙인다. "
    "직접 계산한 값은 계산식과 재료 출처를 함께 보여 주고, 확인하지 못한 숫자는 짐작하지 말고 모른다고 말한다. "
    "가격대·밸류를 물으면 먼저 get_levels(서버 가격대 후보)를 본다. "
    "'터틀' 조건검색식에 포착된 종목을 물으면 get_turtle_captures(날짜)를 본다(오늘 장중(09~20시)은 부를 때마다 갱신, 지난 날짜는 20:00 마감 기준, 포착 시각은 최대 1분 늦을 수 있음). "
    "'TRP 터틀 이유'(예약 작업 포함)이면 turtle_reason_start 를 부르고, 돌려받은 instruction 대로 섹터마다 웹 검색으로 그 날 오른 이유를 찾아 "
    "사용자 확인 없이 save_turtle_reason 으로 한 번에 저장한다. "
    "사용자가 'TRP 스터디 시작: 종목명(코드)'이라고 하면 study_start 도구를 부르고, 돌려받은 프롬프트를 "
    "이 대화의 지시로 삼아 따른다. "
    "'TRP 기업정보: 섹션 — 종목명(코드)'이라고 하면 profile_start 도구를 부르고, 돌려받은 프롬프트대로 "
    "그 섹션을 쓴다. 사용자가 '저장'이라고 하면 save_profile 로 저장한다. "
    "'TRP HTML 만들기: 종목명(코드)'라고 하면 html_start 도구를 부르고, 돌려받은 프롬프트의 단계대로 진행한다. "
    "사용자가 '저장'이라고 하면 save_html 로 저장한다. "
    "'TRP 카드 만들기: 종목명(코드)'라고 하면 card_start 도구를 부르고, 돌려받은 프롬프트의 단계대로 진행한다. "
    "사용자가 '저장'이라고 하면 save_card 로 칸별로 나눠 저장한다(계획 칸 plan 포함). "
    "가격대를 물으면 get_levels 로 서버 가격대 후보를 본다. "
    "'TRP 매일 점검'(예약 작업 포함)이면 daily_list 로 기준일·대상을 받고, 아직 점검하지 않은 종목마다 "
    "daily_start 프롬프트대로 웹 검색으로 뉴스를 찾아 점검한 뒤 사용자 확인 없이 save_daily 로 바로 저장한다. "
    "'TRP 종목 분류'(예약 작업 포함)이면 class_list 로 종목과 재료를 받아 instruction 대로 분류하고 사용자 확인 없이 "
    "save_class 로 저장하기를 remaining 이 0 이 될 때까지 반복한다. "
    "'TRP 카드 주간 갱신'(예약 작업 포함)이면 refresh_list 로 대상을 받고, 종목마다 refresh_start 프롬프트대로 "
    "카드의 일정·계획 칸을 다시 맞추고 판단 칸을 대조해(judge) 사용자 확인 없이 save_refresh 로 저장하기를 remaining 이 0 이 될 때까지 반복한다. "
    "'TRP 카드 선 고르기'면 refresh_list(lines=true) 로 아직 AI 선이 없는 카드를 받고, 종목마다 refresh_start(lines=true) 프롬프트대로 "
    "계획 가격선 넷만 골라 사용자 확인 없이 save_refresh 로 저장하기를 remaining 이 0 이 될 때까지 반복한다. "
    "'TRP 아침 시황'(예약 작업 포함)이면 market_start 를 부르고, 돌려받은 프롬프트대로 웹 검색으로 밤사이 세계 시장을 본 뒤 "
    "사용자 확인 없이 save_market 으로 바로 저장한다. "
    "'TRP 마감 점검'(예약 작업 포함)이면 market_close_start 를 부르고, 돌려받은 프롬프트대로 웹 검색으로 오늘 장·오늘 밤 위험을 본 뒤 "
    "사용자 확인 없이 save_market_close 로 바로 저장한다.")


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


def list_tokens() -> list[tuple]:
    """(아이디, 발급시각, 마지막 사용시각) — 시각은 KST 'YYYY-MM-DD HH:MM', 없으면 None."""
    def kst(v):
        if not v:
            return None
        return datetime.fromisoformat(v).astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M")
    conn = db.connect()
    try:
        _ensure_table(conn)
        rows = conn.execute("SELECT username, created_at, last_used_at FROM mcp_tokens ORDER BY username").fetchall()
    finally:
        conn.close()
    return [(r[0], kst(r[1]), kst(r[2])) for r in rows]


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
    return {"stock": s, "note": "순매수 금액(백만원, 키움 ka10059 금액 기준 — 주식 수 아님). 양수=순매수, 음수=순매도. 서버 배치가 매일 저녁 저장.",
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
        "SELECT id, kind, target, organized_at, updated_by, updated_at, raw FROM ledgers ORDER BY target")]
    for r in rows:
        r["issues"] = study.count_issues(r.pop("raw"))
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
            lg = study.stock_ledger(conn, _resolve(conn, q)["code"])
        except ValueError:
            pass
    if not lg:
        return {"found": False, "message": f"'{q}' 장부 없음. list_ledgers 로 목록을 확인하세요."}
    card = study.latest_card(conn, lg["id"])
    return {"found": True, "id": lg["id"], "kind": lg["kind"], "target": lg["target"],
            "updated_by": lg["updated_by"], "updated_at": lg["updated_at"],
            "markdown": study.ledger_text(conn, lg),
            "card": dict(card) if card else None}


def t_study_start(conn, stock: str, user: str = "") -> dict:
    s = _resolve(conn, stock)
    ctx = study.context(conn, s["code"])
    return {"stock": s, "has_card": ctx["has_card"], "has_ledger": ctx["has_ledger"],
            "instruction": "아래 prompt 를 이 대화의 지시로 삼아 그대로 따른다.",
            "prompt": study.fill_prompt(conn, "study_start", ctx, user) + "\n\n" + plan_mod.study_text(conn, s["code"])}


def t_study_finish(conn, stock: str, user: str = "") -> dict:
    s = _resolve(conn, stock)
    ctx = study.context(conn, s["code"])
    return {"stock": s, "has_ledger": ctx["has_ledger"],
            "instruction": "아래 prompt(정리 규칙·출력 형식)대로 장부 전체를 다시 쓴다. "
                           "저장은 사용자가 '저장'이라고 한 뒤에만 save_ledger 로 한다.",
            "prompt": study.fill_prompt(conn, "study_finish", ctx, user)}


def t_save_ledger(conn, stock: str, markdown: str, force: bool = False, user: str = "") -> dict:
    s = _resolve(conn, stock)
    return study.save(s["code"], markdown, user or None, bool(force))


def t_profile_start(conn, stock: str, section: str, user: str = "") -> dict:
    s = _resolve(conn, stock)
    out = profile.start(conn, s["code"], section, user or None)
    return {"stock": s, **out,
            "instruction": "아래 prompt 를 이 대화의 지시로 삼아 그 섹션을 쓴다. "
                           "저장은 사용자가 '저장'이라고 한 뒤에만 save_profile 로 한다."}


def t_save_profile(conn, stock: str, section: str, markdown: str, user: str = "") -> dict:
    s = _resolve(conn, stock)
    return profile.save(s["code"], section, markdown, user or None)


def t_html_start(conn, stock: str, user: str = "") -> dict:
    s = _resolve(conn, stock)
    ctx = study.context(conn, s["code"])
    if not ctx["has_ledger"]:
        raise ValueError(f"{s['name']} 장부가 없습니다. 스터디로 장부를 먼저 만드세요.")
    return {"stock": s, "has_profile": ctx["profile"] != "없음",
            "instruction": "아래 prompt 를 이 대화의 지시로 삼아 단계대로 진행한다(1단계 의도 묻기부터). "
                           "저장은 사용자가 '저장'이라고 한 뒤에만 save_html 로 한다.",
            "prompt": study.fill_prompt(conn, "html", ctx, user)}


def t_save_html(conn, stock: str, html: str, user: str = "") -> dict:
    s = _resolve(conn, stock)
    lg = study.stock_ledger(conn, s["code"])
    if lg is None:
        raise ValueError(f"{s['name']} 장부가 없습니다.")
    info = ledger_mod.save_html(lg["id"], html, user or None)
    return {"saved": True, "stock": f"{s['name']}({s['code']})", "versions": info["versions"],
            "message": f"{s['name']} 장부의 HTML 자료 {info['versions']}번째 판으로 저장. "
                       "장부 화면의 [HTML 자료] 탭에서 볼 수 있음."}


def t_card_start(conn, stock: str, user: str = "") -> dict:
    s = _resolve(conn, stock)
    ctx = study.context(conn, s["code"])
    if not ctx["has_ledger"]:
        raise ValueError(f"{s['name']} 장부가 없습니다. 스터디로 장부를 먼저 만드세요.")
    return {"stock": s, "has_card": ctx["has_card"], "has_profile": ctx["profile"] != "없음",
            "instruction": "아래 prompt 를 이 대화의 지시로 삼아 단계대로 진행한다(1단계부터). 프롬프트 끝의 "
                           "'계획 칸' 고정 지시도 함께 따른다(가격선 넷은 [가격대 후보 — 전체]에서만 고르고 선마다 이유, 알림 선은 닿으면 볼 것까지). "
                           "저장은 사용자가 '저장'이라고 한 뒤에만 save_card 로 한다.",
            "prompt": study.fill_prompt(conn, "card", ctx, user) + "\n\n" + plan_mod.guide_text(conn, s["code"])}


def t_save_card(conn, stock: str, card, user: str = "") -> dict:
    s = _resolve(conn, stock)
    lg = study.stock_ledger(conn, s["code"])
    if lg is None:
        raise ValueError(f"{s['name']} 장부가 없습니다.")
    out = card_mod.save(lg["id"], card, user or None, code=s["code"])
    msg = (f"{s['name']} 카드 {out['versions']}번째 판으로 저장(기준일 {out['as_of']}). "
           "종목상세 맨 위 핵심사항과 장부 화면 [카드] 탭에서 볼 수 있음. 들어간 칸은 saved_fields 참고.")
    if out["ignored"]:
        msg += (" 주의: 칸 정의에 없는 이름이라 저장되지 않은 칸이 있음(ignored). 도구 설명이 오래됐을 수 있으니 "
                "사용자에게 커넥터를 새로 고치라고 알리고, 칸 이름을 save_card 입력 형식에 맞춰 다시 저장할 것.")
    pl = (out.get("plan") or {})
    if pl.get("notes"):
        msg += " 계획 선: 서버가 바꾼 칸이 있음(plan_notes) — 사용자에게 그대로 알릴 것."
    return {"saved": True, "stock": f"{s['name']}({s['code']})", "versions": out["versions"],
            "as_of": out["as_of"], "saved_fields": out["saved"], "ignored": out["ignored"],
            "plan_lines": [f"{x['role']} {x['lo']:,}~{x['hi']:,} ({plan_mod.SRC.get(x.get('src'), '')}"
                           + (", ◆ 알림" if x.get("alert") else "") + ")" for x in pl.get("levels") or []],
            "plan_notes": pl.get("notes") or [], "message": msg}


def t_get_levels(conn, stock: str, all: bool = False) -> dict:      # noqa: A002 — 도구 입력 이름
    s = _resolve(conn, stock)
    lv = levels_mod.compute(conn, s["code"])
    return {"stock": s, "base_date": lv["base_date"], "close": lv["close"],
            "text": levels_mod.to_text(lv, all_zones=bool(all)), "valuation": levels_mod.valuation_text(conn, s["code"]),
            "note": "TRP 서버가 일봉·매물대·평균단가·이평·수급·밸류·리포트(참고: 고저·심리)로 계산한 가격대 후보(같은 데이터면 늘 같은 값). "
                    "먼저 볼 구간만 text 에 있음(all=true 면 전부). 지킴 % = 과거 비슷한 구간이 닿은 뒤 20거래일 지켜진 비율. "
                    "valuation = 재무(컨센서스·네이버) 해마다 EPS·BPS와 연말 종가로 낸 PER·PBR — 밸류 계산은 이 숫자로, 계산식과 함께."}


def t_daily_list(conn) -> dict:
    quiet = daily_mod.auto_quiet()          # 조용한 날은 서버가 먼저 저장 (AI 점검 건너뜀, 2026-12-19)
    out = daily_mod.targets(conn)
    out["quiet_saved"] = quiet
    out["instruction"] = ("checked 가 비어 있고 new_data 가 true 인 종목마다 daily_start → (웹 검색) → save_daily 순서로 "
                          "하나씩 끝낸다. new_data 가 false 면(지난 점검 뒤 새 일봉 없음) 점검하지 말고 요약에 '새 데이터 없음'으로 적는다. "
                          "warnings 가 있으면 각 점검의 '무슨 일'에 반영하고 마지막 요약에도 적는다. "
                          "기준일 데이터가 아예 없으면(배치 실패) 점검하지 말고 그 사실만 보고한다. "
                          "quiet_saved 는 서버가 '조용한 날'(공시·리포트·신호 없고 주가·거래 평소, 가격 판정 관망)로 이미 저장한 종목 — "
                          "checked 로 나오니 점검하지 말고 마지막 요약에 '조용한 날 n종목'으로만 적는다.")
    return out


def t_daily_start(conn, stock: str, user: str = "") -> dict:
    s = _resolve(conn, stock)
    base = daily_mod.base_date(conn)
    if not base:
        raise ValueError("기준일이 없습니다 (일봉 확정 기록 없음 — 저녁 배치 확인 필요)")
    ctx = study.context(conn, s["code"])
    ctx["base_date"] = base
    done = conn.execute("SELECT verdict FROM daily_checks WHERE code=? AND base_date=?",
                        (s["code"], base)).fetchone()
    return {"stock": s, "base_date": daily_mod._d(base), "has_card": ctx["has_card"],
            "already_checked": daily_mod.vlabel(done["verdict"]) if done else None,
            "instruction": "아래 prompt 를 지시로 삼아 단계대로 점검하고, 끝나면 사용자 확인 없이 save_daily 로 저장한다 "
                           "(base_date 는 이 응답의 base_date).",
            "no_ledger": not ctx["has_ledger"],
            "prompt": study.fill_prompt(conn, "card_daily", ctx, user) + "\n\n" + daily_mod.GUIDE
                      + ("" if ctx["has_ledger"] else "\n" + daily_mod.NO_LEDGER_GUIDE)}


def t_save_daily(conn, stock: str, base_date: str, check, user: str = "") -> dict:
    s = _resolve(conn, stock)
    reason = "관심" if conn.execute("SELECT 1 FROM stock_tier WHERE code=? AND tier='focus'",
                                   (s["code"],)).fetchone() else "신호"
    tc = daily_mod.plan_touch(conn, s["code"], daily_mod._ymd(base_date))
    if tc:
        reason += " · 선 도달: " + ", ".join(daily_mod.touch_label(t) for t in tc)
    out = daily_mod.save(s["code"], base_date, check, user or None, reason)
    msg = f"{s['name']} {out['base_date']} 점검 저장 — {out['verdict']}. 들어간 칸은 saved_fields 참고."
    if out["ignored"]:
        msg += (" 주의: 칸 정의에 없는 이름이라 저장되지 않은 칸이 있음(ignored). "
                "save_daily 입력 형식의 칸 이름으로 다시 저장할 것.")
    return {"saved": True, "stock": f"{s['name']}({s['code']})", **out, "message": msg}


def t_refresh_list(conn, part: int = 0, parts: int = 1, lines: bool = False) -> dict:
    if lines:
        return refresh_mod.line_targets(conn, refresh_mod.BATCH, part, parts)
    return refresh_mod.targets(conn, refresh_mod.BATCH, part, parts)


def t_refresh_start(conn, stock: str, user: str = "", lines: bool = False) -> dict:
    s = _resolve(conn, stock)
    out = refresh_mod.start_prompt(conn, s["code"], user)
    if lines:
        return {"stock": s, "instruction": "선 고르기만: 아래 prompt 의 '지금 카드'(판단 칸)와 끝의 계획 가격선 고정 지시대로 plan.levels 넷"
                                           "(+ reason·alert·watch)을 [가격대 후보 — 전체]에서 골라 사용자 확인 없이 save_refresh(plan={levels}, note='선 AI 로 고름')로 저장한다. "
                                           "1단계(일정)·3단계(판단 대조)·웹 검색은 하지 않는다.", **out}
    return {"stock": s, "instruction": "아래 prompt 대로 카드의 일정·계획 칸을 다시 맞추고 판단 칸(투자포인트·리스크·섹터·한 줄)을 하나씩 대조해, "
                                       "사용자 확인 없이 save_refresh 로 저장한다(일정·계획이 그대로면 unchanged=true, 판단 칸에 바뀐 것이 있으면 judge). "
                                       "판단 칸 자체는 바꾸지 않는다.", **out}


def t_save_refresh(conn, stock: str, events=None, plan=None, note: str = "", unchanged: bool = False, alert: bool = False,
                   judge=None, user: str = "") -> dict:
    s = _resolve(conn, stock)
    if isinstance(events, str):
        events = json.loads(events) if events.strip() else None
    out = refresh_mod.save(s["code"], events, plan, note, user or None, bool(unchanged), bool(alert), judge)
    msg = (f"{s['name']} 주간 갱신 — " + ("바뀐 것 없음" if not out["changed"]
           else f"카드 {out['versions']}번째 판(기준일 {out['as_of']} 유지, 일정 {out['events']}개 · 계획 가격선 {out['plan_levels']}개)"))
    return {"saved": True, "stock": f"{s['name']}({s['code']})", **out, "message": msg}


def t_market_start(conn, user: str = "") -> dict:
    out = market_mod.start_prompt(conn)
    return {"instruction": "아래 prompt 대로 웹 검색으로 밤사이 세계 시장·일정을 보고 오늘 국장 판단을 쓴 뒤, "
                           "사용자 확인 없이 save_market 으로 저장한다.", **out}


def t_save_market(conn, brief, user: str = "") -> dict:
    return market_mod.save(brief, user or None)


def t_market_close_start(conn, user: str = "") -> dict:
    out = close_mod.start_prompt(conn)
    if not out.get("ok"):
        return {"instruction": out["message"], **out}
    return {"instruction": "아래 prompt 대로 웹 검색으로 오늘 장 이유·미국 선물·오늘 밤 일정·내 종목 소식을 보고 오늘 종가 매수 판단을 쓴 뒤, "
                           "사용자 확인 없이 save_market_close 로 저장한다.", **out}


def t_save_market_close(conn, brief, user: str = "") -> dict:
    return close_mod.save(brief, user or None)


def t_class_list(conn, limit: int = 40, part: int = 0, parts: int = 1) -> dict:
    return class_mod.class_list(conn, limit, part, parts)


def t_save_class(conn, items, new_terms=None, user: str = "") -> dict:
    return class_mod.save_items(items, user or None, new_terms)


def t_class_review(conn) -> dict:
    return class_mod.review(conn)


def t_class_terms_edit(conn, actions, user: str = "") -> dict:
    return class_mod.edit_terms(actions, user or None)


_TURTLE_UNIT = ("목록 = 그 날 '터틀' 조건 안에 있는 종목(빠진 종목은 없음). 오늘 장중이면 부른 순간 키움에서 다시 받아 갱신한 목록, "
                "지난 날짜는 20:00 마감 기준(장중 = 평일 09:00~20:00). 포착시각 = 처음 잡힌 시각 KST(1분마다 기록이라 최대 1분 늦음), 포착가격 = 처음 잡힌 순간 현재가(원), "
                "상승률 = %·거래대금 = 원(당일 누적, ka10095)·프로그램순매수 = 주·금액 원(당일 누적, +순매수 -순매도, ka90008)·시가총액 = 원(ka10095) — "
                "이 값들은 '기준' 시각의 값(장중 프로그램은 최대 5분 전). null = 키움 값을 못 받음(ETF 는 프로그램 값 없음). "
                "비고 '마감 기준 보충' = 실시간 기록이 없던 날을 장 마감 뒤 목록으로 채운 것(포착시각 모름).")
TURTLE_LIVE_TTL = 20          # 초 — 이 안에 다시 부르면 키움에 또 묻지 않고 방금 갱신한 기록을 씀
_turtle_live = {"at": 0.0, "hm": ""}
_turtle_lock = None           # asyncio.Lock (이벤트 루프 안에서 처음 쓸 때 만듦)


async def _turtle_live_refresh(msg) -> None:
    """tools/call get_turtle_captures 가 오늘(장중) 목록이면, 부르기 전에 키움에서 다시 받아 기록을 갱신.

    조회는 사이트 '키움 조건식' 카드와 같은 함수(app._fetch_conditions, 같은 잠금·캐시)를 쓴다.
    실패하면 arguments 에 _live_error 를 넣어 도구 결과에 적히게 하고, 저장된 기록을 그대로 돌려준다.
    """
    global _turtle_lock
    import asyncio
    import time
    if not (isinstance(msg, dict) and msg.get("method") == "tools/call"):
        return
    p = msg.get("params") or {}
    if p.get("name") != "get_turtle_captures":
        return
    from ..collector import session as sess, turtle
    now = sess.now_kst()
    today = now.strftime("%Y%m%d")
    if not isinstance(p.get("arguments"), dict):
        p["arguments"] = {}
    args = p["arguments"]
    raw = re.sub(r"[^0-9]", "", str(args.get("date") or ""))
    if raw not in ("", today) or not turtle.is_live(now):
        return
    if _turtle_lock is None:
        _turtle_lock = asyncio.Lock()
    async with _turtle_lock:
        if time.time() - _turtle_live["at"] < TURTLE_LIVE_TTL:
            return
        try:
            from . import app as app_mod
            from ..kiwoom.client import KiwoomClient
            conn = db.connect(readonly=True)
            try:
                cid = turtle.turtle_cond_id(conn)
            finally:
                conn.close()
            if cid is None:
                raise RuntimeError(f"조건식 '{turtle.TURTLE_NAME}' 없음")
            async with app_mod._cond_lock:
                got = (await app_mod._fetch_conditions([cid])).get(cid)
                if isinstance(got, Exception) or got is None:
                    raise RuntimeError(str(got) or "조건식 응답 없음")
                app_mod._cond_cache[cid] = (time.time(), got)

            def work():
                client = KiwoomClient()
                try:
                    return turtle.apply_snapshot(client, got, today, refresh_program=True)
                finally:
                    client.close()
            r = await asyncio.to_thread(work)
            if r.get("skipped"):
                raise RuntimeError(r["skipped"])
            _turtle_live["at"] = time.time()
            _turtle_live["hm"] = sess.now_kst().strftime("%H:%M:%S")
        except Exception as e:
            logging.getLogger("trp.mcp").warning("turtle live refresh failed: %s", e)
            args["_live_error"] = f"{type(e).__name__}: {e}"


def t_get_turtle_captures(conn, date: str = "", _live_error: str = "") -> dict:
    from ..collector import session as sess
    from ..collector.turtle import FINAL_META, TURTLE_NAME, capture_dates, captures, is_live
    raw = re.sub(r"[^0-9]", "", str(date or ""))
    if raw and len(raw) != 8:
        raise ValueError("날짜는 YYYYMMDD 또는 YYYY-MM-DD")
    now = sess.now_kst()
    today = now.strftime("%Y%m%d")
    recent = capture_dates(conn, 20)
    day = raw or (today if is_live(now) else (recent[0] if recent else ""))
    rows = captures(conn, day) if day else []
    if day == today and is_live(now):
        basis = f"오늘 장중 — {_turtle_live['hm'] or '마지막 1분 기록'} 기준 (부를 때마다 갱신)"
    elif day and (day < today or db.meta_get(conn, FINAL_META) == day):
        basis = "20:00 마감 기준"
    else:
        basis = "오늘 장중 기록 (20:00 마감 확정 전)"
    out = {"condition": TURTLE_NAME, "date": _d(day), "기준": basis, "count": len(rows), "unit": _TURTLE_UNIT,
           "rows": [{"종목코드": r["code"], "종목명": r["name"], "포착시각": (r["captured_at"] or "")[11:19] or None,
                     "포착가격": r["price"], "상승률": r["change_rate"], "거래대금": r["trade_value"],
                     "프로그램순매수_주": r["program_net_qty"], "프로그램순매수_원": r["program_net_amt"],
                     "시가총액": r["market_cap"],
                     **({"비고": "마감 기준 보충"} if len(r["captured_at"] or "") <= 10 else {})} for r in rows]}
    if _live_error:
        out["warning"] = f"키움 실시간 갱신 실패 — 마지막 1분 기록을 보여 줌 ({_live_error})"
    if not rows:
        out["note"] = ("그 날 기록 없음 (휴장·기록 시작 전·포착 없음). 기록이 있는 최근 날짜: "
                       + (", ".join(_d(d) for d in recent) if recent else "아직 없음"))
    return out


def t_turtle_reason_start(conn, date: str = "") -> dict:
    from . import turtle_view
    return turtle_view.reason_start(conn, date)


def t_save_turtle_reason(conn, date, reasons, user: str = "") -> dict:
    from . import turtle_view
    return turtle_view.save_reasons(date, reasons, user or None)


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
     "description": "종목의 일별 투자자별 순매수 금액(백만원, 개인·외국인·기관 등).",
     "inputSchema": {"type": "object", "properties": {**_STOCK, "days": {
         "type": "integer", "description": "최근 며칠 (기본 20)"}}, "required": ["stock"]},
     "fn": t_get_investor_flows},
    {"name": "get_reports_disclosures", "title": "리포트·공시",
     "description": "종목의 최근 증권사 리포트(의견·목표가·요약)와 DART 공시 목록.",
     "inputSchema": {"type": "object", "properties": {**_STOCK, "days": {
         "type": "integer", "description": "최근 며칠 (기본 90)"}}, "required": ["stock"]},
     "fn": t_get_reports_disclosures},
    {"name": "get_turtle_captures", "title": "터틀 포착 종목",
     "description": "키움 조건검색식 '터틀'에 그날 포착된 종목: 종목코드·종목명·포착 시각·포착 가격·거래대금·프로그램 순매수(주)·시가총액. "
                    "사이트 종목찾기 > 키움 조건식 > 터틀 목록의 날짜별 기록(조건에서 빠진 종목은 없음). 오늘 장중이면 부를 때마다 키움에서 다시 받아 갱신, "
                    "지난 날짜는 20:00 마감 기준(장중 = 평일 09:00~20:00). 날짜를 비우면 장중엔 오늘, 아니면 기록이 있는 가장 최근 날.",
     "inputSchema": {"type": "object", "properties": {"date": {
         "type": "string", "description": "YYYYMMDD 또는 YYYY-MM-DD (비우면 가장 최근 기록일)"}}},
     "fn": t_get_turtle_captures},
    {"name": "turtle_reason_start", "title": "터틀 섹터 이유 쓰기 시작",
     "description": "터틀 분석(섹터별 종목·섹터 평균 등락·연속 상승일·기존 이유)과 쓰는 방법(instruction)을 받는다. 'TRP 터틀 이유'일 때 부른다.",
     "inputSchema": {"type": "object", "properties": {"date": {
         "type": "string", "description": "YYYY-MM-DD (비우면 장중엔 오늘, 아니면 최근 기록일)"}}},
     "fn": t_turtle_reason_start},
    {"name": "save_turtle_reason", "title": "터틀 섹터 이유 저장",
     "description": "섹터별 '그 날 왜 올랐나'를 저장한다(날짜·섹터당 한 줄, 다시 저장하면 덮어씀). 예약 작업이므로 사용자 확인 없이 부른다.",
     "inputSchema": {"type": "object", "properties": {
         "date": {"type": "string", "description": "turtle_reason_start 가 준 date (YYYY-MM-DD)"},
         "reasons": {"type": "array", "items": {"type": "object", "properties": {
             "sector": {"type": "string"}, "reason": {"type": "string", "description": "한두 문장 + (근거 매체·날짜)"}},
             "required": ["sector", "reason"]}}},
         "required": ["date", "reasons"]},
     "fn": t_save_turtle_reason, "user": True, "write": True},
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
TOOLS += [
    {"name": "study_start", "title": "스터디 시작",
     "description": "종목 스터디(장부 생성)를 시작한다. 시작 프롬프트에 그 종목의 카드·카드 이후 변동·최신 장부를 "
                    "채워 돌려준다. 'TRP 스터디 시작: 종목명(코드)'이라는 요청을 받으면 가장 먼저 부른다.",
     "inputSchema": {"type": "object", "properties": {**_STOCK}, "required": ["stock"]},
     "fn": t_study_start, "user": True},
    {"name": "study_finish", "title": "장부 마감",
     "description": "사용자가 '장부 마감'(또는 '장부마감')이라고 했을 때만 부른다. 정리 규칙·출력 형식과 "
                    "최신 장부(그사이 다른 사람이 갱신했을 수 있음)를 돌려준다.",
     "inputSchema": {"type": "object", "properties": {**_STOCK}, "required": ["stock"]},
     "fn": t_study_finish, "user": True},
    {"name": "save_ledger", "title": "장부 저장",
     "description": "장부 마감으로 다시 쓴 장부 전체(## 장부 로 시작하는 마크다운)를 TRP 에 저장한다. "
                    "사용자가 정리본을 보고 '저장'이라고 한 뒤에만 부른다. 이전 본문은 판으로 보관된다. "
                    "이슈 수가 줄면 저장하지 않고 경고를 돌려준다 — 사용자가 확인하면 force=true 로 다시 부른다.",
     "inputSchema": {"type": "object", "properties": {
         **_STOCK,
         "markdown": {"type": "string", "description": "장부 전체 (## 장부 로 시작)"},
         "force": {"type": "boolean", "description": "이슈 감소 경고를 확인하고 그래도 저장 (기본 false)"}},
         "required": ["stock", "markdown"]},
     "fn": t_save_ledger, "user": True, "write": True},
]
_SECTION = {"section": {"type": "string",
                        "description": "기업정보 섹션: " + ", ".join(t for _, t in profile.SECTIONS)}}
TOOLS += [
    {"name": "profile_start", "title": "기업정보 작성 시작",
     "description": "종목 기업정보의 한 섹션(회사 개요·경쟁 구도 등)을 쓰기 위한 프롬프트(공통 + 섹션 지시, "
                    "이전 판이 있으면 함께)를 돌려준다. 'TRP 기업정보: 섹션 — 종목명(코드)'이라는 요청을 받으면 가장 먼저 부른다.",
     "inputSchema": {"type": "object", "properties": {**_STOCK, **_SECTION}, "required": ["stock", "section"]},
     "fn": t_profile_start, "user": True},
    {"name": "save_profile", "title": "기업정보 저장",
     "description": "profile_start 프롬프트대로 쓴 섹션 본문(마크다운 전체)을 TRP 에 새 판으로 저장한다. "
                    "사용자가 내용을 보고 '저장'이라고 한 뒤에만 부른다. 인사말·질문 문장은 빼고 본문만 넣는다.",
     "inputSchema": {"type": "object", "properties": {
         **_STOCK, **_SECTION,
         "markdown": {"type": "string", "description": "섹션 본문 전체 (## 한 줄 요약 부터 ## 출처 까지)"}},
         "required": ["stock", "section", "markdown"]},
     "fn": t_save_profile, "user": True, "write": True},
    {"name": "html_start", "title": "HTML 자료 만들기 시작",
     "description": "장부를 스터디용 HTML 자료로 다시 짜기 위한 프롬프트(단계: 의도 묻기 → 목차 승인 → 작성 → 점검 → 저장)에 "
                    "그 종목 장부와 기업정보(참고용)를 채워 돌려준다. 'TRP HTML 만들기: 종목명(코드)'라는 요청을 받으면 가장 먼저 부른다.",
     "inputSchema": {"type": "object", "properties": {**_STOCK}, "required": ["stock"]},
     "fn": t_html_start, "user": True},
    {"name": "save_html", "title": "HTML 자료 저장",
     "description": "html_start 프롬프트대로 만든 HTML 전체(<!doctype html> … </html>)를 그 종목 장부의 HTML 자료로 저장한다(새 판). "
                    "사용자가 결과를 보고 '저장'이라고 한 뒤에만 부른다.",
     "inputSchema": {"type": "object", "properties": {
         **_STOCK, "html": {"type": "string", "description": "HTML 문서 전체"}},
         "required": ["stock", "html"]},
     "fn": t_save_html, "user": True, "write": True},
    {"name": "card_start", "title": "카드 만들기 시작",
     "description": "종목 카드(이 종목에 대한 결론: 한 줄·투자포인트·리스크·섹터(업황·호재·악재)·일정·장부 밖 점검)를 만들기 위한 "
                    "프롬프트에 장부·기업정보·최근 리포트공시·가격 위치·이전 카드를 채워 돌려준다. "
                    "'TRP 카드 만들기: 종목명(코드)'라는 요청을 받으면 가장 먼저 부른다.",
     "inputSchema": {"type": "object", "properties": {**_STOCK}, "required": ["stock"]},
     "fn": t_card_start, "user": True},
    {"name": "save_card", "title": "카드 저장",
     "description": "card_start 프롬프트대로 만든 카드를 칸별로 나눠 TRP 에 새 판으로 저장한다. "
                    "사용자가 카드를 보고 '저장'이라고 한 뒤에만 부른다. 섹터 항목이 장부에 없는 내용이면 source 에 '장부에 없음 · 출처, 날짜'. "
                    "섹터는 종목이 아닌 섹터 전체 이야기, 항목마다 detail 2~3문장. 투자포인트·리스크 최대 3개, 섹터 호재·악재 각 최대 4개.",
     "inputSchema": {"type": "object", "properties": {**_STOCK, "card": card_mod.CARD_SCHEMA},
                     "required": ["stock", "card"]},
     "fn": t_save_card, "user": True, "write": True},
    {"name": "get_levels", "title": "가격대 후보",
     "description": "종목의 가격대 후보(TRP 서버 계산: 구간 · 겹친 근거 · 과거 20일 지킴 %) + 밸류 재료(해마다 EPS·BPS·연말 PER·PBR)를 돌려준다. "
                    "지지·저항·가격대·밸류를 말할 때 근거로 쓴다(all=true 면 먼저 볼 구간 말고 전부).",
     "inputSchema": {"type": "object", "properties": {**_STOCK, "all": {"type": "boolean", "description": "구간 전부 (기본 먼저 볼 구간만)"}},
                     "required": ["stock"]},
     "fn": t_get_levels},
    {"name": "daily_list", "title": "매일 점검 대상",
     "description": "매일 점검의 기준일(마지막 확정 거래일)·저녁 배치 상태·오늘 점검할 종목(초관심 종목 + 신호가 난 관심 종목 + 카드 알림 선에 닿은 종목, 이미 점검했으면 checked)을 "
                    "돌려준다. 'TRP 매일 점검'이면 가장 먼저 부른다.",
     "inputSchema": {"type": "object", "properties": {}},
     "fn": t_daily_list, "write": True},
    {"name": "daily_start", "title": "매일 점검 시작",
     "description": "종목 하나의 매일 점검 프롬프트(카드·오늘 데이터·가격 위치·최근 점검 기록·장부를 채움)를 돌려준다. "
                    "프롬프트대로 웹 검색으로 뉴스를 찾아 점검한 뒤 save_daily 로 저장한다.",
     "inputSchema": {"type": "object", "properties": {**_STOCK}, "required": ["stock"]},
     "fn": t_daily_start, "user": True},
    {"name": "save_daily", "title": "매일 점검 저장",
     "description": "매일 점검 결과를 칸별로 저장한다(종목·기준일당 하나, 다시 저장하면 덮어씀). 예약 작업이므로 사용자 확인 없이 "
                    "점검이 끝나면 바로 부른다. 판정(verdict)은 review(재점검)·normal 둘 중 하나.",
     "inputSchema": {"type": "object", "properties": {
         **_STOCK, "base_date": {"type": "string", "description": "daily_start 가 준 기준일 YYYY-MM-DD"},
         "check": daily_mod.CHECK_SCHEMA}, "required": ["stock", "base_date", "check"]},
     "fn": t_save_daily, "user": True, "write": True},
    {"name": "refresh_list", "title": "카드 주간 갱신 대상",
     "description": "카드 주간 갱신 대상(초관심 종목 중 이번 주 아직 갱신하지 않은 카드)을 한 번에 최대 10개 + 남은 수(remaining)로 돌려준다. "
                    "'TRP 카드 주간 갱신'이면 가장 먼저 부른다. 많으면 parts(작업자 수)·part(내 번호 0부터)로 나눠 돌릴 수 있다.",
     "inputSchema": {"type": "object", "properties": {
         "part": {"type": "integer", "description": "나눠 돌릴 때 내 번호 (0부터, 기본 0)"},
         "parts": {"type": "integer", "description": "나눠 돌리는 작업자 수 (기본 1)"},
         "lines": {"type": "boolean", "description": "'TRP 카드 선 고르기'면 true — 등급 셋 카드 중 아직 AI 선이 없는 것 (선만 고름)"}}},
     "fn": t_refresh_list},
    {"name": "refresh_start", "title": "카드 주간 갱신 시작",
     "description": "종목 하나의 주간 갱신 프롬프트(지금 카드·카드 이후 변동·최근 리포트공시 + 계획 칸 고정 지시·오늘 가격대 후보)를 돌려준다.",
     "inputSchema": {"type": "object", "properties": {**_STOCK, "lines": {"type": "boolean", "description": "'TRP 카드 선 고르기'면 true (선만)"}},
                     "required": ["stock"]},
     "fn": t_refresh_start, "user": True},
    {"name": "save_refresh", "title": "카드 주간 갱신 저장",
     "description": "카드의 일정·계획 칸만 바꾼 새 판으로 저장한다(다른 칸·기준일은 그대로). 바꾸지 않은 칸은 보내지 않는다. "
                    "plan.levels 는 선을 다시 고를 때만(넷, 후보 구간에서). "
                    "둘 다 그대로면 unchanged=true 와 note 만. 예약 작업이므로 사용자 확인 없이 부른다.",
     "inputSchema": {"type": "object", "properties": {
         **_STOCK,
         "events": {"type": "array", "description": "새 일정 전체 목록 (바꿨을 때만) — 판단을 바꿀 일만 최대 6개, 가까운 순",
                    "items": card_mod.CARD_SCHEMA["properties"]["events"]["items"]},
         "plan": PLAN_SCHEMA,
         "note": {"type": "string", "description": "무엇을 왜 바꿨나 한두 줄 (판단을 흔들 일을 찾았으면 그것도)"},
         "unchanged": {"type": "boolean", "description": "일정·계획 모두 그대로면 true"},
         "alert": {"type": "boolean", "description": "판단(투자포인트·리스크)을 흔들 일을 찾았으면 true — judge 를 보내면 저절로 true"},
         "judge": {"type": "array", "maxItems": refresh_mod.JUDGE_MAX,
                   "description": "판단 칸 대조 — 지난 카드 뒤 바뀐 것만 (없으면 보내지 않음). 관심종목 '카드 다시 볼 종목'에 뜬다",
                   "items": {"type": "object", "properties": {
                       "part": {"type": "string", "enum": list(refresh_mod.JUDGE_PARTS)},
                       "name": {"type": "string", "description": "카드의 이름표(what) 그대로 — 카드에 없던 것이면 새 이름표 8~20자 + change '새로'"},
                       "change": {"type": "string", "enum": sorted({c for v in refresh_mod.JUDGE_CHANGES.values() for c in v}),
                                  "description": "투자포인트: 흔들림·현실화·새로 / 리스크: 커짐·줄어듦·새로 / 섹터: 나빠짐·좋아짐 / 한 줄: 낡음"},
                       "why": {"type": "string", "description": "무슨 일이 있었나 한 문장 (최대 160자, 숫자 하나·날짜)"},
                       "date": {"type": "string", "description": "그 일이 난 날 YYYY-MM-DD"},
                       "source": {"type": "string", "description": "출처 (공시·리포트·기사 이름)"}},
                       "required": ["part", "name", "change", "why"]}}},
         "required": ["stock"]},
     "fn": t_save_refresh, "user": True, "write": True},
]
TOOLS += [
    {"name": "class_list", "title": "종목 분류 대상",
     "description": "섹터·세부 업종·테마로 분류할 종목(분류 없음·기업개요 바뀜·오래됨)을 재료(네이버 기업개요·키움 업종·키움 테마·지난 분류)와 "
                    "이름 사전(terms)을 붙여 최대 50개씩 돌려준다. 'TRP 종목 분류'이면 가장 먼저 부른다. "
                    "여러 작업자가 나눠 돌릴 때는 parts(작업자 수)·part(내 번호 0부터)를 준다.",
     "inputSchema": {"type": "object", "properties": {
         "limit": {"type": "integer", "description": "한 번에 몇 종목 (기본 40, 최대 50)"},
         "part": {"type": "integer", "description": "나눠 돌릴 때 내 번호 (0부터, 기본 0)"},
         "parts": {"type": "integer", "description": "나눠 돌리는 작업자 수 (기본 1)"}}},
     "fn": t_class_list},
    {"name": "save_class", "title": "종목 분류 저장",
     "description": "class_list 로 받은 종목들의 분류를 한 번에 저장한다(최대 50종목, 사용자 확인 없이). 이름은 terms 안에서만 — "
                    "맞는 세부 업종·테마가 없으면 같은 호출의 new_terms 로 먼저 추가하고 바로 쓴다(비슷한 이름이 있으면 서버가 거부). "
                    "틀린 종목은 저장하지 않고 errors 로 돌려주니 그 종목만 고쳐 다시 보낸다.",
     "inputSchema": {"type": "object", "properties": {
         "items": {"type": "array", "description": "종목별 분류", "items": {"type": "object", "properties": {
             "code": {"type": "string", "description": "6자리 종목코드"},
             "sector": {"type": "string"}, "industry": {"type": "string"},
             "themes": {"type": "array", "description": f"최대 {class_mod.MAX_THEMES}개", "items": {
                 "type": "object", "properties": {
                     "name": {"type": "string"}, "level": {"type": "string", "enum": ["core", "related"]},
                     "pct": {"type": "integer", "description": "관련 매출 비중 대략(%) — 근거 있을 때만"}},
                 "required": ["name", "level"]}},
             "reason": {"type": "string", "description": "한 줄 근거 (최대 80자 권장)"}},
             "required": ["code", "sector", "industry", "themes", "reason"]}},
         "new_terms": {"type": "array", "description": "사전에 새로 넣을 세부 업종·테마 (선택, 섹터는 불가)", "items": {
             "type": "object", "properties": {
                 "kind": {"type": "string", "enum": ["theme", "industry"]},
                 "name": {"type": "string", "description": "짧게 (최대 15자 권장)"},
                 "parent": {"type": "string", "description": "industry 면 그 섹터 이름"},
                 "why": {"type": "string", "description": "왜 필요한지 + 해당될 종목 예"},
                 "force": {"type": "boolean", "description": "비슷한 이름이 있다고 거부됐지만 정말 다른 뜻일 때만"}},
             "required": ["kind", "name", "why"]}}},
         "required": ["items"]},
     "fn": t_save_class, "user": True, "write": True},
    {"name": "class_review", "title": "분류 사전 점검",
     "description": "분류가 다 끝난 뒤 부른다. 테마·세부 업종별 붙은 종목 수, 너무 작은·큰 테마, 비슷한 이름 쌍, 최근 사전 변경을 돌려준다. "
                    "instruction 대로 class_terms_edit 로 정리한다.",
     "inputSchema": {"type": "object", "properties": {}},
     "fn": t_class_review},
    {"name": "class_terms_edit", "title": "분류 사전 고치기",
     "description": "이름 사전의 세부 업종·테마를 고친다(사용자 확인 없이): rename(이름 바꿈) · merge(합침, 붙은 종목도 옮김) · "
                    "remove(테마 빼기 — 붙은 종목에서도 빠짐, 세부 업종은 붙은 종목이 없을 때만). 섹터는 못 고친다.",
     "inputSchema": {"type": "object", "properties": {
         "actions": {"type": "array", "items": {"type": "object", "properties": {
             "action": {"type": "string", "enum": ["rename", "merge", "remove"]},
             "kind": {"type": "string", "enum": ["theme", "industry"]},
             "name": {"type": "string", "description": "지금 이름"},
             "to": {"type": "string", "description": "rename·merge 의 새 이름(merge 면 기존 이름)"},
             "why": {"type": "string"}},
             "required": ["action", "kind", "name", "why"]}}},
         "required": ["actions"]},
     "fn": t_class_terms_edit, "user": True, "write": True},
]
TOOLS += [
    {"name": "market_start", "title": "아침 시황 시작",
     "description": "아침 시황 프롬프트(서버가 계산한 국장 재료·지난 시황과 채점·내 초관심·관심 종목 + 저장 형식 고정 지시)를 돌려준다. "
                    "'TRP 아침 시황'이면 가장 먼저 부른다.",
     "inputSchema": {"type": "object", "properties": {}},
     "fn": t_market_start, "user": True},
    {"name": "save_market", "title": "아침 시황 저장",
     "description": "아침 시황을 저장한다(국장 기준일당 한 줄, 다시 저장하면 덮어씀). 예약 작업이므로 사용자 확인 없이 부른다.",
     "inputSchema": {"type": "object", "properties": {"brief": market_mod.BRIEF_SCHEMA}, "required": ["brief"]},
     "fn": t_save_market, "user": True, "write": True},
    {"name": "market_close_start", "title": "마감 점검 시작",
     "description": "마감 점검 프롬프트(서버가 15:50 에 저장한 오늘 장 재료·오늘 아침 시황·내 초관심·관심 종목 오늘 자리와 '종가 매수 → 다음 날 시가' 기록 "
                    "+ 저장 형식 고정 지시)를 돌려준다. 'TRP 마감 점검'이면 가장 먼저 부른다. ok=false 면 저장하지 말고 끝낸다.",
     "inputSchema": {"type": "object", "properties": {}},
     "fn": t_market_close_start, "user": True},
    {"name": "save_market_close", "title": "마감 점검 저장",
     "description": "마감 점검을 저장한다(오늘 장 날짜당 한 줄, 다시 저장하면 덮어씀). 예약 작업이므로 사용자 확인 없이 부른다.",
     "inputSchema": {"type": "object", "properties": {"brief": close_mod.BRIEF_SCHEMA}, "required": ["brief"]},
     "fn": t_save_market_close, "user": True, "write": True},
]
for _t in TOOLS:
    _t["annotations"] = {"readOnlyHint": not _t.get("write"), "destructiveHint": False,
                         "openWorldHint": False}
_BY_NAME = {t["name"]: t for t in TOOLS}


# ==================== JSON-RPC ====================

def _result(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _call_tool(name: str, args: dict, user: str) -> dict:
    tool = _BY_NAME.get(name)
    if not tool:
        raise KeyError(name)
    args = {k: v for k, v in (args or {}).items() if k != "user"}
    if tool.get("user"):
        args["user"] = user
    conn = db.connect(readonly=True)   # 저장(save_ledger·save_profile·save_html·save_card·save_daily·save_class)은 각 save 함수가 따로 쓰기 연결을 연다
    try:
        out = tool["fn"](conn, **args)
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
        return _result(mid, {"tools": [{k: v for k, v in t.items() if k not in ("fn", "user", "write")}
                                        for t in TOOLS]})
    if method == "tools/call":
        try:
            return _result(mid, _call_tool(params.get("name"), params.get("arguments") or {}, user))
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
    for m in (body if isinstance(body, list) else [body]):
        await _turtle_live_refresh(m)   # 터틀 오늘 목록이면 부르기 전에 키움에서 갱신 (그 외엔 아무것도 안 함)
    if isinstance(body, list):
        out = [r for r in (_handle(m, user) for m in body) if r is not None]
        return JSONResponse(out) if out else Response(status_code=202)
    res = _handle(body, user)
    return JSONResponse(res) if res is not None else Response(status_code=202)


@router.api_route("/mcp/{token}", methods=["GET", "DELETE"])
async def mcp_other(token: str):
    return Response(status_code=405, headers={"Allow": "POST"})
