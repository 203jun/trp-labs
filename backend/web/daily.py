"""매일 점검 — 관심 종목의 그날 일을 카드와 맞춰 본다 (2026-12-12).

돌리는 법: claude.ai 예약 작업(평일 저녁 배치가 끝난 새벽)이 TRP 커넥터(MCP)로
  daily_list(오늘 대상·기준일·배치 상태) → 종목마다 daily_start(프롬프트 '매일 점검'에 카드·오늘 데이터·
  가격 위치·최근 점검 기록·장부를 채움) → 웹 검색으로 뉴스 확인 → save_daily(사용자 확인 없이 바로 저장).
대상: 관심(★) 종목 전부 + 신호가 난 대기 종목(signal_targets → signals.py, 설정 '신호' 탭).
기준일(base_date) = 마지막으로 확정 완료한 거래일(meta daily_final_through). 같은 종목·기준일은 한 번만
  (다시 저장하면 덮어씀). 뉴스는 서버가 모으지 않고 AI 가 웹 검색으로 찾는다.
알림(2026-12-25, 예전 '판정'): 재점검(review) > 이탈(care) > 돌파(brk) > 근접(near) > 관망(wait). 화면 이름은 선까지(아래 1 이탈).
  가격 자리 = 서버가 카드 '계획' 칸과 기준일 종가로 계산(plan_position, 기준 PLAN_RULES) —
  재점검 = AI(뉴스·일정 결과·포기 조건). 최종 = 둘 중 무거운 쪽. 소식 칩(alerts) = AI 가 그날 중요한 호재·악재 0~2개.
  한 줄 = 서버 위치 줄(plan_pos.line + 다음 일정) + AI summary(무슨 일 → 카드에 어떤 뜻).
  예전 판정(none·info·watch·hit)은 지우지 않고 읽을 때 새 이름으로(OLD_VERDICT).
매수·매도를 권하지 않는다 — 카드의 포기 조건·현실화 조건 기준으로 지금 위치만 체크.
보기: 종목분석 관심·대기 목록(종목 아래 한 줄), 종목상세 '매일 점검'(핵심사항 아래).
"""
import json
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query

from .. import db

router = APIRouter()
KST = timezone(timedelta(hours=9))
MAX_TEXT = 4000

# 알림(2026-12-25, 예전 '판정'): 재점검 > 이탈 > 돌파 > 근접 > 관망. 화면 이름은 선까지 붙여 'n 아래 1 이탈'처럼(plan_pos.label)
VERDICTS = {"review": "재점검", "care": "이탈", "brk": "돌파", "near": "근접", "wait": "관망"}
_RANK = {"review": 0, "care": 1, "brk": 2, "near": 3, "wait": 4}
# 예전 기록 → 새 이름: 12-18 이전(none·info·watch·hit), 12-18~12-24 도달(zone = 관심 구간에 옴 → 아래 근접)
OLD_VERDICT = {"none": "wait", "info": "wait", "watch": "near", "hit": "care", "zone": "near"}
OLD_ROLE = {"관심": "아래 1", "조심": "아래 2", "저항": "위 1", "과열": "위 2"}   # 12-18~12-24 계획 역할
AI_VERDICTS = {"normal": "재점검 아님", "review": "재점검"}
NEAR_PCT = 3.0          # 위 1 아래·아래 1 위 3% 안(또는 구간 안) = 근접
EVENT_DAYS = 3          # 날짜가 정해진 카드 일정 D-3 안 = 신호 '일정 D-n' (알림은 안 바꿈)
TOUCH_GAP = 20         # 알림 선 도달: 같은 선은 이 거래일 안에 다시 알리지 않음 (2026-12-31)
MAX_ALERTS = 2
MAX_ITEMS = 8          # 오늘 일 근거(items) 최대 개수
PLAN_RULES = ("이탈 = 종가가 아래 1(또는 아래 2) 구간 아래로 마감 · 돌파 = 종가가 위 1(또는 위 2) 구간 위로 마감 · "
              f"근접 = 아래 1 구간 안 또는 위 {NEAR_PCT:.0f}% 안, 위 1 구간 안 또는 아래 {NEAR_PCT:.0f}% 안 · 관망 = 선 사이. "
              "뚫린 선은 그날 점검 뒤 서버가 지금 가격으로 다시 맞춤(다음 날부턴 새 위 1·아래 1 기준 — AI 가 고른 선은 안 바꾸고 주간 갱신 때 다시 고름). "
              f"◆ 알림 선 도달 = 카드가 정한 알림 선에 그날 고가·저가가 닿음(같은 선은 {TOUCH_GAP}거래일에 한 번, 알림과 따로). "
              f"날짜가 정해진 카드 일정 D-{EVENT_DAYS} 안은 신호만. 재점검 = AI")


def vcode(v: str | None) -> str:
    return OLD_VERDICT.get(v or "", v or "wait")


def vlabel(v: str | None) -> str:
    return VERDICTS.get(vcode(v), v or "")
# 카드와 대조·매매 체크의 표시는 세 가지로 고정 (2026-12-12): 이 종목에 좋은 쪽 / 나쁜 쪽 / 상관없음.
# 매매 체크(포기 조건·현실화 조건)는 조건에서 멀어지면 호재, 가까워지거나 닿으면 악재, 그대로면 무관.
EFFECTS = ("호재", "악재", "무관")
STATUSES = EFFECTS
MAX_SUMMARY = 80        # 한 줄 최대 글자 (목록에서 한 줄로 보이게)
# 기준일 데이터를 만드는 저녁 배치 단계 (collect_progress.job)
_STEPS = (("daily", "일봉"), ("investor", "투자자동향"), ("short", "공매도"), ("reports", "리포트"),
          ("disclosures", "공시"))


def _d(s: str | None) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 and s.isdigit() else (s or "")


def _ymd(s: str) -> str:
    """'2026-12-11' / '20261211' → '20261211'. 틀리면 ValueError."""
    t = re.sub(r"[^0-9]", "", str(s or ""))
    if len(t) != 8:
        raise ValueError(f"기준일 형식이 아닙니다: {s!r} (YYYY-MM-DD)")
    date(int(t[:4]), int(t[4:6]), int(t[6:8]))
    return t


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def base_date(conn) -> str | None:
    """점검 기준일 = 마지막으로 확정 완료한 거래일."""
    v = db.meta_get(conn, "daily_final_through")
    if v:
        return v
    r = conn.execute("SELECT MAX(date) d FROM trading_days").fetchone()
    return r["d"] if r else None


# ==================== 대상 ====================

def signal_targets(conn, base: str) -> list[dict]:
    """신호가 난 대기 종목 [{"code", "reason": "신호: …"}] — 기준은 설정 '신호' 탭 (signals.py).
    기준일에 켜진 사건(추세 전환·가격·수급·공시·리포트)이 난 대기 종목."""
    from .signals import wait_targets
    return wait_targets(conn, base)


def _plan_of(conn, code: str) -> dict:
    card = _card(conn, code)
    if not card or not card["data"]:
        return {}
    try:
        return (json.loads(card["data"]) or {}).get("plan") or {}
    except ValueError:
        return {}


def plan_touch(conn, code: str, base: str | None, pl: dict | None = None) -> list[dict]:
    """알림 선 도달 (2026-12-31): 카드 계획의 알림 선(alert) 구간에 기준일 고가·저가가 닿았나.
    같은 선은 TOUCH_GAP 거래일 안(계획을 정한 날부터)에 닿은 적이 있으면 다시 알리지 않음 — 선 근처를 오르내려도 한 번.
    [{role, lo, hi, watch, reason, dir('올라와'|'내려와'|''), high, low, close}]"""
    if not base:
        return []
    pl = _plan_of(conn, code) if pl is None else pl
    lv = pl.get("levels") or []
    bf = pl.get("before") or {}
    if bf.get("levels") and str(bf.get("base_date") or "").replace("-", "") == base:
        lv = bf["levels"]                          # 그날 선을 다시 맞췄으면 바꾸기 전 선으로
    al = [x for x in lv if x.get("alert") and x.get("lo") is not None]
    if not al:
        return []
    bars = conn.execute("SELECT date, high, low, close FROM daily_bars WHERE code=? AND date<=? AND is_final=1 "
                        "ORDER BY date DESC LIMIT ?", (code, base, TOUCH_GAP + 1)).fetchall()
    if not bars or bars[0]["date"] != base:
        return []
    since = str(pl.get("base_date") or "").replace("-", "")
    out = []
    for x in al:
        def hit(b):
            return (b["low"] or b["close"]) <= x["hi"] and (b["high"] or b["close"]) >= x["lo"]
        if not hit(bars[0]):
            continue
        if any(hit(b) for b in bars[1:] if b["date"] >= since):
            continue
        pc = bars[1]["close"] if len(bars) > 1 else None
        d = "내려와" if pc and pc > x["hi"] else "올라와" if pc and pc < x["lo"] else ""
        t = {"role": x["role"], "lo": x["lo"], "hi": x["hi"], "watch": x.get("watch") or "",
             "reason": x.get("reason") or x.get("why") or "", "dir": d, "src": x.get("src") or "",
             "high": bars[0]["high"], "low": bars[0]["low"], "close": bars[0]["close"]}
        t["label"] = touch_label(t)
        out.append(t)
    return out


def alert_near(conn, code: str, price: float, high: float | None = None, low: float | None = None, pct: float | None = None) -> list[str]:
    """마감 점검용 (2026-12-31): 장중 가격으로 본 카드 ◆ 알림 선 — 오늘 고가·저가가 닿았으면 '닿음', 아니면 NEAR_PCT % 안일 때만 거리.
    20거래일 한 번 규칙은 안 씀(그날 저녁 매일 점검이 정식 알림). ['◆ 아래 2 41만 닿음 — 볼 것: …', '◆ 위 1 52만까지 +2.1%']"""
    pct = NEAR_PCT if pct is None else pct
    pl = _plan_of(conn, code)
    out = []
    for x in pl.get("levels") or []:
        if not x.get("alert") or x.get("lo") is None or not price:
            continue
        hi_, lo_ = high or price, low or price
        w = f" — 볼 것: {x['watch']}" if x.get("watch") else ""
        if lo_ <= x["hi"] and hi_ >= x["lo"]:
            out.append(f"◆ {x['role']} {_man(x['lo'] if price < x['lo'] else x['hi'] if price > x['hi'] else price)} 닿음{w}")
            continue
        tgt = x["lo"] if price < x["lo"] else x["hi"]
        dist = (tgt / price - 1) * 100
        if abs(dist) <= pct:
            out.append(f"◆ {x['role']} {_man(tgt)}까지 {dist:+.1f}%{w}")
    return out


def touch_label(t: dict) -> str:
    """'아래 2 41만 도달' (한 가격이면 그 가격, 구간이면 가까운 쪽)."""
    px = t["hi"] if t.get("dir") == "내려와" else t["lo"]
    return f"{t['role']} {_man(px)} 도달"


