"""텔레그램 알림 (2026-12-18).

.env 에 사람이 직접 넣는다 (코드·채팅에 값을 쓰지 않음):
  TRP_TELEGRAM_TOKEN (또는 TRP_TELE_TOKEN)     = @BotFather 가 준 봇 토큰
  TRP_TELEGRAM_CHAT_ID (또는 TRP_TELE_CHAT_ID) = 받을 채팅 ID (1:1 = @userinfobot 이 알려 주는 내 Id, 단체방 = -100…)
보내기만 한다 (봇이 받는 메시지는 읽지 않음 → 같은 봇을 다른 곳에서 써도 서로 방해 없음).
명령: cli telegram-test (시험 한 줄) · cli telegram-morning|telegram-close|telegram-weekly [--dry]
  (아침 = 시황 + 매일 점검 · 마감 = 마감 점검 · 주간 = 카드 다시 볼 종목 + 한 주, 2026-12-26)
"""
import json
import os
from datetime import datetime, timedelta, timezone

import httpx

from . import settings  # noqa: F401  (.env 읽기)

API = "https://api.telegram.org/bot{token}/sendMessage"
MAX_LEN = 4000                       # 텔레그램 한 메시지 4096자 제한
KST = timezone(timedelta(hours=9))
SITE = "https://cantoluna3.cafe24.com"
ICON = {"review": "🟣", "care": "🔵", "brk": "⬆️", "near": "🟠", "wait": "⚪"}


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


DOW = "월화수목금토일"


def _md(ymd: str | None) -> str:
    """YYYYMMDD 또는 YYYY-MM-DD → 12.26"""
    if not ymd:
        return ""
    t = ymd.replace("-", "")
    return f"{t[4:6]}.{t[6:8]}"


def _day(now: datetime) -> str:
    return f"{now:%m.%d}({DOW[now.weekday()]})"


def _star(tier: str | None) -> str:
    return "★" if tier == "focus" else "○" if tier == "check" else "☆"


def _trend(x: dict) -> str:
    t = next((c for c in x.get("sig") or [] if c.get("trend")), None)
    return f" ({t['label'].replace(' → ', '→')})" if t else ""


def _brief_today(conn, kind: str, now: datetime):
    """오늘(KST) 저장된 시황 (kind morning = 아침 시황, close = 마감 점검). 없으면 None."""
    r = conn.execute("SELECT base_date, pred, conf, summary, data, saved_at FROM market_briefs WHERE kind=? "
                     "ORDER BY base_date DESC LIMIT 1", (kind,)).fetchone()
    if not r:
        return None
    try:
        at = datetime.fromisoformat(r["saved_at"]).astimezone(KST).date()
    except ValueError:
        at = None
    if at != now.date():
        return None
    return {**dict(r), "d": json.loads(r["data"] or "{}")}


def _review_lines(conn, full: bool) -> list[str]:
    """⚠ 카드 다시 볼 종목 (refresh.review_list). full = 칸마다 한 줄(주간), 아니면 이름 + 개수 한 줄(아침)."""
    from .web.refresh import review_list
    items = review_list(conn)
    if not items:
        return ["", "⚠ 카드 다시 볼 종목 없음"] if full else []
    if not full:
        return ["", f"⚠ 카드 다시 볼 종목 {len(items)}: " + " · ".join(f"{_star(x['tier'])}{x['name']} {x['count']}" for x in items)]
    L = ["", f"⚠ 카드 다시 볼 종목 {len(items)} — 판단이 바뀌었으면 스터디 → 카드 만들기"]
    for x in items:
        L.append(f"{_star(x['tier'])}{x['name']} (카드 {_md(x['card_as_of'])})")
        for j in x["judge"]:
            nm = "" if j["part"] in ("섹터", "한 줄") else f" '{j['name']}'"
            L.append(f"   {j['part']}{nm} [{j['change']}] {j['why']}")
        for n in x["notes"]:
            L.append(f"   판단 확인: {n['text']}")
        for r in x["reviews"]:
            L.append(f"   주중 재점검{' [' + r['effect'] + ']' if r['effect'] else ''} {r['text']} ({_md(r['date'])})")
    return L


