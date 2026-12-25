"""텔레그램 알림 (2026-12-18).

.env 에 사람이 직접 넣는다 (코드·채팅에 값을 쓰지 않음):
  TRP_TELEGRAM_TOKEN (또는 TRP_TELE_TOKEN)     = @BotFather 가 준 봇 토큰
  TRP_TELEGRAM_CHAT_ID (또는 TRP_TELE_CHAT_ID) = 받을 채팅 ID (1:1 = @userinfobot 이 알려 주는 내 Id, 단체방 = -100…)
보내기만 한다 (봇이 받는 메시지는 읽지 않음 → 같은 봇을 다른 곳에서 써도 서로 방해 없음).
명령: cli telegram-test (시험 한 줄) · cli telegram-morning [--dry] (매일 점검 아침 요약)
"""
import os
from datetime import datetime, timedelta, timezone

import httpx

from . import settings  # noqa: F401  (.env 읽기)

API = "https://api.telegram.org/bot{token}/sendMessage"
MAX_LEN = 4000                       # 텔레그램 한 메시지 4096자 제한
KST = timezone(timedelta(hours=9))
SITE = "https://cantoluna3.cafe24.com"
ICON = {"review": "🟣", "care": "🔵", "brk": "🔴", "near": "🟠", "wait": "⚪"}


def _env(*names: str) -> str:
    for n in names:
        v = os.getenv(n, "").strip()
        if v:
            return v
    return ""


def _token() -> str:
    return _env("TRP_TELEGRAM_TOKEN", "TRP_TELE_TOKEN")      # 짧은 이름(TRP_TELE_*)도 받음


def _chat() -> str:
    return _env("TRP_TELEGRAM_CHAT_ID", "TRP_TELE_CHAT_ID", "TRP_TELE_CHATID", "TRP_TELE_ID")


def configured() -> bool:
    return bool(_token() and _chat())


def send(text: str) -> dict:
    """메시지 보내기. 실패하면 RuntimeError (토큰은 오류 문구에 넣지 않음)."""
    token, chat = _token(), _chat()
    if not token or not chat:
        raise RuntimeError(".env 에 토큰(TRP_TELE_TOKEN 또는 TRP_TELEGRAM_TOKEN)·채팅 ID(TRP_TELE_CHAT_ID 또는 "
                           "TRP_TELEGRAM_CHAT_ID) 가 없습니다" + ("" if token else " — 토큰 없음") + ("" if chat else " — 채팅 ID 없음"))
    parts, cur = [], ""
    for line in text.splitlines():               # 길면 줄 단위로 나눠 여러 번
        if len(cur) + len(line) + 1 > MAX_LEN:
            parts.append(cur)
            cur = ""
        cur += line + "\n"
    parts.append(cur)
    out = None
    for p in parts:
        try:
            r = httpx.post(API.format(token=token), timeout=20,
                           json={"chat_id": chat, "text": p.strip(), "disable_web_page_preview": True})
        except httpx.HTTPError as e:
            raise RuntimeError(f"텔레그램 연결 실패: {type(e).__name__}") from None
        j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if not j.get("ok"):
            desc = j.get("description") or f"HTTP {r.status_code}"
            hint = ""
            if "chat not found" in desc:
                hint = " — 채팅 ID 가 틀렸거나, 봇과의 채팅에서 [시작]을 아직 안 눌렀습니다"
            elif "bot can't" in desc or "bots can't" in desc:
                hint = " — 채팅 ID 에 봇 자신의 ID(토큰 앞 숫자)를 넣었습니다. @userinfobot 이 알려 주는 내 Id 를 넣으세요"
            elif r.status_code == 401:
                hint = " — 토큰이 틀렸습니다 (BotFather 의 API Token 전체, 숫자:영문)"
            elif "blocked" in desc:
                hint = " — 봇을 차단했습니다. 봇 채팅에서 차단 해제 후 [시작]"
            raise RuntimeError(f"텔레그램 거부: {desc}{hint}")
        out = j
    return out