def targets(conn) -> dict:
    base = base_date(conn)
    rows = [{"code": r["code"], "reason": "관심"} for r in conn.execute(
        "SELECT t.code FROM stock_tier t JOIN stocks s ON s.code=t.code WHERE t.tier='focus' ORDER BY s.name")]
    # 알림 선 도달 (2026-12-31): 초관심·관심·체크 모두 — 상한 없이 그날 점검
    touch = {}
    for r in conn.execute("SELECT code FROM stock_tier WHERE tier IN ('focus','wait','check')"):
        t = plan_touch(conn, r["code"], base)
        if t:
            touch[r["code"]] = "선 도달: " + ", ".join(touch_label(x) for x in t)
    for x in rows:
        if x["code"] in touch:
            x["reason"] += " · " + touch.pop(x["code"])
    rows += [{"code": c, "reason": why} for c, why in sorted(touch.items())]
    have = {r["code"] for r in rows}
    for x in signal_targets(conn, base):
        if x["code"] in have:
            r = next(r for r in rows if r["code"] == x["code"])
            if r["reason"] != "관심" and not r["reason"].startswith("관심 "):
                r["reason"] += " · " + x["reason"]
        else:
            rows.append(x)
    out = []
    for x in rows:
        s = conn.execute("SELECT code, name FROM stocks WHERE code=?", (x["code"],)).fetchone()
        if not s:
            continue
        last = conn.execute("SELECT date FROM daily_bars WHERE code=? AND is_final=1 ORDER BY date DESC LIMIT 1",
                            (s["code"],)).fetchone()
        done = conn.execute("SELECT verdict FROM daily_checks WHERE code=? AND base_date=?",
                            (s["code"], base)).fetchone() if base else None
        prev = conn.execute("SELECT MAX(base_date) b FROM daily_checks WHERE code=?", (s["code"],)).fetchone()["b"]
        new_data = bool(last) and (prev is None or last["date"] > prev)   # 지난 점검 뒤 새 일봉이 들어왔나
        out.append({"stock": f"{s['name']}({s['code']})", "code": s["code"], "name": s["name"],
                    "reason": x["reason"], "has_card": _card(conn, s["code"]) is not None,
                    "last_bar": _d(last["date"]) if last else None,
                    "checked": vlabel(done["verdict"]) if done else None,
                    "new_data": new_data})
    prog = {r["job"]: r for r in conn.execute(
        "SELECT job, phase, message, updated_at FROM collect_progress")}
    batch, warn = [], []
    for job, label in _STEPS:
        p = prog.get(job)
        st = p["phase"] if p else "기록 없음"
        batch.append({"step": label, "phase": st, "updated_at": p["updated_at"] if p else None,
                      "message": (p["message"] or "")[:200] if p else ""})
        if st in ("error", "running"):
            warn.append(f"{label} 단계가 '{st}' 상태 — 기준일 {_d(base)} 데이터가 빠졌을 수 있음")
    stale = [x["stock"] for x in out if x["last_bar"] and base and x["last_bar"] != _d(base)]
    if stale:
        warn.append(f"기준일 일봉이 없는 종목: {', '.join(stale)} (거래정지 또는 수집 누락)")
    return {"base_date": _d(base), "batch": batch, "warnings": warn, "targets": out,
            "todo": sum(1 for x in out if not x["checked"] and x["new_data"])}


def _card(conn, code: str):
    from .study import stock_ledger
    lg = stock_ledger(conn, code)
    if not lg:
        return None
    return conn.execute("SELECT id, raw, data, as_of, checks FROM ledger_cards WHERE ledger_id=? "
                        "ORDER BY id DESC LIMIT 1", (lg["id"],)).fetchone()


# ==================== 오늘 데이터 ({오늘데이터}) ====================

def _eok(v) -> str:
    x = (v or 0) / 1e8
    return f"{x:,.0f}억" if abs(x) >= 10 else f"{x:,.1f}억"


# ==================== 자리 (서버 판정, 기준 고정) ====================
# 매일 같은 기준으로 계산해서 종목끼리·날짜끼리 비교할 수 있게 한다. 기준을 바꾸면 이 표도 바꿀 것.
POS_RULES = {
    "가격": "250일 고가·저가 사이 위치: 20% 미만 저점권 · 20~40% 하단 · 40~60% 중간 · 60~80% 상단 · 80% 이상 고점권",
    "추세": "추세 (설정 '신호' 탭): 정배열 상승 · 역배열 하락 · 그 밖은 52주 구간 아래쪽 바닥, 위쪽 천장",
    "수급": "외국인+기관 20일 순매수 ÷ 20일 거래대금: +3% 이상 유입 · -3% 이하 이탈 · 그 사이 중립",
    "거래": "5일 평균 거래대금 ÷ 20일 평균: 1.5배 이상 늘어남 · 0.7배 이하 줄어듦 · 그 사이 평소",
}


def position_tags(conn, code: str, base: str | None) -> list[dict]:
    """자리 4가지 [{key, label, tone, basis}]. tone = up(좋은 쪽)/down(나쁜 쪽)/flat — 화면 색."""
    base = base or base_date(conn) or "99999999"
    bars = conn.execute("SELECT date, high, low, close, trade_value FROM daily_bars WHERE code=? AND date<=? "
                        "AND is_final=1 ORDER BY date DESC LIMIT 250", (code, base)).fetchall()
    out = []
    if not bars:
        return out
    c = bars[0]["close"]
    hi, lo = max(b["high"] for b in bars), min(b["low"] for b in bars)
    if hi > lo:
        p = (c - lo) / (hi - lo) * 100
        label = "저점권" if p < 20 else "하단" if p < 40 else "중간" if p < 60 else "상단" if p < 80 else "고점권"
        out.append({"key": "가격", "label": label, "tone": "flat",
                    "basis": f"250일 구간 {p:.0f}% (고가 {hi:,} · 저가 {lo:,} · 종가 {c:,})"})
    from .signals import stage
    st = stage(conn, code, base)
    if st:
        label = st["label"]
        if st["changed"]:
            label = f"{st['changed']['from_label']} → {st['label']} ({int(st['changed']['ymd'][4:6])}.{st['changed']['ymd'][6:]})"
        out.append({"key": "추세", "label": label, "tone": {"good": "up", "bad": "down"}.get(
            {2: "good", 4: "bad"}.get(st["stage"], "mid"), "flat"), "basis": st["basis"]})
    tv = [b["trade_value"] or 0 for b in bars[:20]]
    fl = conn.execute("SELECT COUNT(*) k, SUM(foreign_) fo, SUM(institution) ins FROM (SELECT * FROM investor_flows "
                      "WHERE code=? AND date<=? ORDER BY date DESC LIMIT 20)", (code, base)).fetchone()
    if fl["k"] and sum(tv):
        net = (fl["fo"] or 0) + (fl["ins"] or 0)            # 백만원
        r = net / (sum(tv) / 1e6) * 100
        label, tone = ("유입", "up") if r >= 3 else ("이탈", "down") if r <= -3 else ("중립", "flat")
        who = "외국인·기관" if (fl["fo"] or 0) * (fl["ins"] or 0) > 0 else \
            ("외국인" if abs(fl["fo"] or 0) >= abs(fl["ins"] or 0) else "기관")
        out.append({"key": "수급", "label": f"{who} {label}" if label != "중립" else label, "tone": tone,
                    "basis": f"20일 외국인 {fl['fo'] or 0:+,} · 기관 {fl['ins'] or 0:+,}백만원 = 거래대금의 {r:+.1f}%"})
    if len(tv) >= 20 and sum(tv):
        a5, a20 = sum(tv[:5]) / 5, sum(tv) / 20
        k = a5 / a20
        label = "늘어남" if k >= 1.5 else "줄어듦" if k <= 0.7 else "평소"
        out.append({"key": "거래", "label": label, "tone": "flat",
                    "basis": f"5일 평균 {_eok(a5)} ÷ 20일 평균 {_eok(a20)} = {k:.1f}배"})
    for t in out:
        t["rule"] = POS_RULES[t["key"]]
    return out


# ==================== 계획 자리 (3단계 판정 — 서버 계산) ====================

def _man(v: float) -> str:
    """가격 짧게: 345000 → '34.5만', 1,234,000 → '123만', 9,870 → '9,870'."""
    v = float(v)
    if v >= 1e6:
        return f"{v / 1e4:,.0f}만"
    if v >= 1e4:
        return f"{v / 1e4:.1f}만".replace(".0만", "만")
    return f"{v:,.0f}"


def _rng(x: dict) -> str:
    return _man(x["lo"]) if x["lo"] == x["hi"] else f"{_man(x['lo'])}~{_man(x['hi'])}"


_RE_DAY = re.compile(r"(20\d\d)[-./년\s]*(\d{1,2})[-./월\s]+(\d{1,2})(?!\d)")
_RE_MON = re.compile(r"(20\d\d)[-./년\s]*(\d{1,2})(?!\d)(?:\s*월?\s*~\s*(\d{1,2}))?")
_RE_HALF = re.compile(r"(20\d\d)\s*(상반기|하반기|[1-4]분기)")


def _event_when(s: str, today: date):
    """카드 일정 날짜 글 → (정렬용 date, 표시 'D-3' 또는 '2월 중', 날짜까지 정해졌나, 끝난 날). 못 읽으면 None."""
    t = str(s or "")
    m = _RE_DAY.search(t)
    if m:
        try:
            d = date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            d = None
        if d:
            n = (d - today).days
            return d, ("D-day" if n == 0 else f"D-{n}"), True, d
    m = _RE_MON.search(t)
    if m and 1 <= int(m[2]) <= 12:
        y, mo = int(m[1]), int(m[2])
        last = int(m[3]) if m[3] and mo < int(m[3]) <= 12 else mo        # '2027-03~04' = 3~4월
        end = (date(y + (last == 12), last % 12 + 1, 1) - timedelta(days=1))
        start = date(y, mo, 1)
        return start, ("진행 중" if start <= today else (f"{mo}~{last}월" if last != mo else f"{mo}월 중")), False, end
    m = _RE_HALF.search(t)
    if m:
        y = int(m[1])
        q = {"상반기": (1, 6), "하반기": (7, 12), "1분기": (1, 3), "2분기": (4, 6), "3분기": (7, 9), "4분기": (10, 12)}[m[2]]
        start = date(y, q[0], 1)
        end = date(y + (q[1] == 12), q[1] % 12 + 1, 1) - timedelta(days=1)
        mid = start + (end - start) / 2
        return mid, ("진행 중" if start <= today else m[2]), False, end
    return None


def _next_event(events: list, today: date):
    """아직 안 지난 카드 일정 중 가장 가까운 것 → {event, when, days(날짜가 정해졌을 때만)}."""
    best = None
    for e in events or []:
        w = _event_when(e.get("date"), today)
        if not w or w[3] < today:
            continue
        if best is None or w[0] < best[0]:
            best = (w[0], {"event": e.get("event") or "", "when": w[1],
                           "days": (w[0] - today).days if w[2] else None})
    return best[1] if best else None


def _numbered(lv: list) -> list:
    """선 이름을 위치로 다시 붙임 (2026-12-25): 쪽(위·아래)은 역할에서, 번호는 가까운 순 — 위는 낮은 것부터 위 1·위 2,
    아래는 높은 것부터 아래 1·아래 2. 예전 카드(관심·조심)는 조심이 관심보다 위인 경우가 있어 이름 대응만으로는 뒤집혔다."""
    L = [{**x, "r": OLD_ROLE.get(x["role"], x["role"])} for x in lv]
    ups = sorted([x for x in L if x["r"].startswith("위")], key=lambda x: x["lo"])
    dns = sorted([x for x in L if x["r"].startswith("아래")], key=lambda x: -x["hi"])
    for i, x in enumerate(ups):
        x["r"] = f"위 {i + 1}"
    for i, x in enumerate(dns):
        x["r"] = f"아래 {i + 1}"
    return ups + dns + [x for x in L if not x["r"].startswith(("위", "아래"))]