DAILY_ICON = {"brk": "⬆️", "care": "🔵", "review": "🟠", "near": "👀"}
DAILY_HEAVY = ("brk", "care", "review")   # 볼 종목 — 이 순서로 묶음, 묶음 안은 관심종목 목록 순서
DAILY_MAX = 6                              # 볼 종목 이 수까지만 자세히, 나머지는 '외 n종목'


def morning_text(conn, info: dict | None = None) -> str:
    """매일 점검 아침 한 통 (2026-12-26 다시 짬, 월~금 08:00 — 새벽 01시 점검 = 전날 마감분). 웹 아침 판과 같은 모양에서 신호 줄만 뺌:
    볼 종목(돌파·이탈·재점검, 최대 DAILY_MAX) = 알림·어제 대비·이름(추세) / 한 줄 요약 / 호재·악재(있을 때, 각 2) · 근접 = 이름만 · 관망 = 수 ·
    ⚑ 행동 규칙 · 카드 다시 볼 종목·D-3 일정 한 줄. info 에 base(마감 기준일)·stale(최근 거래일 점검 없음)을 채움 — cli 가 기준일마다 한 번만 보냄."""
    from .web.daily import morning
    now = datetime.now(KST)
    mb = morning(conn, now.date())
    base = mb.get("base_date")
    if info is not None:
        info.update(base=base, stale=bool(mb.get("warn")))
    L = [f"📋 TRP 매일 점검 · {_day(now)}" + (f" — {_md(base)} 마감 기준" if base else "")]
    bw = batch_warn(conn)                  # 어제 저녁 배치가 안 돌았거나 안 끝났으면 맨 위
    if bw:
        L.append(bw)
    if mb.get("warn"):
        L.append(f"⚠️ {mb['warn']}")
    if not base:
        return "\n".join(L + ["", "매일 점검 기록이 아직 없습니다.", SITE])
    pos = {r["code"]: (r["pos"] if r["pos"] is not None else 1e9) for r in conn.execute("SELECT code, pos FROM stock_tier")}
    order = lambda x: pos.get(x["code"], 1e9)       # noqa: E731 — 관심종목 목록 순서([순서 바꾸기] 저장값)
    watch = mb["watch"]
    touched = sorted((x for x in watch if x.get("touch")), key=order)      # ◆ 알림 선 도달 — 맨 위 (2026-12-31)
    rest = [x for x in watch if not x.get("touch")]
    heavy = [x for v in DAILY_HEAVY for x in sorted((x for x in rest if x["verdict"] == v), key=order)]
    near = sorted((x for x in rest if x["verdict"] == "near"), key=order)
    n_wait = len(mb["waits"]) + sum(1 for x in rest if x["verdict"] not in DAILY_HEAVY + ("near",))
    head = ([f"◆ 선 도달 {len(touched)}"] if touched else []) + [f"볼 종목 {len(heavy)}" if heavy else "볼 종목 없음"] \
        + ([f"근접 {len(near)}"] if near else []) + [f"관망 {n_wait}"]
    L.append(" · ".join(head))
    for x in touched:
        L += [""]
        for t in x["touch"]:
            L.append(f"◆ {t['label']}  {_star(x['tier'])}{x['name']}{_trend(x)}"
                     + (f" — {DAILY_ICON[x['verdict']]} {x['verdict_label']}" if x["verdict"] != "wait" else ""))
            if t.get("watch"):
                L.append(f"   볼 것: {t['watch']}")
        if x.get("summary"):
            L.append(f"   {x['summary']}")
    for x in heavy[:DAILY_MAX]:
        ef = f"·{x['verdict_effect']}" if x.get("verdict_effect") else ""
        pv = x.get("prev")
        tr = f" {'▲' if pv['up'] else '▼'}어제 {pv['label']}" if pv else (f" {x['streak']}일째" if (x.get("streak") or 0) >= 2 else "")
        L += ["", f"{DAILY_ICON[x['verdict']]} {x['verdict_label']}{ef}{tr}  {_star(x['tier'])}{x['name']}{_trend(x)}"
              + (" (장부 없음)" if x.get("no_ledger") else "")]
        if x.get("summary"):
            L.append(f"   {x['summary']}")
        if x.get("goods"):
            L.append("   호재: " + " · ".join(x["goods"][:2]))
        if x.get("bads"):
            L.append("   악재: " + " · ".join(x["bads"][:2]))
    if len(heavy) > DAILY_MAX:
        L += ["", f"   외 {len(heavy) - DAILY_MAX}종목 — 사이트에서"]
    if near:
        L += ["", f"{DAILY_ICON['near']} 근접  " + " · ".join(f"{_star(x['tier'])}{x['name']}" for x in near)]
    acts = [(x, a) for x in sorted(watch, key=order) for a in x.get("actions") or []]
    if acts:
        L.append("")
        for x, a in acts:
            L.append(f"⚑ {a['name']}  {_star(x['tier'])}{x['name']}" + (f" — 가지고 있다면: {a['hold']}" if a.get("hold") else ""))
    tail = []
    from .web.refresh import review_list
    rv = review_list(conn)
    if rv:
        tail.append(f"카드 다시 볼 종목 {len(rv)}")
    soon = [e for e in mb.get("events") or [] if e.get("days") is not None and e["days"] <= 3]
    if soon:
        tail.append("일정 " + " · ".join(f"{e['when']} {e['name']} {e['event']}" for e in soon))
    if mb.get("card_todo"):
        tail.append("카드 손볼 종목: " + ", ".join(f"{x['name']}({x['label']})" for x in mb["card_todo"]))
    if tail:
        L += [""] + tail
    L += ["", SITE]
    return "\n".join(L)