def morning_text(conn) -> str:
    """관심·대기 종목의 최신 매일 점검을 판정 무거운 순으로 한 메시지에."""
    from .web.daily import VERDICTS, _RANK, _d, vcode
    r = conn.execute("SELECT MAX(base_date) b FROM daily_checks").fetchone()
    base = r["b"] if r else None
    now = datetime.now(KST)
    if not base:
        return f"TRP 아침 점검 · {now:%m.%d}\n점검 기록이 아직 없습니다."
    rows = conn.execute(
        "SELECT c.code, s.name, c.verdict, c.summary, c.data, t.tier FROM daily_checks c "
        "JOIN stocks s ON s.code=c.code LEFT JOIN stock_tier t ON t.code=c.code WHERE c.base_date=?",
        (base,)).fetchall()
    import json
    items = []
    for x in rows:
        try:
            d = json.loads(x["data"] or "{}")
        except ValueError:
            d = {}
        items.append({"name": x["name"], "v": vcode(x["verdict"]), "sum": x["summary"] or "",
                      "pp": d.get("plan_pos") or {}, "alerts": d.get("alerts") or [],
                      "no_ledger": d.get("no_ledger"), "tier": x["tier"],
                      "ef": d.get("review_effect") if vcode(x["verdict"]) == "review" else None,
                      "acts": d.get("actions") or []})
    items.sort(key=lambda i: (_RANK.get(i["v"], 9), i.get("ef") != "악재", i["tier"] != "focus", i["name"]))
    L = [f"TRP 아침 점검 · {_d(base)[5:].replace('-', '.')} 마감 기준"]
    # 오늘 이전 마지막 거래일보다 점검 기준일이 늦으면 = 어젯밤 배치나 새벽 점검이 안 돈 것
    last_trading = conn.execute("SELECT MAX(date) d FROM trading_days WHERE date<?",
                                (now.strftime("%Y%m%d"),)).fetchone()["d"]
    if last_trading and base < last_trading:
        L.append(f"⚠ 최근 거래일({_d(last_trading)}) 점검이 없습니다 — 저녁 배치·새벽 점검 확인")
    quiet = []
    for i in items:
        if i["v"] == "wait" and not i["alerts"] and not i["acts"]:
            quiet.append(i["name"])
            continue
        star = "★" if i["tier"] == "focus" else "☆"
        pos = " · ".join(x for x in (i["pp"].get("line"), i["pp"].get("next")) if x)
        chips = "".join(f" [{c['label']}]" for c in i["pp"].get("chips") or [])
        L.append("")
        lab = i["pp"].get("label") if i["pp"].get("label") and i["pp"].get("verdict") == i["v"] else VERDICTS.get(i["v"], i["v"])
        if i.get("ef"):
            lab += f" [{i['ef']}]"
        L.append(f"{ICON.get(i['v'], '')} {lab}  {star}{i['name']}"
                 + (" (장부 없음)" if i["no_ledger"] else "") + chips)
        if pos:
            L.append(f"   {pos}")
        for a_ in i["acts"]:
            L.append(f"   ⚑ {a_['name']}" + (f" — 가지고 있다면: {a_['hold']}" if a_["hold"] else "")
                     + (f" / 없다면: {a_['nohold']}" if a_["nohold"] else ""))
        for a in i["alerts"]:
            L.append(f"   {'▲' if a.get('effect') == '호재' else '▼'} {a.get('text', '')}")
        if i["sum"]:
            L.append(f"   {i['sum']}")
    if quiet:
        L += ["", f"⚪ 관망 {len(quiet)}종목: {', '.join(quiet)}"]
    # 아침 판(4단계)과 같은 함수: 전 거래일 대비 판정 바뀜 · 14일 안 카드 일정
    from .web.daily import morning
    mb = morning(conn, now.date())
    if mb["changes"]:
        L += ["", "판정 바뀜"] + [f"{'▲' if x['up'] else '▼'} {'★' if x['tier'] == 'focus' else '☆'}{x['name']} "
                                 f"{x['from_label']} → {x['to_label']}" for x in mb["changes"]]
    if mb["events"]:
        L += ["", "다가오는 일정"] + [f"{x['when']} {'★' if x['tier'] == 'focus' else '☆'}{x['name']} {x['event']}"
                                    for x in mb["events"]]
    if mb.get("card_todo"):
        L += ["", "카드 손볼 관심 종목: " + ", ".join(f"{x['name']}({x['label']})" for x in mb["card_todo"])]
    L += ["", SITE]
    return "\n".join(L)