def plan_position(conn, code: str, base: str | None, today: date | None = None,
                  price: float | None = None, price_date: str | None = None) -> dict | None:
    """카드 '계획' 칸 + 기준일 종가 → 가격 판정 {verdict, line, next, chips, close, base_date, plan_as_of, rule}.
    카드가 없으면 None. 계획이 없으면 verdict='wait'·line='계획 없음' (다음 일정만).
    price 를 주면 그 가격(장중 현재가·마감 뒤 값, 마감 점검)으로 판정 — 문구의 '마감'은 '지금'으로 읽는다."""
    card = _card(conn, code)
    if not card or not card["data"]:
        return None
    try:
        d = json.loads(card["data"])
    except ValueError:
        return None
    today = today or datetime.now(KST).date()
    base = base or base_date(conn) or "99999999"
    two = conn.execute("SELECT date, close FROM daily_bars WHERE code=? AND date<=? AND is_final=1 "
                       "ORDER BY date DESC LIMIT 2", (code, base)).fetchall()
    bar = two[0] if two else None
    prev_close = two[1]["close"] if len(two) > 1 else None
    if price:
        prev_close = bar["close"] if bar and (price_date or "") > bar["date"] else prev_close
        bar = {"date": price_date or (bar["date"] if bar else ""), "close": price}
    nxt = _next_event(d.get("events"), today)
    nxt_txt = f"다음: {nxt['event']} {nxt['when']}" if nxt else ""
    out = {"verdict": "wait", "line": "", "next": nxt_txt, "chips": [], "close": bar["close"] if bar else None,
           "base_date": _d(bar["date"]) if bar else None, "plan_as_of": card["as_of"], "rule": PLAN_RULES}
    pl = d.get("plan") or {}
    lv = pl.get("levels") or []
    bf = pl.get("before") or {}
    new_lv = None
    if bf.get("levels") and bar and not price and str(bf.get("base_date") or "").replace("-", "") == bar["date"]:
        new_lv = lv                                 # 카드의 지금 선 (다시 맞춘 뒤) — 화면에 함께 보여 줌
        lv = bf["levels"]                           # 그날 저녁 배치가 선을 다시 맞췄으면, 그날 알림은 바꾸기 전 선으로
        out["lines_realigned"] = True
    out["label"] = ""
    if not lv or not bar:
        out["line"] = "계획 없음 — 카드를 다시 만들면 가격 자리가 나옴" if not lv else "종가 없음"
    else:
        c = bar["close"]
        pct = lambda p: f"{(p / c - 1) * 100:+.1f}%"
        L = _numbered(lv)
        ups = sorted([x for x in L if x["r"].startswith("위")], key=lambda x: x["lo"])
        dns = sorted([x for x in L if x["r"].startswith("아래")], key=lambda x: -x["hi"])
        b_dn = [x for x in dns if c < x["lo"]]
        b_up = [x for x in ups if c > x["hi"]]
        fx = None                                  # 알림 이유가 된 선 (사다리에서 강조)
        d1 = next((x for x in dns if c >= x["lo"]), None)       # 깨지지 않은 가장 가까운 아래 선
        u1 = next((x for x in ups if c <= x["hi"]), None)       # 뚫리지 않은 가장 가까운 위 선
        up_txt = (f"위 {_rng(u1)} 안" if c >= u1["lo"] else f"위 {_man(u1['lo'])} {pct(u1['lo'])}") if u1 else ""
        dn_txt = (f"아래 {_rng(d1)} 안" if c <= d1["hi"] else f"아래 {_man(d1['hi'])} {pct(d1['hi'])}") if d1 else ""
        if b_dn:
            fx = b_dn[-1]
            out["verdict"], out["label"] = "care", f"{fx['r']} 이탈"
            out["line"] = " · ".join(x for x in (f"{fx['r']} {_man(fx['lo'])} 이탈", dn_txt) if x)
        elif b_up:
            fx = b_up[-1]
            out["verdict"], out["label"] = "brk", f"{fx['r']} 돌파"
            out["line"] = " · ".join(x for x in (up_txt, f"{fx['r']} {_man(fx['hi'])} 돌파") if x)
        else:
            gd = (c / d1["hi"] - 1) * 100 if d1 else None          # 아래 1 상단 위 몇 % (구간 안이면 ≤ 0)
            gu = (u1["lo"] / c - 1) * 100 if u1 else None          # 위 1 하단까지 몇 %
            nd = d1 is not None and gd <= NEAR_PCT
            nu = u1 is not None and gu <= NEAR_PCT
            if nd and nu:
                nd, nu = (gd <= gu), (gd > gu)
            if nd:
                fx = d1
                out["verdict"], out["label"] = "near", f"{d1['r']} 근접"
            elif nu:
                fx = u1
                out["verdict"], out["label"] = "near", f"{u1['r']} 근접"
            out["line"] = " · ".join(x for x in (up_txt, dn_txt) if x) or "계획 선 사이"
        crossed = b_up + b_dn                      # 오늘 넘거나 깨진 선 (뜻 풀이 = AI level_note, 없으면 근거 why)
        if crossed:
            out["crossed"] = [{"role": x["r"], "lo": x["lo"], "hi": x["hi"], "kind": "돌파" if x in b_up else "이탈",
                               "why": x.get("why") or ""} for x in sorted(crossed, key=lambda x: -x["hi"])]
        # 사다리: 계획 선 전부(위 → 아래) + 종가 대비 % (구간 안이면 0) + 알림 이유 표시
        def _pct(x):
            return 0.0 if x["lo"] <= c <= x["hi"] else round(((x["lo"] if x["lo"] > c else x["hi"]) / c - 1) * 100, 1)
        out["levels"] = [{"role": x["r"], "lo": x["lo"], "hi": x["hi"], "pct": _pct(x),
                          "focus": fx is not None and x["lo"] == fx["lo"] and x["hi"] == fx["hi"],
                          "state": "돌파" if x in b_up else "이탈" if x in b_dn else None}
                         for x in sorted(L, key=lambda x: -x["hi"])]
        out["close_chg"] = round((c / prev_close - 1) * 100, 1) if prev_close else None
        if new_lv:
            # 선을 다시 맞춘 날 (2026-12-25): 알림(이탈·돌파)은 바꾸기 전 선으로 정하지만, 화면 사다리·위치 줄은 카드에 있는
            # 지금 선으로 — 카드와 숫자가 같게. 깨진 옛 선은 '이전 선 45만 이탈'로만 (이름 '아래 1'은 새 선과 겹쳐 안 씀)
            N = sorted(_numbered(new_lv), key=lambda x: -x["hi"])
            nu = next((x for x in sorted(N, key=lambda x: x["lo"]) if x["r"].startswith("위") and c <= x["hi"]), None)
            nd = next((x for x in N if x["r"].startswith("아래") and c >= x["lo"]), None)
            out["new_line"] = " · ".join(t for t in (
                (f"{nu['r']} {_rng(nu)} 안" if c >= nu["lo"] else f"{nu['r']} {_man(nu['lo'])} {pct(nu['lo'])}") if nu else "",
                (f"{nd['r']} {_rng(nd)} 안" if c <= nd["hi"] else f"{nd['r']} {_man(nd['hi'])} {pct(nd['hi'])}") if nd else "") if t)
            out["levels"] = [{"role": x["r"], "lo": x["lo"], "hi": x["hi"], "pct": _pct(x), "focus": False, "state": None} for x in N]
            for x in out.get("crossed") or []:
                x["role"] = "이전 선"
            if fx is not None and out["verdict"] in ("care", "brk"):
                k = "이탈" if out["verdict"] == "care" else "돌파"
                px = _man(fx["lo"] if k == "이탈" else fx["hi"])
                out["label"] = f"이전 선 {px} {k}"
                out["line"] = " · ".join(t for t in (f"이전 선 {px} {k}", out["new_line"]) if t)
    if nxt and nxt["days"] is not None and 0 <= nxt["days"] <= EVENT_DAYS:
        out["chips"].append({"label": f"일정 D-{nxt['days']}" if nxt["days"] else "일정 D-day", "tone": "flat",
                             "basis": f"카드 일정: {nxt['event']} {nxt['when']}"})
    if not price and bar:                          # 알림 선 도달 (2026-12-31) — 알림(verdict)은 안 바꾸고 따로
        tc = plan_touch(conn, code, bar["date"], pl)
        if tc:
            out["touch"] = tc
    return out


# daily_start 프롬프트 뒤에 붙는 고정 지시 (사람이 고치는 프롬프트가 아님 — 예전 본문이어도 판정 방식이 맞게)
GUIDE = f"""# 판정·저장 칸 (TRP 고정 지시 — 위 프롬프트와 다르면 이것을 따른다)
- 화면 알림 다섯: 재점검 > 이탈 > 돌파 > 근접 > 관망. 가격 알림(아래 1·2 이탈 · 위 1·2 돌파 · 위 1·아래 1 근접 · 관망)은 서버가
  카드 '계획' 칸의 가격선과 기준일 종가로 계산해 저장 때 붙인다('오늘 데이터'의 '계획 자리'). 너는 계산하지 않는다.
  선은 예측이 아니다(TRP 백테스트: 돌파 뒤 5일은 오히려 약했고 위 선 근처에선 막히는 쪽이 조금 많았음) — '돌파했으니 더 간다'고 쓰지 않는다.
- '계획 자리'에 '◆ 알림 선 도달'이 있으면 그 선이 이 점검의 이유다. 카드가 정한 '닿으면 볼 것'에 먼저 답한다:
  무엇 때문에 왔나(뉴스·공시·수급·업황·시장 전체) → 카드 판단(투자포인트·리스크)에 어떤 뜻인가. summary 첫머리에 그 답을 쓴다
  (예: '아래 2(41만) 도달은 시장 전체 급락 탓이고 HBM 수주 전제는 그대로입니다'). 전제가 흔들렸으면 verdict=review.
- save_daily 의 verdict 는 둘 중 하나: review(재점검 — 포기 조건·현실화 조건이 실제로 일어남,
  일정 결과가 카드 전제와 다름, 전제를 흔드는 큰 일) / normal(그 밖).
  review 면 review_effect 도 넣는다: 호재(카드 판단이 좋은 쪽으로 흔들림 — 현실화 조건이 일어남 등) / 악재(나쁜 쪽 — 포기 조건에 닿음 등).
- '계획 자리'에 '오늘 돌파·이탈한 자리'가 있으면 level_note 에 그 자리가 어떤 곳이었는지 쉬운 말로 1~2문장
  (예: '11월 4일 거래가 크게 터진 날의 시가이자 기관이 두 달간 평균 50만 원 근처에서 사 모은 자리. 그동안 여기서 두 번 막혔다').
  서버 근거(최대 거래일·매물대·평균단가·이평 등)를 풀어 쓰고, 근거에 없는 말은 지어내지 않는다. 앞으로 어떻게 된다는 예측은 쓰지 않는다. 넘은 자리가 없으면 비운다.
- chart_note(차트 풀이, 3~6문장): '오늘 데이터'의 '차트 사실'·'신호'·수급을 엮어 차트를 잘 읽는 사람이 옆에서 설명하듯 평문으로 쓴다
  (예: '11월부터 내리던 60일선이 이번 주 처음 위로 돌아섰습니다. 12월 14일 장대양봉 뒤 거래가 절반으로 줄며 몸통 위에서 쉬고 있어 숨고르기 모양입니다.
  이번 반등은 기관이 이끌었고 외국인은 아직 팔고 있습니다. 20일선 근처에서 거래가 다시 붙으며 올라서는지가 볼 자리입니다.').
  중요한 것부터, 서로 어긋나는 신호(예: 주봉은 돌아섰는데 일봉은 데드크로스)는 둘 다 쓴다. 숫자는 문장마다 한두 개만, 나열하지 않는다.
  차트 사실·신호에 없는 모양(패턴 이름 등)을 지어내지 않는다. 예측·'사라·팔라'는 쓰지 않고, 볼 자리는 조건으로만.
  TRP 백테스트에서 이런 차트 모양 대부분은 앞날 수익과 거의 상관이 없었다 — '그래서 오를 것'이 아니라 '지금 이런 모양'으로 쓴다.
- 저장 칸은 다섯: summary(한 줄) · happened(오늘 일 1~3문장) · items(오늘 일의 근거, 최대 {MAX_ITEMS}개) ·
  hits(투자포인트·리스크와 연결 — 닿은 것만, 번호 말고 이름) · next(다음에 볼 것). 예전 칸 alerts·news·card_links·conditions 는 쓰지 않는다.
- items 의 앞쪽 호재·악재 {MAX_ALERTS}개가 목록의 '소식 칩'이 된다(서버가 뽑음) — 가장 중요한 것을 앞에.
- summary 는 카드를 모르는 사람도 이해하는 완결 문장으로 '무슨 일 → 우리 판단에 어떤 뜻'만. '리스크 1'·'동인 2' 같은 번호는 쓰지 말고 이름으로. 가격 위치(관심까지 몇 %)·다음 일정은 서버 줄이 따로 보여 주므로 쓰지 않는다.
"""