def close_text(conn, brief_id: int | None = None) -> str | None:
    """시장분석 '마감 점검' 한 통 (2026-12-26, 하나씩 — 2번째): 내일 시가 예상·확신·종가 매수 태도·한 줄 · 어제 예상 채점 ·
    오늘 시장(화면 숫자 줄) · 오늘 장(지역·분야별 한 줄 + 아침 판단 확인) · 오늘 밤(숫자 칩·위험·일정) · 내 종목(가격·등락·알림 + 한 줄) · 다음에 볼 것.
    brief_id 없으면 가장 최근 마감 점검. 없으면 None."""
    from .web.market_brief import CONF, PRED
    from .web.market_close import STANCE, history, words_fix
    q = "SELECT id, base_date, pred, conf, summary, data, saved_at FROM market_briefs WHERE kind='close' "
    r = conn.execute(q + ("AND id=?" if brief_id else "ORDER BY base_date DESC LIMIT 1"), ((brief_id,) if brief_id else ())).fetchone()
    if not r:
        return None
    d = json.loads(r["data"] or "{}")
    b = r["base_date"]
    day = datetime.strptime(b, "%Y%m%d")
    n = d.get("night") or {}
    L = [f"🔔 TRP 마감 점검 · {_day(day)}", "",
         f"내일 시가 {PRED.get(r['pred'], '')} 예상 · 확신 {CONF.get(r['conf'], '')} · 종가 매수: {STANCE.get(d.get('stance'), '')}",
         r["summary"]]
    prev = next((h for h in history(conn, 5) if h["base_date"] < b), None)        # 어제 예상 채점 (오늘 시가로)
    if prev and prev.get("hit") is not None:
        L.append(f"(어제 예상 {PRED.get(prev['pred'], '')} → 오늘 시가 {prev['result']:+.2f}% {'⭕ 맞음' if prev['hit'] else '❌ 틀림'})")
    fv = words_fix(d.get("facts2"))
    if fv:
        L += ["", "[오늘 시장]"]
        for x in fv:
            if not x.get("v"):
                continue
            if x["k"] in ("코스피", "코스닥"):
                L.append(f"{x['k']} {x['v']}" + (f" ({x['n'].split(' (+')[0]})" if x.get("n") else ""))
            elif x["k"] == "종가→시가 기록":
                L.append(x["v"])
            elif x["k"] == "상승·하락 종목":
                L.append(x["v"] + (" · " + x["n"].split(" — ")[0].replace("오늘 ", "") if x.get("n") else ""))
            else:
                L.append(f"{x['k']}: {x['v']}")
    pts = (d.get("today") or {}).get("points") or []
    if pts or d.get("review"):
        L += ["", "[오늘 장]"] + [f"· {p['area']}: {p['text']}" if p.get("area") else f"· {p['text']}" for p in pts]
        if d.get("review"):
            L.append(f"아침 판단 확인: {d['review']}")
    chips = n.get("chips") or []
    if chips or n.get("risk") or n.get("schedule"):
        L += ["", "[오늘 밤]"]
        if chips:
            L.append(" · ".join(f"{c['name']} {c.get('chg') or c.get('value') or ''}".strip() for c in chips[:8]))
        if n.get("risk"):
            L.append(f"위험: {n['risk']}")
        if n.get("schedule"):
            L.append("일정: " + " · ".join(n["schedule"]))
    mine = d.get("mine") or []
    if mine:
        L += ["", "[내 종목]"]
        for m in mine[:8]:
            mark = {"good": "▲ ", "bad": "▼ "}.get(m.get("effect"), "· ")
            px = f" {m['price']:,.0f}" if isinstance(m.get("price"), (int, float)) else ""
            chg = f" {m['chg']:+.1f}%" if isinstance(m.get("chg"), (int, float)) else ""
            vl = f" · {m['verdict_label']}" if m.get("verdict_label") and m.get("verdict") != "wait" else ""
            L.append(f"{mark}{m['name']}{px}{chg}{vl}")
            for a in m.get("alert") or []:
                L.append(f"   {a.split(' — 볼 것')[0]}")
            if m.get("text"):
                L.append(f"   {m['text']}")
    if d.get("watch"):
        L += ["", f"다음에 볼 것: {d['watch']}"]
    L += ["", SITE + "/market"]
    return "\n".join(L)


WEEK_CH_MAX = 8      # 바뀐 것 종목 수 (나머지 '외 n')
WEEK_EV_MAX = 6      # 다음 주 일정 수


def weekly_text(conn, info: dict | None = None) -> str:
    """주간 점검 한 통 (2026-12-26 다시 짬 — 요약형, 일 11:00 = 카드 주간 갱신(일 08:00) 뒤, 주마다 한 번):
    카드 다시 볼 종목(칸마다 한 줄 — 가장 중요) · [이번 주 한눈에] · [이번 주 바뀐 것] 종목마다 한 줄(알림(날짜)·추세 전환·신호 이름·호재/악재 개수, 목록 순서, 최대 WEEK_CH_MAX) + 조용 수 ·
    [다음 주] 선 근처 이름 + 7일 일정. 웹 주간 판의 항목 문장은 사이트에서. info 에 end(주 마지막 거래일)."""
    from .web.daily import weekly
    from .web.refresh import review_state
    now = datetime.now(KST)
    w = weekly(conn, now.date())
    if info is not None:
        info.update(end=w.get("end"))
    L = [f"🗓 TRP 주간 점검 · {_md(w.get('start'))}~{_md(w.get('end'))}"]
    rs = review_state(conn)
    try:
        last = datetime.fromisoformat(rs["last"]) if rs.get("last") else None
    except ValueError:
        last = None
    if not last or now - last.astimezone(KST) > timedelta(days=6):
        L.append("⚠️ 이번 주 카드 주간 갱신 기록이 없습니다 — claude.ai 예약 작업 확인")
    L += _review_lines(conn, full=True)
    f = lambda v: f"{v:+.1f}%" if isinstance(v, (int, float)) else "-"     # noqa: E731
    st = [x for x in w["stocks"] if x.get("chg") is not None]
    if st:
        ix = w.get("index") or {}
        L += ["", "[이번 주 한눈에]",
              f"관심 평균 {f(sum(x['chg'] for x in st) / len(st))} · 코스피 {f(ix.get('KOSPI'))} · 코스닥 {f(ix.get('KOSDAQ'))}"]
        up = sorted([x for x in st if x["chg"] > 0], key=lambda x: -x["chg"])[:3]
        dn = sorted([x for x in st if x["chg"] < 0], key=lambda x: x["chg"])[:3]
        if up:
            L.append("많이 오름 " + " · ".join(f"{x['name']} {f(x['chg'])}" for x in up))
        if dn:
            L.append("많이 내림 " + " · ".join(f"{x['name']} {f(x['chg'])}" for x in dn))
    pos = {r["code"]: (r["pos"] if r["pos"] is not None else 1e9) for r in conn.execute("SELECT code, pos FROM stock_tier")}
    order = lambda x: pos.get(x.get("code"), 1e9)                          # noqa: E731 — 관심종목 목록 순서
    ch = sorted((x for x in w["stocks"] if x.get("changes")), key=order)
    quiet = len(w["stocks"]) - len(ch)
    L += ["", f"[이번 주 바뀐 것] {len(ch)}종목" + (f" · 조용 {quiet}" if quiet else "")]
    for x in ch[:WEEK_CH_MAX]:
        parts = []
        for c in x["changes"]:
            its = c.get("items") or []
            if c["kind"] == "alert":
                parts += [f"{it['text'].split(' — ')[0].replace(' · ', '·')}({_md(it.get('date'))})" for it in its]
            elif c["kind"] == "trend":
                parts += [f"추세 {it['text'].replace(' → ', '→')}" for it in its]
            elif c["kind"] == "signal":
                parts.append("신호 " + " · ".join(it["text"] for it in its[:2]) + (f" 외 {len(its) - 2}" if len(its) > 2 else ""))
            elif c["kind"] in ("good", "bad"):
                parts.append(f"{c['title']} {len(its)}")
        L.append(f"{_star(x.get('tier'))}{x['name']} — " + " · ".join(parts))
    if len(ch) > WEEK_CH_MAX:
        L.append(f"   외 {len(ch) - WEEK_CH_MAX}종목 — 사이트에서")
    try:                                                   # ◆ 알림 선 기록 한 줄 (2026-12-31, web/touches.py)
        from .web.touches import text_line
        tl = text_line(conn, str(w.get("start") or "").replace("-", "") or None)
        if tl:
            L += ["", tl + " — 설정 '알림 선 기록'"]
    except Exception:                                      # noqa: BLE001
        pass
    near = sorted(w.get("near") or [], key=order)
    evs = (w.get("events") or [])[:WEEK_EV_MAX]
    if near or evs:
        L += ["", "[다음 주]"]
        if near:
            L.append("선 근처 " + " · ".join(f"{_star(x.get('tier'))}{x['name']}" for x in near))
        if evs:
            L.append(" · ".join(f"{e['when']} {e['name']} {e['event']}" for e in evs))
    L += ["", SITE]
    return "\n".join(L)