# 장부가 없는 종목(대개 신호로 들어온 대기 종목) — daily_start 가 GUIDE 뒤에 더 붙인다 (2026-12-18)
NO_LEDGER_GUIDE = """# 장부 없는 종목 점검 (TRP 고정 지시 — 이 종목은 장부·카드가 없다)
- 대조할 카드가 없으니 hits(투자포인트·리스크와 연결)는 빈 목록으로 둔다. 빈 칸을 억지로 채우지 않는다.
- 대신 리서치한 만큼 충분히 쓴다(짧게 끝내지 않는다):
  · 이 종목이 왜 점검에 들어왔나 — 신호(reason)가 있으면 그 신호가 왜 났는지(공시·리포트·거래·수급 중 무엇이 움직였나)
  · 새 공시는 원문(DART)에서 규모·조건·상대방을, 새 리포트는 목표가·의견 변화와 근거를
  · 종목명과 사업(주력 제품·고객·업종) 이름으로 찾은 뉴스, 업황·섹터 흐름
  happened 에 사실을 3~6문장으로, 무엇이 확인됐고 무엇이 확인 안 됐는지 구분해서. 근거는 items 에(part 는 '카드 밖' 또는 '섹터').
- verdict: 관심으로 올려 스터디할 만한 큰 일(대형 수주·실적 서프라이즈·인수합병·증자·경영권 변화 등)이면 review(재점검), 그 밖은 normal.
  review 면 summary 에 왜 볼 만한지를 쓰고, review_effect 에 그 일이 이 종목에 호재인지 악재인지.
- next 에 다음에 확인할 것(일정·공시 후속·수치)을 쓴다.
- '장부 없음' 표시는 서버가 붙이므로 summary 에 쓰지 않는다.
"""


def plan_text(pp: dict | None) -> str:
    if pp is None:
        return "\n## 계획 자리: 카드 없음 — 알림은 관망·재점검만"
    return "\n".join([
        "\n## 계획 자리 (서버 알림 — 카드 '계획' 칸의 가격선과 기준일 종가. 저장할 때 자동으로 붙음, AI 가 바꾸지 않음)",
        f"- 가격 알림: {pp.get('label') or VERDICTS[pp['verdict']]} — {pp['line']}" + (f" (종가 {pp['close']:,}, {pp['base_date']})" if pp.get("close") else ""),
        *(f"- 신호: {x['label']} — {x['basis']}" for x in pp["chips"]),
        *(f"- 오늘 {x['kind']}한 자리: {x['role']} {x['lo']:,}~{x['hi']:,}원 — 서버 근거: {x['why'] or '없음'} "
          f"→ save_daily 의 level_note 에 이 자리가 어떤 곳이었는지 쉬운 말로 1~2문장" for x in pp.get("crossed") or []),
        *([f"- 선 다시 맞춤: 오늘 선을 넘어 서버가 카드 선을 지금 가격으로 다시 골랐다 — 카드의 지금 선 {pp['new_line']} (넘은 선은 '이전 선')"]
          if pp.get("new_line") else []),
        *(f"- ◆ 알림 선 도달: {t['role']} {t['lo']:,}~{t['hi']:,}원에 {t['dir'] + ' ' if t['dir'] else ''}닿음 "
          f"(고가 {round(t['high']):,} · 저가 {round(t['low']):,} · 종가 {round(t['close']):,}) — 카드가 정한 '닿으면 볼 것': {t['watch'] or '판단 다시 보기'}"
          f"{' / 선 이유: ' + t['reason'] if t['reason'] else ''} → summary·happened 에서 이 물음에 먼저 답한다"
          for t in pp.get("touch") or []),
        f"- {pp['next']}" if pp["next"] else "- 다가오는 카드 일정 없음",
        f"- 기준: {pp['rule']}"])


def data_text(conn, code: str, base: str | None) -> str:
    """기준일까지 최근 10거래일 주가·거래대금·수급·공매도 + 지난 점검 이후 리포트·공시 + 카드 일정."""
    base = base or base_date(conn)
    if not base:
        return "기준일 없음 (일봉 확정 기록 없음)"
    out = [f"기준일: {_d(base)} (마지막 확정 거래일) — TRP DB, 매일 저녁 수집. 금액 단위는 줄마다 표시"]
    tags = position_tags(conn, code, base)
    if tags:
        out += ["\n## 자리 (서버 판정 — 저장할 때 자동으로 붙음, 다시 쓰지 말 것)"]
        out += [f"- {t['key']}: {t['label']} — {t['basis']} (기준: {t['rule']})" for t in tags]
    pp_ = plan_position(conn, code, base)
    out.append(plan_text(pp_))
    try:
        from .actions import actions_text, evaluate
        out.append(actions_text(evaluate(conn, code, base, pp_)))
    except Exception:                                 # noqa: BLE001
        pass
    try:                                              # 차트 사실 (2026-12-26) → AI 가 chart_note 로 풀어 씀
        from .chart_read import facts, facts_text
        out.append(facts_text(facts(conn, code, base)))
    except Exception:                                 # noqa: BLE001
        pass
    from .signals import signal_text
    sig = signal_text(conn, code, base)
    if sig:
        out.append(sig)
    bars = conn.execute("SELECT date, close, trade_value, is_final FROM daily_bars WHERE code=? AND date<=? "
                        "ORDER BY date DESC LIMIT 31", (code, base)).fetchall()
    if not bars:
        out.append("\n## 주가: 일봉 없음 (수집 전)")
    else:
        if bars[0]["date"] != base:
            out.append(f"\n※ 이 종목은 기준일 일봉이 없음 — 마지막 {_d(bars[0]['date'])} (거래정지 또는 수집 누락)")
        tv20 = [b["trade_value"] or 0 for b in bars[1:21]]
        avg20 = sum(tv20) / len(tv20) if tv20 else 0
        out += ["\n## 주가·거래대금 (최근 10거래일, 새 날짜가 위)",
                f"20일 평균 거래대금(기준일 전 20일) {_eok(avg20)}",
                "날짜 | 종가 | 등락 | 거래대금 | 20일 평균 대비"]
        for i, b in enumerate(bars[:10]):
            prev = bars[i + 1]["close"] if i + 1 < len(bars) else None
            pct = f"{(b['close'] / prev - 1) * 100:+.1f}%" if prev else "-"
            ratio = f"{(b['trade_value'] or 0) / avg20:.1f}배" if avg20 else "-"
            out.append(f"{_d(b['date'])} | {b['close']:,} | {pct} | {_eok(b['trade_value'])} | {ratio}"
                       + ("" if b["is_final"] else " (잠정)"))
    fl = conn.execute("SELECT date, foreign_, institution, individual, pension, etc_corp FROM investor_flows "
                      "WHERE code=? AND date<=? ORDER BY date DESC LIMIT 10", (code, base)).fetchall()
    if fl:
        out += ["\n## 투자자별 순매수 (최근 10거래일, 백만원)", "날짜 | 외국인 | 기관 | 개인 | 연기금 | 기타법인"]
        out += [f"{_d(r['date'])} | {r['foreign_'] or 0:+,} | {r['institution'] or 0:+,} | {r['individual'] or 0:+,}"
                f" | {r['pension'] or 0:+,} | {r['etc_corp'] or 0:+,}" for r in fl]
        for key, label in (("institution", "기관"), ("foreign_", "외국인")):
            n, sign = 0, 0
            for r in fl:
                v = r[key] or 0
                s = (v > 0) - (v < 0)
                if s == 0 or (sign and s != sign):
                    break
                sign, n = s, n + 1
            if n >= 3:
                out.append(f"- {label} {n}거래일 연속 순{'매수' if sign > 0 else '매도'}")
    else:
        out.append("\n## 투자자별 순매수: 수집분 없음")
    sh = conn.execute("SELECT date, short_weight, short_value FROM short_selling WHERE code=? AND date<=? "
                      "ORDER BY date DESC LIMIT 20", (code, base)).fetchall()
    if sh:
        w = [r["short_weight"] for r in sh if r["short_weight"] is not None]
        avg = f" · 20일 평균 비중 {sum(w) / len(w):.1f}%" if w else ""
        out += [f"\n## 공매도 (최근 5거래일{avg})", "날짜 | 거래 대비 비중 | 공매도 거래대금"]
        out += [f"{_d(r['date'])} | " + (f"{r['short_weight']:.1f}%" if r['short_weight'] is not None else "-")
                + f" | {_eok(r['short_value'])}" for r in sh[:5]]
    else:
        out.append("\n## 공매도: 수집분 없음")
    prev = conn.execute("SELECT MAX(base_date) d FROM daily_checks WHERE code=? AND base_date<?",
                        (code, base)).fetchone()["d"]
    since = prev or (datetime.strptime(base, "%Y%m%d") - timedelta(days=7)).strftime("%Y%m%d")
    label = f"지난 점검({_d(prev)}) 이후" if prev else f"최근 7일({_d(since)} 이후)"
    reps = conn.execute("SELECT date, broker, opinion, target_price, title, summary FROM reports "
                        "WHERE code=? AND date>? ORDER BY date DESC LIMIT 10", (code, since)).fetchall()
    out.append(f"\n## 새 리포트 — {label} {len(reps)}건")
    for r in reps:
        tp = f" 목표가 {r['target_price']:,}원" if r["target_price"] else ""
        before = conn.execute("SELECT target_price, opinion FROM reports WHERE code=? AND broker=? AND date<? "
                              "AND target_price IS NOT NULL ORDER BY date DESC LIMIT 1",
                              (code, r["broker"], r["date"])).fetchone()
        chg = ""
        if before and r["target_price"] and before["target_price"] != r["target_price"]:
            chg = f" (직전 {before['target_price']:,}원에서 변경)"
        out.append(f"- {_d(r['date'])} {r['broker']} {r['opinion'] or ''}{tp}{chg} — {r['title']}")
        for line in (r["summary"] or "").splitlines()[:3]:
            if line.strip():
                out.append(f"  - {line.strip()}")
    discs = conn.execute("SELECT rcept_no, rcept_dt, title, submitter FROM disclosures WHERE code=? AND rcept_dt>? "
                         "ORDER BY rcept_dt DESC LIMIT 15", (code, since)).fetchall()
    out.append(f"\n## 새 공시 — {label} {len(discs)}건")
    out += [f"- {_d(r['rcept_dt'])} {r['title']} ({r['submitter'] or ''}) "
            f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r['rcept_no']}" for r in discs]
    card = _card(conn, code)
    if card and card["checks"]:
        try:
            evs = json.loads(card["checks"])
        except ValueError:
            evs = []
        lo = (datetime.strptime(base, "%Y%m%d") - timedelta(days=7)).strftime("%Y-%m-%d")
        hi = (datetime.strptime(base, "%Y%m%d") + timedelta(days=14)).strftime("%Y-%m-%d")
        near = [e for e in evs if e.get("key") and lo <= e["key"] <= hi]
        out.append(f"\n## 카드 일정 중 기준일 앞뒤(-7일 ~ +14일) {len(near)}건")
        out += [f"- {e['date']} {e['what']}" for e in near]
    return "\n".join(out)


def history_text(conn, code: str, base: str | None, n: int = 7) -> str:
    rows = conn.execute("SELECT base_date, verdict, summary, data FROM daily_checks WHERE code=? AND base_date<? "
                        "ORDER BY base_date DESC LIMIT ?", (code, base or "99999999", n)).fetchall()
    if not rows:
        return "점검 기록 없음 (첫 점검)"
    out = []
    for r in rows:
        nxt = ""
        try:
            nxt = json.loads(r["data"]).get("next") or ""
        except ValueError:
            pass
        out.append(f"- {_d(r['base_date'])} [{vlabel(r['verdict'])}] {r['summary'] or ''}"
                   + (f" / 다음에 볼 것: {nxt}" if nxt else ""))
    return "\n".join(out)


# ==================== 저장 (MCP save_daily) ====================

def _obj(props: dict, required: list[str], enums: dict | None = None) -> dict:
    p = {k: {"type": "string", "description": v} for k, v in props.items()}
    for k, e in (enums or {}).items():
        p[k]["enum"] = list(e)
    return {"type": "object", "properties": p, "required": required}