# ==================== 아침 시황 (2026-12-26, 하나씩 — 1번째) ====================

def market_text(conn, brief_id: int | None = None) -> str | None:
    """시장분석 '아침 시황' 한 통: 예상·확신·한 줄 · 어제 예상 채점 · 밤사이 세계(숫자 칩 + 지역별 한 줄) · 국장 상태(숫자 줄 + 국장 한 줄) · 오늘 판단·대응·틀렸다고 볼 조건·일정 · 밖의 이슈 · 내 종목.
    brief_id 없으면 가장 최근 아침 시황. 없으면 None."""
    from .web.market_brief import CONF, PRED, history
    q = "SELECT id, base_date, pred, conf, summary, data, saved_at FROM market_briefs WHERE kind='morning' "
    r = conn.execute(q + ("AND id=?" if brief_id else "ORDER BY base_date DESC LIMIT 1"), ((brief_id,) if brief_id else ())).fetchone()
    if not r:
        return None
    d = json.loads(r["data"] or "{}")
    try:
        day = datetime.fromisoformat(r["saved_at"]).astimezone(KST)
    except ValueError:
        day = datetime.now(KST)
    w, j = d.get("world") or {}, d.get("judge") or {}
    L = [f"📈 TRP 아침 시황 · {_day(day)}", "",
         f"오늘 코스피 {PRED.get(r['pred'], '')} 예상 · 확신 {CONF.get(r['conf'], '')}", r["summary"]]
    prev = next((h for h in history(conn, 5) if h["base_date"] < r["base_date"]), None)   # 어제 예상 채점
    if prev and prev.get("hit") is not None:
        L.append(f"(어제 예상 {PRED.get(prev['pred'], '')} → 실제 {prev['result']:+.2f}% {'⭕ 맞음' if prev['hit'] else '❌ 틀림'})")
    chips = w.get("chips") or []
    if chips or w.get("points"):
        L += ["", "[밤사이 세계]"]
        if chips:
            L.append(" · ".join(f"{c['name']} {c.get('chg') or c.get('value') or ''}".strip() for c in chips[:8]))
        for p in (w.get("points") or [])[:5]:
            L.append(f"· {p['area']}: {p['text']}" if p.get("area") else f"· {p['text']}")
    from .web.market_brief import words_fix
    fv = words_fix(d.get("facts2"))                 # 국장 상태 = 화면 숫자 줄(이름표 · 숫자), 만기는 7일 안일 때만
    def _far(x):
        if x["k"] != "옵션 만기":
            return False
        try:
            return int(x["v"].split("·")[-1].strip().split("일")[0]) > 7
        except ValueError:
            return False
    fl, wide = [], []
    for x in fv:
        if not x.get("v") or _far(x):
            continue
        k, v = x["k"], x["v"]
        if k in ("상승·하락 종목", "신고가·신저가"):          # 한 줄로 합침
            wide.append(v)
        elif k == "과거 통계":
            fl.append("과거 " + v)
        elif k.endswith("수급"):
            fl.append(f"{k}: {v}")
        else:
            fl.append(f"{k} {v}")
    if wide:
        fl.append(" · ".join(wide))
    if fl or d.get("korea"):
        L += ["", "[국장 상태]"] + fl
        if d.get("korea"):
            L.append(d["korea"])
    if j.get("text"):
        L += ["", "[오늘 판단]", j["text"]]
    if j.get("plan"):
        L += ["대응"] + [f"· {x.get('if', '')} → {x.get('then', '')}" if x.get("if") else f"· {x.get('then', '')}" for x in j["plan"]]
    if j.get("wrong_if"):
        L.append(f"틀렸다고 볼 조건: {j['wrong_if']}")
    if j.get("schedule"):
        L.append("일정: " + " · ".join(j["schedule"]))
    outs = d.get("outside") or []
    if outs:
        cut = lambda t: t if len(t) <= 90 else t[:89] + "…"
        L += ["", "[밖의 이슈]"] + [f"· {o['title']}: {cut(o.get('text', ''))}" for o in outs[:4]]
    mine = d.get("mine") or []
    if mine:
        L += ["", "[내 종목]"] + [f"{ {'good': '▲ ', 'bad': '▼ '}.get(m.get('effect'), '· ') }{m['name']} {m.get('text', '')}".strip() for m in mine[:6]]
    L += ["", SITE + "/market"]
    return "\n".join(L)


# ---- 배치 에러 알림 (2026-12-26): 저녁 배치가 다 끝난 뒤 문제 있을 때만 한 통 ----
# run_evening_batch.sh|.ps1 → 처음 `cli batch-begin`(meta evening_started), 끝에 `cli telegram-batch --failed 단계,…`(종료 코드 ≠ 0 인 단계).
# 문제 = 종료 코드 ≠ 0 · 이번 실행에서 오류·중간에 멈춤·'실패 N'(N>0) · 기준일 데이터 누락(일봉·지수·시장 수급·공시·매매동향·공매도).
# 리포트 사이트 문제(ISC 등)는 실패가 아님. 문제없으면 안 보냄. 아침 메시지는 어제 배치가 안 끝났으면 맨 위 한 줄(batch_warn).
BATCH_MISS_JOBS = ("daily", "index", "index_flow", "disclosures", "investor", "short")


def batch_text(conn, since: str | None, failed: list[str] | tuple = ()) -> str | None:
    import re as _re
    from .web.app import EVENING_STEPS, _missing_base, _missing_count, step_log
    prog = {r["job"]: dict(r) for r in conn.execute("SELECT job, phase, message, updated_at FROM collect_progress")}
    probs = []
    for job, name in EVENING_STEPS:
        p = prog.get(job) or {}
        ran = bool(since and (p.get("updated_at") or "") >= since)
        msg = (p.get("message") or "").strip()
        nfail = int((_re.search(r"실패 (\d+)", msg) or [0, 0])[1]) if ran else 0
        line = None
        if ran and p.get("phase") == "error":
            line = f"오류 — {msg[:80] or '메시지 없음'}"
        elif ran and p.get("phase") == "running":
            line = "중간에 멈춤"
        elif nfail:
            try:
                names = []
                for x in step_log(job)["lines"]:
                    n = x.get("name") or x.get("code")
                    if n and n not in names:
                        names.append(n)
            except Exception:              # noqa: BLE001 — 로그를 못 읽어도 알림은 감
                names = []
            line = f"일부 실패 {nfail}" + (f" — {', '.join(names[:5])}{' …' if len(names) > 5 else ''}" if names else "")
        elif job in failed:
            line = "종료 코드 오류" + (f" — {msg[:60]}" if msg and ran else " (로그 확인)")
        if line:
            probs.append(f"· {name}: {line}")
    base = _missing_base(conn)
    miss = []
    if base:
        names = dict(EVENING_STEPS)
        for job in BATCH_MISS_JOBS:
            try:
                n = _missing_count(conn, job, base)
            except Exception:                  # noqa: BLE001
                n = None
            if n:
                miss.append(f"{names[job].split('(')[0]} {n:,}")
    if not probs and not miss:
        return None
    now = datetime.now(KST)
    head = f"⚠️ 저녁 배치 {now:%m-%d}" + (f" — {len(probs)}단계 문제" if probs else " — 누락")
    L = [head] + probs
    if miss:
        L.append(f"· 누락({_md(base)} 기준): " + " · ".join(miss))
    L.append("자세한 건 설정 > 배치 현황")
    return "\n".join(L)