# ---- 5칸 (2026-12-19 정리): 한 줄 · 가격 자리(서버) · 오늘 일(happened + items) · 투자포인트·리스크와 연결(hits) · 다음에 볼 것 ----
# 예전 칸(alerts·news·card_links·conditions)은 예전 기록 읽기용. alerts(소식 칩)는 서버가 items 에서 뽑아 계속 저장한다
# (목록·아침 판·텔레그램이 씀).
KINDS = ("공시", "리포트", "뉴스", "수급", "섹터", "주가")
ITEM_EFFECTS = ("호재", "악재", "중립")
_ITEM = {"effect": "호재 / 악재 / 중립 — 이 종목에 좋은 쪽 / 나쁜 쪽 / 사실만",
         "kind": "공시 / 리포트 / 뉴스 / 수급 / 섹터 / 주가 중 하나",
         "text": "무슨 일인지 한 구절 (40자 안팎) — 예: '경쟁사 북미 공장 1년 지연'",
         "part": "어느 투자포인트·리스크와 닿나 — 번호 말고 이름으로 (예: '리스크: 환율 하락', '투자포인트: 美 변압기 수주', '섹터 악재', '일정', '카드 밖')",
         "source": "출처 (매체·증권사·공시명)", "date": "날짜 YYYY-MM-DD", "url": "주소 (있으면)"}
_HIT = {"part": "'투자포인트: <이름>' 또는 '리스크: <이름>' — 번호 말고 카드 항목 이름, 조건이면 그 문구도 짧게 (예: '리스크: 환율 하락 · 1,350원 아래 한 달')",
        "effect": "호재 / 악재 — 카드 판단에 좋은 쪽 / 나쁜 쪽",
        "note": "오늘 일이 그 칸에 어떻게 닿았나 한 문장 ('닿음'인지 '가까워짐'인지)"}
# 예전 칸 (읽기·예전 프롬프트 받기용)
_NEWS = {"title": "기사 제목", "source": "매체", "date": "날짜 YYYY-MM-DD", "url": "주소", "note": "한 줄"}
_LINK = {"part": "카드 칸", "effect": "호재 / 악재 / 무관", "note": "한 문장"}
_ALERT = {"effect": "호재 / 악재", "text": "짧게", "part": "카드 칸", "kind": "종류"}
_COND = {"cond": "조건", "status": "호재 / 악재 / 무관", "note": "한 문장"}

CHECK_SCHEMA = {
    "type": "object",
    "description": "매일 점검 결과 5칸 (프롬프트 '매일 점검' 단계대로): 한 줄 · 오늘 일(happened + items) · 투자포인트·리스크와 연결(hits) · 다음에 볼 것 + AI 판정. "
                   "가격 자리·흐름·소식 칩은 서버가 붙인다",
    "properties": {
        "verdict": {"type": "string", "enum": list(AI_VERDICTS),
                    "description": "AI 판정은 둘 중 하나: review = 재점검, 카드를 다시 봐야 함(포기 조건에 닿음·일정 결과나 큰 뉴스로 전제가 흔들림), "
                                   "normal = 그 밖. 가격 알림(이탈·돌파·근접·관망)은 서버가 카드 계획으로 계산해 붙인다."},
        "review_effect": {"type": "string", "enum": ["호재", "악재"],
                          "description": "verdict=review 일 때만(필수): 카드 판단이 좋은 쪽으로 흔들렸나(호재) 나쁜 쪽으로 흔들렸나(악재). 화면에 재점검 옆 배지로"},
        "summary": {"type": "string",
                    "description": f"한 줄 — 카드를 모르는 사람도 이해하게: 오늘 무슨 일 → 우리 판단에 어떤 뜻 (최대 {MAX_SUMMARY}자 완결 문장, "
                                   "'리스크 1' 같은 카드 번호·줄임말 금지 — 이름으로, 숫자 나열 금지)"},
        "happened": {"type": "string",
                     "description": "오늘 일 — 사실 1~3문장. 숫자는 꼭 필요한 것 한두 개만, 나열 금지 (조용한 날은 '평소 범위 안')"},
        "items": {"type": "array", "maxItems": MAX_ITEMS,
                  "description": f"오늘 일의 근거 — 공시·리포트·뉴스·수급·섹터 소식, 중요한 것부터 최대 {MAX_ITEMS}개 (같은 내용 기사는 하나로). "
                                 "앞의 호재·악재 2개가 목록의 소식 칩이 된다. 조용한 날은 빈 목록",
                  "items": _obj(_ITEM, ["effect", "kind", "text"], {"effect": ITEM_EFFECTS})},
        "hits": {"type": "array",
                 "description": "투자포인트·리스크와 연결 — 오늘 일이 닿은 카드 항목만 (투자포인트·리스크·포기 조건·현실화 조건·섹터·일정). "
                                "닿지 않은 칸은 쓰지 않는다. 카드가 없으면 빈 목록",
                 "items": _obj(_HIT, ["part", "effect", "note"], {"effect": ("호재", "악재")})},
        "next": {"type": "string", "description": "다음에 볼 것 한 줄 (무엇을 언제)"},
        "level_note": {"type": "string",
                       "description": "오늘 돌파·이탈한 계획 선이 있을 때만: 그 자리가 어떤 곳이었는지 쉬운 말 1~2문장 (서버 근거를 풀어서, 예측 없이)"},
        "chart_note": {"type": "string",
                       "description": "차트 풀이 3~6문장 — '오늘 데이터'의 차트 사실·신호·수급을 엮어 차트를 읽어 주듯 평문으로. 사실에 없는 말·예측·매수매도 권유 금지, "
                                      "볼 자리는 '~에서 올라서는지가 볼 자리'처럼 조건으로"},
    },
    "required": ["verdict", "summary", "happened"],
}


def _s(v) -> str:
    s = re.sub(r"[ \t]+", " ", str(v if v is not None else "")).strip()
    if len(s) > MAX_TEXT:
        raise ValueError(f"칸 내용이 너무 깁니다 ({MAX_TEXT}자 이하): {s[:30]}…")
    return s


def _rows(v, keys: dict, need: list[str], label: str, enums: dict | None = None) -> list[dict]:
    if v in (None, ""):
        return []
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            raise ValueError(f"{label}: 목록 형식이 아닙니다")
    if not isinstance(v, list):
        raise ValueError(f"{label}: 목록 형식이 아닙니다")
    out = []
    for x in v[:20]:
        if not isinstance(x, dict):
            raise ValueError(f"{label}: 항목마다 칸 이름이 있는 객체여야 합니다")
        r = {k: _s(x.get(k)) for k in keys}
        if not any(r.values()):
            continue
        miss = [k for k in need if not r[k]]
        if miss:
            raise ValueError(f"{label}: {', '.join(miss)} 칸이 비어 있습니다")
        for k, allowed in (enums or {}).items():
            if r[k] and r[k] not in allowed:
                raise ValueError(f"{label}: {k} 는 {' / '.join(allowed)} 중 하나 (지금 '{r[k]}')")
        out.append(r)
    return out


def normalize(check) -> dict:
    if isinstance(check, str):
        try:
            check = json.loads(check)
        except ValueError:
            raise ValueError("check 는 칸별 객체여야 합니다")
    if not isinstance(check, dict):
        raise ValueError("check 는 칸별 객체여야 합니다")
    v = _s(check.get("verdict")).lower()
    # 예전 프롬프트가 none·info·watch·hit 을 보내도 받는다: hit(조건 발생)·review → review, 나머지 → normal
    v = {"hit": "review", "none": "normal", "info": "normal", "watch": "normal"}.get(v, v)
    if v not in AI_VERDICTS:
        raise ValueError(f"verdict 는 {' / '.join(AI_VERDICTS)} 중 하나 (지금 '{v}')")
    items = _rows(check.get("items"), _ITEM, ["effect", "kind", "text"], "items", {"effect": ITEM_EFFECTS})
    hits = _rows(check.get("hits"), _HIT, ["part", "effect", "note"], "hits", {"effect": ("호재", "악재")})
    # 예전 프롬프트(alerts·news·card_links·conditions)로 온 것도 새 칸으로 받아 준다
    if not items:
        items = [{"effect": a["effect"], "kind": a["kind"] or "뉴스", "text": a["text"], "part": a["part"],
                  "source": "", "date": "", "url": ""}
                 for a in _rows(check.get("alerts"), _ALERT, ["effect", "text"], "alerts", {"effect": ("호재", "악재")})]
        items += [{"effect": "중립", "kind": "뉴스", "text": n["title"], "part": "", "source": n["source"],
                   "date": n["date"], "url": n["url"]} for n in _rows(check.get("news"), _NEWS, ["title"], "news")]
    if not hits:
        hits = [{"part": x["part"], "effect": x["effect"], "note": x["note"]}
                for x in _rows(check.get("card_links"), _LINK, ["part", "effect"], "card_links", {"effect": EFFECTS})
                if x["effect"] != "무관"]
        hits += [{"part": x["cond"], "effect": x["status"], "note": x["note"]}
                 for x in _rows(check.get("conditions"), _COND, ["cond", "status"], "conditions", {"status": STATUSES})
                 if x["status"] != "무관"]
    if len(items) > MAX_ITEMS:
        raise ValueError(f"items(오늘 일 근거)는 최대 {MAX_ITEMS}개 — 중요한 것만, 같은 내용은 하나로")
    # 소식 칩 = 근거 중 호재·악재 앞 2개 (서버가 뽑음 — 목록·아침 판·텔레그램)
    alerts = [{"effect": x["effect"], "text": x["text"], "part": x["part"], "kind": x["kind"]}
              for x in items if x["effect"] in ("호재", "악재")][:MAX_ALERTS]
    d = {"verdict": v, "summary": _s(check.get("summary")), "happened": _s(check.get("happened")),
         "items": items, "hits": hits, "alerts": alerts, "next": _s(check.get("next")),
         "level_note": _s(check.get("level_note"))[:400], "chart_note": _s(check.get("chart_note"))[:900]}
    if v == "review":
        ef = _s(check.get("review_effect"))
        if ef not in ("호재", "악재"):
            raise ValueError("verdict=review 면 review_effect(호재 또는 악재 — 카드 판단이 어느 쪽으로 흔들렸나)를 넣으세요")
        d["review_effect"] = ef
    if not d["summary"]:
        raise ValueError("summary(한 줄)가 비어 있습니다")
    if len(d["summary"]) > MAX_SUMMARY:
        raise ValueError(f"summary(한 줄)는 {MAX_SUMMARY}자 이하로 (지금 {len(d['summary'])}자). 숫자를 빼고 뜻만 짧게.")
    if not d["happened"]:
        raise ValueError("happened(무슨 일이 있었나)가 비어 있습니다")
    return d


def unknown_keys(check) -> list[str]:
    if isinstance(check, str):
        try:
            check = json.loads(check)
        except ValueError:
            return []
    if not isinstance(check, dict):
        return []
    out = [k for k in check if k not in CHECK_SCHEMA["properties"]]
    for name, keys in (("items", _ITEM), ("hits", _HIT)):
        for x in check.get(name) or []:
            if isinstance(x, dict):
                out += [f"{name}.{k}" for k in x if k not in keys]
    return sorted(set(out))


def to_markdown(d: dict, name: str, base: str) -> str:
    pp = d.get("plan_pos") or {}
    L = [f"## 매일 점검 {name} — {_d(base)} [{_label(d)}]", "", f"**한 줄** {d['summary']}", ""]
    if pp.get("line") or pp.get("next"):
        L += ["**가격 자리** " + " · ".join(x for x in (pp.get("line"), pp.get("next")) if x)
              + "".join(f" [{c['label']}]" for c in pp.get("chips") or []), ""]
    L += [f"**오늘 일** {d['happened']}"]
    if d.get("chart_note"):
        L += [f"**차트 풀이** {d['chart_note']}"]
    L += [f"- [{x['effect']}·{x['kind']}] {x['text']}" + (f" ({x['part']})" if x["part"] else "")
          + (f" — {' '.join(y for y in (x['source'], x['date']) if y)}" if x["source"] or x["date"] else "")
          + (f" {x['url']}" if x["url"] else "") for x in d.get("items") or []]
    if d.get("hits"):
        L += ["", "**투자포인트·리스크와 연결**"] + [f"- {x['part']} · {x['effect']}: {x['note']}" for x in d["hits"]]
    if d.get("pos"):
        L += ["", "**흐름** " + " · ".join(f"{t['key']} {t['label']}" for t in d["pos"])]
    if d["next"]:
        L += ["", f"**다음에 볼 것** {d['next']}"]
    return "\n".join(L)


def save(code: str, base: str, check, user: str | None, reason: str = "") -> dict:
    return _store(code, _ymd(base), normalize(check), user, reason, unknown_keys(check))


def _store(code: str, base: str, d: dict, user: str | None, reason: str, ignored: list) -> dict:
    """정리된 점검(d)에 서버 칸(흐름·가격 자리·장부 없음·최종 판정)을 붙여 저장. save(AI)·save_quiet(조용한 날) 공용."""
    conn = db.connect()
    try:
        s = conn.execute("SELECT code, name FROM stocks WHERE code=?", (code,)).fetchone()
        if not s:
            raise ValueError(f"종목 없음: {code}")
        d["pos"] = position_tags(conn, code, base)     # 자리 = 서버가 정한 기준으로 계산 (AI 가 쓰지 않음)
        pp = plan_position(conn, code, base)          # 계획 자리 = 카드 계획 + 종가 (3단계)
        from .study import stock_ledger
        d["no_ledger"] = stock_ledger(conn, code) is None
        d["plan_pos"] = pp
        try:                                          # 신호 칸 (2026-12-25): 칩 + 자세한 설명 + 수급 현황 — 그날 것으로 저장
            from .signals import daily_signals
            d["signals"] = daily_signals(conn, code, base, (pp or {}).get("chips"))
        except Exception:                             # noqa: BLE001 — 신호 계산이 실패해도 점검 저장은 그대로
            d["signals"] = None
        try:                                          # 차트 사실 (2026-12-26): 차트 풀이 재료, 조용한 날은 화면이 이것만 보여 줌
            from .chart_read import facts
            d["chart_facts"] = facts(conn, code, base)
        except Exception:                             # noqa: BLE001
            d["chart_facts"] = []
        try:                                          # 행동 규칙 (2026-12-25): 맞는 규칙 → 알림 아래 '⚑ …'
            from .actions import evaluate
            d["actions"] = evaluate(conn, code, base, pp)
        except Exception:                             # noqa: BLE001
            d["actions"] = []
        d["ai_verdict"] = d.pop("verdict")
        price_v = pp["verdict"] if pp else "wait"
        d["final"] = "review" if d["ai_verdict"] == "review" else price_v
        d["verdict"] = d["final"]
        card = _card(conn, code)
        raw = to_markdown(d, s["name"], base)
        conn.execute(
            "INSERT INTO daily_checks(code, base_date, verdict, summary, data, raw, card_id, reason, saved_by, saved_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(code, base_date) DO UPDATE SET verdict=excluded.verdict, "
            "summary=excluded.summary, data=excluded.data, raw=excluded.raw, card_id=excluded.card_id, "
            "reason=excluded.reason, saved_by=excluded.saved_by, saved_at=excluded.saved_at",
            (code, base, d["final"], d["summary"], json.dumps(d, ensure_ascii=False), raw,
             card["id"] if card else None, reason, user, _now()))
        if pp and pp.get("touch"):                    # ◆ 알림 선 기록 (2026-12-31) — 채점은 읽을 때 (touches.py)
            from . import touches
            touches.record(conn, code, base, pp["touch"], d.get("summary") or "", card["id"] if card else None)
        conn.commit()
        out = {"verdict": _label(d), "base_date": _d(base),
                "price_line": (pp or {}).get("line"), "next": (pp or {}).get("next"),
                "saved_fields": {"오늘 일 근거": len(d["items"]), "투자포인트·리스크와 연결": len(d["hits"]),
                                 "소식 칩(서버가 근거에서 뽑음)": len(d["alerts"]), "흐름(서버 계산)": len(d["pos"]),
                                 "다음에 볼 것": bool(d["next"])},
                "ignored": ignored}
    finally:
        conn.close()
    # 뚫린 선은 그날 점검 뒤 바로 다시 맞춤 (2026-12-25 — 다음 날부터 새 위 1·아래 1 기준). 실패해도 점검 저장은 그대로
    if pp and pp.get("verdict") in ("care", "brk"):
        try:
            from . import plan as plan_mod
            r = plan_mod.apply_realign(code, "매일 점검", crossed_only=True)
            if r.get("changed"):
                out["lines_realigned"] = r["why"]
        except Exception as e:                      # noqa: BLE001
            out["lines_realign_error"] = str(e)[:200]
    return out


def _label(d: dict) -> str:
    """화면 알림 이름: 재점검이 아니면 서버 가격 알림의 선 이름까지('아래 1 이탈')."""
    pp = d.get("plan_pos") or {}
    v = vcode(d.get("final") or d.get("verdict"))
    return pp.get("label") if pp.get("label") and pp.get("verdict") == v else VERDICTS.get(v, v)


# ==================== 조용한 날 (2026-12-19) — AI 없이 서버가 저장 ====================
# 모두 만족하면 그날은 '조용한 날': 가격 판정 관망 + 저항 돌파·과열 칩 없음 · 하루 등락 ±QUIET_MOVE% 안 ·
# 거래대금 < 20일 평균 × QUIET_VALUE · 기준일 신호 사건 없음(거래·신고가·수급·공시·리포트, signals.events) ·
# 지난 점검 뒤 이 종목 공시·리포트 없음 · 직전 점검이 재점검 아님 · 조용한 날이 QUIET_MAX_RUN 일 연속이 아님(그다음 날은 AI 가 뉴스까지).
# 날짜가 정해진 카드 일정 D-3 안이면 가격 판정이 근접이라 자연히 빠진다. 뉴스는 서버가 모으지 않으므로 조용한 날엔 뉴스 확인이 없다.
QUIET_MOVE = 3.0
QUIET_VALUE = 1.5
QUIET_MAX_RUN = 3


def quiet_check(conn, code: str, base: str) -> tuple[bool, list[str]]:
    """(조용한가, 근거/걸린 이유 목록)."""
    why = []
    pp = plan_position(conn, code, base) or {"verdict": "wait", "chips": []}
    if pp.get("touch"):
        return False, ["알림 선 도달 " + ", ".join(touch_label(t) for t in pp["touch"])]
    if pp["verdict"] != "wait":
        return False, [f"가격 알림 {pp.get('label') or VERDICTS.get(pp['verdict'])}"]
    if pp.get("chips"):
        return False, ["신호 " + ", ".join(c["label"] for c in pp["chips"])]
    try:
        from .actions import evaluate
        acts = evaluate(conn, code, base, pp)
    except Exception:                                 # noqa: BLE001
        acts = []
    if acts:
        return False, ["행동 규칙 " + ", ".join(a["name"] for a in acts)]
    bars = conn.execute("SELECT date, close, trade_value FROM daily_bars WHERE code=? AND date<=? AND is_final=1 "
                        "ORDER BY date DESC LIMIT 21", (code, base)).fetchall()
    if len(bars) < 2 or bars[0]["date"] != base:
        return False, ["기준일 일봉 없음"]
    mv = (bars[0]["close"] / bars[1]["close"] - 1) * 100 if bars[1]["close"] else 0
    if abs(mv) >= QUIET_MOVE:
        return False, [f"하루 등락 {mv:+.1f}%"]
    vals = [b["trade_value"] for b in bars[1:] if b["trade_value"]]
    avg = sum(vals) / len(vals) if vals else 0
    k = bars[0]["trade_value"] / avg if avg else 0
    if avg and k >= QUIET_VALUE:
        return False, [f"거래대금 20일 평균의 {k:.1f}배"]
    from .signals import events as sig_events
    ev = [e for e in sig_events(conn, code, base) if e["date"] == base and not e["key"].startswith("stage")]
    if ev:
        return False, ["신호 " + ", ".join(e["chip"] for e in ev)]
    last = conn.execute("SELECT base_date, verdict, data FROM daily_checks WHERE code=? AND base_date<? "
                        "ORDER BY base_date DESC LIMIT ?", (code, base, QUIET_MAX_RUN)).fetchall()
    since = last[0]["base_date"] if last else conn.execute(
        "SELECT MIN(date) FROM (SELECT date FROM daily_bars WHERE code=? AND date<=? ORDER BY date DESC LIMIT 2)",
        (code, base)).fetchone()[0]
    n_disc = conn.execute("SELECT COUNT(*) FROM disclosures WHERE code=? AND rcept_dt>? AND rcept_dt<=?",
                          (code, since, base)).fetchone()[0]
    if n_disc:
        return False, [f"새 공시 {n_disc}건"]
    n_rep = conn.execute("SELECT COUNT(*) FROM reports WHERE code=? AND date>? AND date<=?", (code, since, base)).fetchone()[0]
    if n_rep:
        return False, [f"새 리포트 {n_rep}건"]
    if last and vcode(last[0]["verdict"]) == "review":
        return False, ["직전 점검 재점검"]
    run = 0
    for r in last:
        try:
            q = (json.loads(r["data"] or "{}") or {}).get("quiet")
        except ValueError:
            q = False
        if not q:
            break
        run += 1
    if run >= QUIET_MAX_RUN:
        return False, [f"조용한 날 {run}일 연속 — 오늘은 AI 가 뉴스까지 확인"]
    why = [f"하루 등락 {mv:+.1f}%", f"거래대금 평균의 {k:.1f}배" if avg else "거래대금 평균 없음",
           "공시·리포트·신호 없음", "가격 알림 관망"]
    return True, why


def save_quiet(code: str, base: str, why: list[str], reason: str) -> dict:
    d = {"verdict": "normal", "summary": "조용한 날 — 공시·리포트·신호 없고 주가·거래도 평소 범위",
         "happened": "평소 범위 안. 서버가 조용한 날로 판단해 AI 점검(뉴스 검색)을 건너뜀 — " + " · ".join(why) + ".",
         "items": [], "hits": [], "alerts": [], "next": "", "quiet": True}
    return _store(code, base, d, "자동(조용한 날)", reason, [])


def auto_quiet() -> list[dict]:
    """daily_list 가 부름: 오늘 대상 중 아직 점검 안 했고 새 일봉이 있는 종목 가운데 조용한 날을 서버가 바로 저장."""
    conn = db.connect(readonly=True)
    try:
        t = targets(conn)
        base = base_date(conn)
        todo = []
        for x in t["targets"]:
            if x["checked"] or not x["new_data"] or not base:
                continue
            ok, why = quiet_check(conn, x["code"], base)
            if ok:
                todo.append((x, why))
    finally:
        conn.close()
    out = []
    for x, why in todo:
        save_quiet(x["code"], base, why, x["reason"])
        out.append({"stock": x["stock"], "why": why})
    return out


# ==================== 화면 API ====================

def _row(r) -> dict:
    d = dict(r)
    try:
        d["data"] = json.loads(d.get("data") or "{}")
    except ValueError:
        d["data"] = {}
    d["verdict"] = vcode(d["verdict"])                 # 예전 판정은 새 이름으로 읽는다
    d["verdict_label"] = _label({**d["data"], "final": d["verdict"]})
    d["verdict_effect"] = d["data"].get("review_effect") if d["verdict"] == "review" else None   # 재점검 옆 배지 (호재·악재)
    d["base_date"] = _d(d["base_date"])
    return d


@router.get("/api/daily-checks")
def list_checks(date_: str | None = Query(None, alias="date")):
    """오늘 점검(종목분석 첫 화면): 가장 최근 기준일(또는 ?date_=)의 점검, 판정 무거운 순."""
    conn = db.connect(readonly=True)
    try:
        if date_:
            try:
                b = _ymd(date_)
            except ValueError as e:
                raise HTTPException(400, str(e))
        else:
            r = conn.execute("SELECT MAX(base_date) d FROM daily_checks").fetchone()
            b = r["d"] if r else None
        if not b:
            return {"base_date": None, "items": [], "dates": []}
        rows = conn.execute("SELECT c.id, c.code, s.name, c.base_date, c.verdict, c.summary, c.data, c.reason, "
                            "c.saved_at FROM daily_checks c JOIN stocks s ON s.code=c.code WHERE c.base_date=?",
                            (b,)).fetchall()
        items = sorted((_row(r) for r in rows), key=lambda x: (_RANK.get(x["verdict"], 9), x.get("verdict_effect") != "악재", x["name"]))   # _row 가 새 이름으로 바꾼 뒤
        dates = [_d(r["base_date"]) for r in conn.execute(
            "SELECT DISTINCT base_date FROM daily_checks ORDER BY base_date DESC LIMIT 30")]
        return {"base_date": _d(b), "items": items, "dates": dates}
    finally:
        conn.close()