def batch_warn(conn) -> str | None:
    """아침 메시지 맨 위 한 줄: 어제(직전 평일) 저녁 배치가 안 돌았거나 안 끝났으면."""
    from . import db
    now = datetime.now(KST)
    prev = now.date() - timedelta(days=1)
    while prev.weekday() >= 5:
        prev -= timedelta(days=1)
    started = db.meta_get(conn, "evening_started") or ""
    done = db.meta_get(conn, "evening_done") or ""
    try:
        sday = datetime.fromisoformat(started).astimezone(KST).date() if started else None
    except ValueError:
        sday = None
    if not started:                        # 시작 기록이 아직 한 번도 없음(이 기능 넣기 전) — 알리지 않음
        return None
    if sday is None or sday < prev:
        return f"⚠️ {_md(prev.strftime('%Y%m%d'))} 저녁 배치가 돌지 않았습니다 — 서버 확인"
    if done != started:
        return f"⚠️ {_md(prev.strftime('%Y%m%d'))} 저녁 배치가 끝나지 않았습니다 — 설정 > 배치 현황 확인"
    return None


def job_fail_text(what: str, rc: int, log: str | None = None) -> str:
    """하나짜리 작업(마감 뒤 시장 저장·백업) 실패 한 통 — 로그 마지막 실패 줄 하나."""
    import re as _re
    from pathlib import Path
    last = ""
    if log:
        try:
            lines = Path(log).read_text(encoding="utf-8", errors="replace").splitlines()
            start = max((i for i, ln in enumerate(lines) if ln.startswith("=====") and "시작" in ln), default=0)
            run = [ln for ln in lines[start:] if ln.strip() and not ln.startswith("=====")]
            fails = [ln for ln in run if _re.search(r"실패|오류|error|exception|traceback|timeout", ln, _re.I)]
            last = (fails or run or [""])[-1].strip()[:150]
        except OSError:
            pass
    return f"⚠️ {what} 실패 (종료 코드 {rc}) · {datetime.now(KST):%m-%d %H:%M}" + (f"\n{last}" if last else "")


def send_quiet(text: str | None, what: str) -> str:
    """저장할 때 바로 보내기용 — 실패해도 저장은 그대로, 결과 한 줄만 돌려준다(설정이 없으면 '설정 없음')."""
    if not text:
        return f"텔레그램 {what}: 보낼 내용 없음"
    if not configured():
        return f"텔레그램 {what}: 설정 없음(.env) — 안 보냄"
    try:
        send(text)
        return f"텔레그램 {what}: 보냄"
    except Exception as e:                       # noqa: BLE001
        return f"텔레그램 {what}: 실패 — {e}"