@router.get("/api/daily/rules")
def daily_rules():
    """설정 '매일 점검' 탭 설명용: 판정·칩 기준 숫자를 코드 값 그대로 (기준이 바뀌면 설명도 같이 바뀜)."""
    return {"near_pct": NEAR_PCT, "event_days": EVENT_DAYS, "max_alerts": MAX_ALERTS,
            "verdicts": VERDICTS, "board_event_days": BOARD_EVENT_DAYS, "board_event_max": BOARD_EVENT_MAX,
            "plan_rules": PLAN_RULES, "quiet_move": QUIET_MOVE, "quiet_value": QUIET_VALUE, "quiet_max_run": QUIET_MAX_RUN}


@router.get("/api/daily-checks/latest")
def latest_checks():
    """종목분석 관심·대기 목록용: 종목마다 가장 최근 점검 한 건 (code → item). base_date = 전체 최신 기준일(오늘),
    prev_base_date = 그 전 거래일(어제). 화면은 오늘 = 그대로, 어제 = 흐리게 '어제', 그 전 = 숨김 (기록은 지우지 않음)."""
    conn = db.connect(readonly=True)
    try:
        rows = conn.execute(
            "SELECT c.id, c.code, c.base_date, c.verdict, c.summary, c.data, c.reason, c.saved_at FROM daily_checks c "
            "JOIN (SELECT code, MAX(base_date) b FROM daily_checks GROUP BY code) m ON m.code=c.code AND m.b=c.base_date"
        ).fetchall()
        items = {r["code"]: _row(r) for r in rows}
        b = max((r["base_date"] for r in rows), default=None)
        # 바로 전 거래일 = 목록의 '어제' (주말·휴일 건너뜀). 그보다 오래된 점검은 목록에 안 보임
        pb = conn.execute("SELECT MAX(date) FROM trading_days WHERE date < ?", (b,)).fetchone()[0] if b else None
        return {"base_date": _d(b) if b else None, "prev_base_date": _d(pb) if pb else None, "items": items}
    finally:
        conn.close()


# ==================== 카드 상태 (관심 종목 '카드 없음' 표시) ====================

CARD_STATE = {
    "no_ledger": ("장부 없음", "장부·카드가 없음 — 종목상세 [스터디]로 장부를 만든 뒤 [카드 만들기]. 그전엔 매일 점검이 가격 판정 없이 소식만 봄"),
    "no_card": ("카드 없음", "장부는 있고 카드가 없음 — 종목상세 [카드 만들기]. 그전엔 매일 점검이 가격 알림(이탈·돌파·근접)을 못 함"),
    "no_plan": ("계획 없음", "카드에 계획 칸(가격선)이 없음 — 핵심사항 [다시 고르기]. 그전엔 가격 알림(이탈·돌파·근접)을 못 함"),
}


def card_state(conn, code: str) -> dict | None:
    """관심 종목 카드 준비 상태. 카드에 계획 가격대까지 있으면 None, 아니면 {key, label, tip}."""
    from .study import stock_ledger
    key = None
    if not stock_ledger(conn, code):
        key = "no_ledger"
    else:
        card = _card(conn, code)
        if not card:
            key = "no_card"
        else:
            try:
                d = json.loads(card["data"] or "{}") or {}
            except ValueError:
                d = {}
            if not ((d.get("plan") or {}).get("levels")):
                key = "no_plan"
    return {"key": key, "label": CARD_STATE[key][0], "tip": CARD_STATE[key][1]} if key else None


# ==================== 아침 판 (4단계) ====================

BOARD_EVENT_DAYS = 14     # 다가오는 일정: 날짜가 정해진 것 중 이 날 수 안
BOARD_EVENT_MAX = 8
BOARD_VERDICTS = ("review", "care", "brk", "near")   # '오늘 볼 종목' (관망은 빼고 숫자만)


def _board_sig(conn, code: str, base: str, d: dict) -> list[dict]:
    """아침 판 첫 줄 (2026-12-26, 위치 줄 대신): 추세 + 그날 신호 [{label, tone, when, trend}] — 저장된 신호 칸(data.signals) 그대로,
    없는 예전 기록은 그 기준일로 다시 계산."""
    sg = d.get("signals")
    if sg and sg.get("chips") is not None:
        ch = sg["chips"]
        return [{**c, "trend": i == 0 and bool(sg.get("details")) and str((sg["details"][0] or {}).get("label", "")).startswith("추세")}
                for i, c in enumerate(ch)]
    try:
        from .signals import stock_signals
        s = stock_signals(conn, code, base)
    except Exception:                                 # noqa: BLE001
        return []
    out = [{"label": c["chip"], "tone": c["tone"], "when": c.get("when"), "trend": c["key"].startswith("stage")} for c in s["chips"]]
    out += [{"label": c["label"], "tone": "mid", "when": None, "trend": False} for c in (d.get("plan_pos") or {}).get("chips") or []]
    return out


def morning(conn, today: date | None = None) -> dict:
    """초관심·관심 종목 아침 판 (체크 제외): 오늘 볼 종목(판정 무거운 순) · 어제와 판정이 바뀐 종목 · 다가오는 카드 일정(D-day 순)
    · 카드 손볼 관심 종목(card_todo).
    화면(/api/morning)과 텔레그램 아침 요약이 같이 쓴다. 저장 없이 DB(daily_checks·카드)로 계산."""
    today = today or datetime.now(KST).date()
    # 체크는 알림 선에 닿은 날만 (2026-12-31) — 점검 기록이 그날만 생김
    tiers = {r["code"]: r["tier"] for r in conn.execute("SELECT code, tier FROM stock_tier WHERE tier IN ('focus','wait','check')")}
    names = {}
    if tiers:
        q = ",".join("?" * len(tiers))
        names = {r["code"]: r["name"] for r in conn.execute(f"SELECT code, name FROM stocks WHERE code IN ({q})", list(tiers))}
    b = conn.execute("SELECT MAX(base_date) d FROM daily_checks").fetchone()["d"]
    last = conn.execute("SELECT MAX(date) d FROM trading_days WHERE date<?", (today.strftime("%Y%m%d"),)).fetchone()["d"]
    out = {"base_date": _d(b) if b else None, "prev_base_date": None, "warn": None,
           "watch": [], "waits": [], "counts": {}, "changes": [], "events": []}
    if b and last and b < last:
        out["warn"] = f"최근 거래일({_d(last)}) 점검이 없습니다 — 저녁 배치·새벽 점검 확인"
    if b and tiers:
        pb = (conn.execute("SELECT MAX(date) FROM trading_days WHERE date<?", (b,)).fetchone()[0]
              or conn.execute("SELECT MAX(base_date) FROM daily_checks WHERE base_date<?", (b,)).fetchone()[0])
        out["prev_base_date"] = _d(pb) if pb else None
        q = ",".join("?" * len(tiers))
        rows = conn.execute(f"SELECT code, base_date, verdict, summary, data FROM daily_checks "
                            f"WHERE base_date IN (?,?) AND code IN ({q})", [b, pb or b, *tiers]).fetchall()
        today_ck = {r["code"]: _row(r) for r in rows if r["base_date"] == b}
        prev_ck = {r["code"]: _row(r) for r in rows if r["base_date"] != b}
        for code, ck in today_ck.items():
            touch = (ck["data"].get("plan_pos") or {}).get("touch") or []
            if tiers[code] == "check" and not touch:
                continue
            v = ck["verdict"]
            out["counts"][v] = out["counts"].get(v, 0) + 1
            d = ck["data"]
            item = {"code": code, "name": names.get(code, code), "tier": tiers[code], "verdict": v,
                    "verdict_label": ck["verdict_label"], "verdict_effect": ck.get("verdict_effect"), "summary": ck["summary"] or "",
                    "line": (d.get("plan_pos") or {}).get("line") or "", "alerts": d.get("alerts") or [],
                    "chips": (d.get("plan_pos") or {}).get("chips") or [], "no_ledger": bool(d.get("no_ledger")),
                    "actions": d.get("actions") or [],
                    # 아침 판 줄 (2026-12-26): 호재·악재 근거 각각 최대 3개 (예전 기록은 소식 칩 alerts 로)
                    "goods": [x["text"] for x in (d.get("items") or d.get("alerts") or []) if x.get("effect") == "호재"][:3],
                    "bads": [x["text"] for x in (d.get("items") or d.get("alerts") or []) if x.get("effect") == "악재"][:3],
                    "sig": _board_sig(conn, code, b, d),
                    "touch": [{"label": touch_label(t), "watch": t.get("watch") or "", "lo": t["lo"], "hi": t["hi"]} for t in touch]}
            # 어제와 비교 (2026-12-19, 화면 '판정 바뀜' 칸 대신 줄 안 표시): prev = 전 거래일 판정이 다르면,
            # streak = 같은 판정이 이어진 점검 수(최근 기록부터, 2 이상일 때 화면 'n일째')
            p = prev_ck.get(code)
            if p and p["verdict"] != v:
                item["prev"] = {"verdict": p["verdict"], "label": p["verdict_label"],
                                "up": _RANK.get(v, 9) < _RANK.get(p["verdict"], 9)}
            n = 0
            for h in conn.execute("SELECT verdict FROM daily_checks WHERE code=? AND base_date<=? "
                                  "ORDER BY base_date DESC LIMIT 30", (code, b)):
                if vcode(h["verdict"]) != v:
                    break
                n += 1
            item["streak"] = n
            if v in BOARD_VERDICTS or item["actions"] or item["touch"]:   # 행동 규칙·알림 선 도달은 관망이어도 오늘 볼 종목
                out["watch"].append(item)
            else:
                out["waits"].append(item)          # 관망 — 화면 [전체]·[관망]에서만 (텔레그램은 watch 만)
            if p and p["verdict"] != v:
                out["changes"].append({"code": code, "name": item["name"], "tier": item["tier"],
                                       "from": p["verdict"], "from_label": p["verdict_label"],
                                       "to": v, "to_label": ck["verdict_label"],
                                       "up": _RANK.get(v, 9) < _RANK.get(p["verdict"], 9)})
        key = lambda x: (not x.get("touch"), _RANK.get(x.get("verdict", x.get("to")), 9), x.get("verdict_effect") != "악재",
                         x["tier"] != "focus", x["name"])     # 알림 선 도달이 맨 위 (2026-12-31)
        out["watch"].sort(key=key)
        out["waits"].sort(key=key)
        out["changes"].sort(key=lambda x: (_RANK.get(x["to"], 9), x["tier"] != "focus", x["name"]))
    ev = []
    for code, tier in tiers.items():
        if tier == "check":
            continue
        card = _card(conn, code)
        if not card or not card["data"]:
            continue
        try:
            evs = (json.loads(card["data"]) or {}).get("events") or []
        except ValueError:
            continue
        for e in evs:
            w = _event_when(e.get("date"), today)
            if not w or not w[2]:
                continue                     # 날짜까지 정해진 일정만 (월·분기 단위는 카드에서 봄)
            n = (w[0] - today).days
            if 0 <= n <= BOARD_EVENT_DAYS:
                ev.append({"code": code, "name": names.get(code, code), "tier": tier, "days": n, "when": w[1],
                           "date": w[0].isoformat(), "event": e.get("event") or "", "watch": e.get("watch") or ""})
    ev.sort(key=lambda x: (x["days"], x["tier"] != "focus", x["name"]))
    # 카드 손볼 관심 종목 (카드·계획이 없으면 가격 판정이 안 나옴)
    todo = []
    for code, tier in tiers.items():
        if tier == "focus":
            st = card_state(conn, code)
            if st:
                todo.append({"code": code, "name": names.get(code, code), **st})
    out["card_todo"] = sorted(todo, key=lambda x: (list(CARD_STATE).index(x["key"]), x["name"]))
    out["events_more"] = max(0, len(ev) - BOARD_EVENT_MAX)
    out["events"] = ev[:BOARD_EVENT_MAX]
    return out


# ==================== 주간 판 (2026-12-19) ====================

WEEK_DAYS = 5            # 이번 주 = 마지막 점검 기준일까지 5거래일
WEEK_EVENT_DAYS = 7      # 다음 주 일정 = 오늘부터 7일 안


def _week_index(conn, prev: str | None, end: str | None) -> dict:
    """주간 판 ① : 코스피·코스닥 한 주 등락 (sector_bench)."""
    out = {}
    if not (prev and end):
        return out
    for k in ("KOSPI", "KOSDAQ"):
        a = conn.execute("SELECT close FROM sector_bench WHERE code=? AND date<=? ORDER BY date DESC LIMIT 1", (k, prev)).fetchone()
        b = conn.execute("SELECT close FROM sector_bench WHERE code=? AND date<=? ORDER BY date DESC LIMIT 1", (k, end)).fetchone()
        if a and b and a["close"]:
            out[k] = round((b["close"] / a["close"] - 1) * 100, 2)
    return out


def _week_changes(conn, code: str, ck: list, start: str | None, end: str | None) -> dict:
    """주간 판 ② (2026-12-26): 이번 주 바뀐 것만, 묶음별 — 알림(이탈·돌파·재점검, 그날 한 줄) · 추세(전환) · 신호(강한 것) · 호재 · 악재.
    {trend, changes[{kind, title, items[{text, tone, date}]}], near_label, near_line}. 바뀐 것이 없으면 changes = [] (화면 '조용했던 종목')."""
    ch = []
    alerts, seen_v = [], set()
    for x in ck:
        v = x["verdict"]
        if v in ("care", "brk", "review") and (v, x["verdict_label"]) not in seen_v:
            seen_v.add((v, x["verdict_label"]))
            ef = x.get("verdict_effect")
            alerts.append({"date": x["base_date"], "tone": "bad" if v == "care" or ef == "악재" else "good" if v == "brk" or ef == "호재" else "mid",
                           "text": f"{x['verdict_label']}{' · ' + ef if ef else ''} — {x['summary'] or ''}".strip(" —")})
    if alerts:
        ch.append({"kind": "alert", "title": "알림", "items": alerts})
    trend = None
    try:
        from .signals import settings as sig_settings, stage, stock_signals
        cfg = sig_settings(conn)
        st = stage(conn, code, end, cfg) if end else None
        if st:
            trend = {"label": st["label"], "tone": {2: "good", 4: "bad"}.get(st["stage"], "mid")}
            c = st.get("changed")
            if c and start and c["ymd"] >= start:
                ch.append({"kind": "trend", "title": "추세", "items": [{"date": _d(c["ymd"]), "tone": trend["tone"],
                                                                     "text": f"{c['from_label']} → {st['label']}"}]})
        strong = cfg["common"]["params"].get("strong", 6)
        sg = stock_signals(conn, code, end, cfg)["chips"] if end else []
        ev = [c for c in sg if not c["key"].startswith("stage") and (c.get("rank") or 99) <= strong and (not start or c["date"] >= start)]
        if ev:
            ch.append({"kind": "signal", "title": "신호", "items": [{"date": _d(c["date"]), "tone": c["tone"], "text": c["chip"]} for c in ev[:5]]})
    except Exception:                                 # noqa: BLE001
        pass
    goods, bads = [], []
    for x in ck:
        for it in (x["data"].get("items") or x["data"].get("alerts") or []):
            t = it.get("text") or ""
            if it.get("effect") == "호재" and t not in goods:
                goods.append(t)
            elif it.get("effect") == "악재" and t not in bads:
                bads.append(t)
    if goods:
        ch.append({"kind": "good", "title": "호재", "items": [{"text": t, "tone": "mid"} for t in goods[:3]]})
    if bads:
        ch.append({"kind": "bad", "title": "악재", "items": [{"text": t, "tone": "mid"} for t in bads[:3]]})
    last = ck[-1] if ck else None
    pp = ((last or {}).get("data") or {}).get("plan_pos") or {}
    near = bool(last) and last["verdict"] == "near"
    return {"trend": trend, "changes": ch, "near_label": last["verdict_label"] if near else None,
            "near_line": pp.get("line") if near else None}


def weekly(conn, today: date | None = None) -> dict:
    """관심종목 '주간 판': 이번 주 정리(관심·대기 종목 주간 등락·판정 흐름·재점검) · 다음 주 일정 ·
    카드 주간 갱신 결과(refresh.py card_refresh_log 최근 7일, 종목마다 마지막 한 줄 + 카드 없는 관심 종목).
    저장 없이 계산. 언제든 가장 최근 것을 보여 준다(주말에도)."""
    today = today or datetime.now(KST).date()
    # 체크는 알림 선에 닿은 날만 (2026-12-31) — 점검 기록이 그날만 생김
    tiers = {r["code"]: r["tier"] for r in conn.execute("SELECT code, tier FROM stock_tier WHERE tier IN ('focus','wait','check')")}
    names = {}
    if tiers:
        q = ",".join("?" * len(tiers))
        names = {r["code"]: r["name"] for r in conn.execute(f"SELECT code, name FROM stocks WHERE code IN ({q})", list(tiers))}
    end = conn.execute("SELECT MAX(date) d FROM trading_days WHERE date<=?", (today.strftime("%Y%m%d"),)).fetchone()["d"]
    days = [r["date"] for r in conn.execute("SELECT date FROM trading_days WHERE date<=? ORDER BY date DESC LIMIT ?",
                                            (end or "99999999", WEEK_DAYS + 1))] if end else []
    days = sorted(days)
    start = days[1] if len(days) > WEEK_DAYS else (days[0] if days else None)
    prev = days[0] if len(days) > WEEK_DAYS else None
    out = {"start": _d(start) if start else None, "end": _d(end) if end else None,
           "stocks": [], "events": [], "refresh": None, "index": _week_index(conn, prev, end)}
    for code, tier in tiers.items():
        bars = {r["date"]: r["close"] for r in conn.execute(
            "SELECT date, close FROM daily_bars WHERE code=? AND date>=? AND date<=?", (code, prev or start or "0", end or "9"))} if end else {}
        c1 = bars.get(end)
        c0 = bars.get(prev) if prev else None
        chg = round((c1 / c0 - 1) * 100, 2) if c1 and c0 else None
        ck = [_row(r) for r in conn.execute(
            "SELECT code, base_date, verdict, summary, data FROM daily_checks WHERE code=? AND base_date>=? AND base_date<=? "
            "ORDER BY base_date", (code, start or "0", end or "9"))] if start else []
        flow = [{"date": x["base_date"], "verdict": x["verdict"], "label": x["verdict_label"]} for x in ck]
        out["stocks"].append({"code": code, "name": names.get(code, code), "tier": tier, "close": c1, "chg": chg,
                              "flow": flow, "reviews": sum(1 for x in ck if x["verdict"] == "review"),
                              "last": flow[-1] if flow else None,
                              **_week_changes(conn, code, ck, start, end)})
    out["stocks"].sort(key=lambda x: (x["tier"] != "focus", -(x["reviews"]), _RANK.get((x["last"] or {}).get("verdict"), 9), x["name"]))
    ev = []
    for code, tier in tiers.items():
        if tier == "check":
            continue
        card = _card(conn, code)
        if not card or not card["data"]:
            continue
        try:
            evs = (json.loads(card["data"]) or {}).get("events") or []
        except ValueError:
            continue
        for e in evs:
            w = _event_when(e.get("date"), today)
            if not w or not w[2]:
                continue
            n = (w[0] - today).days
            if 0 <= n <= WEEK_EVENT_DAYS:
                ev.append({"code": code, "name": names.get(code, code), "tier": tier, "days": n, "when": w[1],
                           "date": w[0].isoformat(), "event": e.get("event") or "", "watch": e.get("watch") or ""})
    out["events"] = sorted(ev, key=lambda x: (x["days"], x["tier"] != "focus", x["name"]))
    # 주간 갱신 결과: 최근 7일 기록, 종목마다 마지막 한 줄
    cut = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    try:
        rows = conn.execute("SELECT code, at, by, changed, note, COALESCE(alert,0) alert FROM card_refresh_log "
                            "WHERE at>=? ORDER BY at", (cut,)).fetchall()
    except Exception:
        rows = []
    last = {}
    for r in rows:
        last[r["code"]] = r
    items = [{"code": c, "name": names.get(c) or (conn.execute("SELECT name FROM stocks WHERE code=?", (c,)).fetchone() or {"name": c})["name"],
              "changed": bool(r["changed"]), "alert": bool(r["alert"]), "note": r["note"] or "", "at": r["at"]}
             for c, r in last.items()]
    items.sort(key=lambda x: (not x["alert"], not x["changed"], x["name"]))
    no_card = []
    for code, tier in tiers.items():
        if tier == "focus":
            st = card_state(conn, code)
            if st and st["key"] in ("no_ledger", "no_card"):
                no_card.append({"code": code, "name": names.get(code, code), "label": st["label"]})
    out["stocks"].sort(key=lambda x: (not x["changes"], _RANK.get((x["last"] or {}).get("verdict"), 9) if x["changes"] else 9,
                                      -abs(x["chg"] or 0), x["name"]))
    # 다음 주 볼 것: 선 근처(마지막 점검이 근접) — 사다리 대신 한 줄
    out["near"] = [{"code": x["code"], "name": x["name"], "tier": x["tier"], "label": x["near_label"], "line": x["near_line"]}
                   for x in out["stocks"] if x.get("near_label")]
    if items or no_card:
        out["refresh"] = {"at": max((x["at"] for x in items), default=None), "items": items,
                          "counts": {"changed": sum(x["changed"] for x in items), "same": sum(not x["changed"] for x in items),
                                     "alert": sum(x["alert"] for x in items)},
                          "no_card": sorted(no_card, key=lambda x: x["name"])}
    return out


@router.get("/api/stocks/{code}/card-review")
def card_review_api(code: str):
    """종목상세 카드 위 '카드 다시 볼 것' (refresh.review_items). 없으면 {}."""
    from .refresh import review_items
    conn = db.connect(readonly=True)
    try:
        return review_items(conn, code) or {}
    finally:
        conn.close()


@router.get("/api/card-review")
def card_review_list_api():
    """관심종목 화면 '카드 다시 볼 종목' 카드 (2026-12-26, 아침·주간 판과 따로): 목록 + 상태(아직 대조 전 / 마지막 주간 갱신)."""
    from .refresh import review_state
    conn = db.connect(readonly=True)
    try:
        return review_state(conn)
    finally:
        conn.close()


@router.get("/api/weekly")
def weekly_board():
    conn = db.connect(readonly=True)
    try:
        return weekly(conn)
    finally:
        conn.close()


@router.get("/api/morning")
def morning_board():
    conn = db.connect(readonly=True)
    try:
        return morning(conn)
    finally:
        conn.close()


@router.get("/api/stocks/{code}/daily-checks")
def stock_checks(code: str, limit: int = 20):
    conn = db.connect(readonly=True)
    try:
        rows = conn.execute("SELECT id, code, base_date, verdict, summary, data, reason, saved_by, saved_at "
                            "FROM daily_checks WHERE code=? ORDER BY base_date DESC LIMIT ?",
                            (code, max(1, min(limit, 100)))).fetchall()
        return {"items": [_row(r) for r in rows]}
    finally:
        conn.close()


@router.delete("/api/daily-checks/{cid}")
def delete_check(cid: int):
    conn = db.connect()
    try:
        n = conn.execute("DELETE FROM daily_checks WHERE id=?", (cid,)).rowcount
        conn.commit()
        if not n:
            raise HTTPException(404, "점검 기록 없음")
        return {"deleted": True}
    finally:
        conn.close()
