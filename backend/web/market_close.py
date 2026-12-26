"""마감 점검 (2026-12-20): '오늘 종가에 살까, 내일 시초에 팔까'를 판단하는 마감 뒤 글 — claude.ai 예약 작업 'TRP 마감 점검'(평일 15:57).

흐름: 서버 `cli market-snap`(15:50, collector/market_snap.py)이 마감 뒤 숫자(종가·수급 잠정)를 market_snaps 에 저장
     → MCP market_close_start(프롬프트 market_close.md + {장중재료}·{아침시황}·{내종목장중}·{지난점검} + 고정 지시 GUIDE)
     → AI 가 웹 검색으로 오늘 장 이유·미국 선물·오늘 밤 일정·내 종목 소식 → save_market_close(확인 없이, 오늘 장 날짜당 한 줄).
나누는 일: 오늘 장 숫자·계획 가격대 판정·'종가 매수 → 다음 날 시가 매도' 기록은 서버(우리 DB), 해석·뉴스는 AI.
예상 pred = 내일 코스피 **시가**가 오늘 종가보다 위(up)·아래(down)·비슷(flat, ±CLOSE_FLAT%) — 다음 날 지수 시가로 서버가 채점.
stance = 오늘 종가 매수를 대하는 태도(buy 괜찮음 · pick 골라서 · skip 쉬기). 매수·매도를 종목별로 권하지는 않음.
저장 표 = market_briefs(kind='close', base_date = 오늘 장 날짜). 화면 = 시장분석 맨 위 카드 [아침 | 마감] 탭(market/brief.js).
"""
import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query

from .. import db
from .market_brief import CHIP, CONF, EFFECT, PRED, _d, _eok, _pct, _s, my_stocks

router = APIRouter()
KST = timezone(timedelta(hours=9))

CLOSE_FLAT = 0.2          # 채점: 다음 날 코스피 시가가 오늘 종가 ±0.2% 안이면 보합
STANCE = {"buy": "종가 매수 괜찮음", "pick": "골라서만", "skip": "오늘은 쉬기"}
SUM_MAX, POINT_MAX, REVIEW_MAX, RISK_MAX, LINE_MAX, WATCH_MAX = 110, 90, 150, 150, 90, 80
STAT_YEARS = 3            # 종목 '종가 매수 → 다음 날 시가' 기록 기간
IDX_YEARS = 10
STK_EDGES = [-5, -2, 2, 5]           # 종목 오늘 등락 구간
IDX_EDGES = [-2, -0.7, 0.7, 2]       # 지수 오늘 등락 구간
HIST_DAYS = 5


# ==================== 마감 뒤 저장 읽기 ====================

def snap(conn, date: str | None = None) -> dict | None:
    r = conn.execute("SELECT date, at, data FROM market_snaps WHERE kind='close' " + ("AND date=? " if date else "")
                     + "ORDER BY date DESC LIMIT 1", ((date,) if date else ())).fetchone()
    if not r:
        return None
    d = json.loads(r["data"])
    d["at"] = r["at"]
    return d


def _today() -> str:
    return datetime.now(KST).strftime("%Y%m%d")


# ==================== '종가 매수 → 다음 날 시가' 기록 (서버 계산) ====================

def _bucket(v: float, edges: list[float]) -> int:
    return sum(1 for e in edges if v >= e)


def _bucket_txt(k: int, edges: list[float]) -> str:
    lo = edges[k - 1] if k > 0 else None
    hi = edges[k] if k < len(edges) else None
    if lo is None:
        return f"{abs(hi):g}% 넘게 하락한 날"
    if hi is None:
        return f"{lo:g}% 넘게 상승한 날"
    if lo < 0 < hi:
        return f"±{hi:g}% 안이었던 날"
    return f"{min(abs(lo), abs(hi)):g}~{max(abs(lo), abs(hi)):g}% {'상승한' if lo >= 0 else '하락한'} 날"


def _overnight(rows: list, today_chg: float | None, edges: list[float]) -> dict | None:
    """rows = [(date, open, close)] 오래된 → 최근. 날마다 '그날 종가 매수 → 다음 날 시가 매도'와 '다음 날 종가까지'."""
    xs = []
    for i in range(1, len(rows) - 1):
        _, _, pc = rows[i - 1]
        _, _, c = rows[i]
        _, no, nc = rows[i + 1]
        if not (pc and c and no and nc):
            continue
        xs.append(((c / pc - 1) * 100, (no / c - 1) * 100, (nc / c - 1) * 100))
    if len(xs) < 60:
        return None

    def st(sel):
        if not sel:
            return {"n": 0}
        return {"n": len(sel), "win": round(sum(1 for x in sel if x[1] > 0) / len(sel) * 100),
                "avg": round(sum(x[1] for x in sel) / len(sel), 2), "avg_close": round(sum(x[2] for x in sel) / len(sel), 2)}
    out = {"all": st(xs)}
    if today_chg is not None:
        k = _bucket(today_chg, edges)
        out["same"] = {"label": _bucket_txt(k, edges), **st([x for x in xs if _bucket(x[0], edges) == k])}
    return out


def index_overnight(conn, code: str, today_chg: float | None) -> dict | None:
    rows = conn.execute("SELECT date, open, close FROM sector_bench WHERE code=? ORDER BY date DESC LIMIT ?",
                        (code, IDX_YEARS * 250)).fetchall()
    return _overnight([tuple(r) for r in rows][::-1], today_chg, IDX_EDGES)


def stock_overnight(conn, code: str, today_chg: float | None) -> dict | None:
    rows = conn.execute("SELECT date, open, close FROM daily_bars WHERE code=? AND is_final=1 ORDER BY date DESC LIMIT ?",
                        (code, STAT_YEARS * 250)).fetchall()
    return _overnight([tuple(r) for r in rows][::-1], today_chg, STK_EDGES)


def _ov_txt(s: dict | None, who: str = "") -> str:
    if not s or not s["all"].get("n"):
        return "기록 부족"
    a = s["all"]
    t = f"모든 날 {a['n']}번: 다음 날 시가가 높게 시작 {a['win']}% · 평균 {_pct(a['avg'], 2)} (종가까지 들면 {_pct(a['avg_close'], 2)})"
    sm = s.get("same")
    if sm and sm.get("n"):
        t += f" / {who}{sm['label']} {sm['n']}번{' (표본 적음)' if sm['n'] < 30 else ''}: 높게 시작 {sm['win']}% · 평균 {_pct(sm['avg'], 2)}"
    return t


# ==================== 내 종목 오늘 ====================

def my_now(conn, sn: dict) -> list[dict]:
    from .daily import plan_position, vlabel
    base = sn.get("prev_date")
    out = []
    for x in my_stocks(conn, base):
        m = (sn.get("mine") or {}).get(x["code"])
        if not m:
            continue
        pos = None
        try:
            pos = plan_position(conn, x["code"], base, price=m["price"], price_date=sn["date"])
        except Exception:
            pos = None
        out.append({**x, "price": m["price"], "now_chg": m.get("chg"), "high": m.get("high"), "low": m.get("low"),
                    "verdict": (pos or {}).get("verdict"), "verdict_label": ((pos or {}).get("label") or vlabel((pos or {}).get("verdict"))) if pos else None,
                    "pos_line": (pos or {}).get("line") if pos else "카드 없음",
                    "ov": stock_overnight(conn, x["code"], m.get("chg"))})
    rank = {"care": 0, "brk": 1, "near": 2, "review": 3, "wait": 4, None: 5}
    out.sort(key=lambda r: (r["tier"] != "focus", rank.get(r["verdict"], 5), r["name"]))
    return out


def my_now_text(items: list[dict]) -> str:
    if not items:
        return "초관심·관심 종목 시세 없음"
    L = ["★ 초관심, ☆ 관심. 자리 = 카드 계획 가격선에 지금 가격을 넣은 서버 알림(이탈·돌파·근접·관망).",
         f"기록 = 이 종목 최근 {STAT_YEARS}년, 그날 종가에 사서 다음 날 시가에 팔았다면 (서버 계산)."]
    for x in items:
        L.append(f"{'★' if x['tier'] == 'focus' else '☆'} {x['name']}({x['code']}) 지금 {x['price']:,} ({_pct(x['now_chg'] or 0, 2)})"
                 + (f" · 자리 {x['verdict_label']}: {x['pos_line']}" if x.get("verdict_label") else f" · {x['pos_line']}")
                 + (f" — 카드: {x['oneline']}" if x.get("oneline") else ""))
        L.append(f"    기록: {_ov_txt(x['ov'], '오늘처럼 ')}")
    return "\n".join(L)


# ==================== 오늘 장 재료 ({장중재료}) · 화면 줄 ====================

def telegram_once(base: str, force: bool = False) -> str:
    """마감 점검을 텔레그램으로 (2026-12-26): 장 날짜마다 한 번만(다시 저장해도 또 안 보냄 — meta tele_close_<날짜>)."""
    from .. import notify
    conn = db.connect()
    try:
        key = f"tele_close_{base}"
        if db.meta_get(conn, key) and not force:
            return "텔레그램: 오늘 마감 점검은 이미 보냄"
        r = conn.execute("SELECT id FROM market_briefs WHERE kind='close' AND base_date=?", (base,)).fetchone()
        out = notify.send_quiet(notify.close_text(conn, r["id"]) if r else None, "마감 점검")
        if out.endswith("보냄"):
            db.meta_set(conn, key, datetime.now(timezone.utc).isoformat(timespec="seconds"))
            conn.commit()
        return out
    finally:
        conn.close()


_WORDS = [("오른·내린 종목", "상승·하락 종목"), ("오른 종목과 내린 종목이 비슷함", "상승·하락 종목 수가 비슷함"),
          ("오른 종목이", "상승 종목이"), ("내린 종목이", "하락 종목이"), (" 오른 때", " 상승한 때"), (" 내린 때", " 하락한 때")]


def words_fix(fv: list | None) -> list:
    """예전에 저장한 '오늘 시장' 줄의 오른·내린 → 상승·하락 (2026-12-26 — 화면·텔레그램이 읽을 때)."""
    import re
    out = []
    for x in fv or []:
        y = dict(x)
        for k in ("k", "v", "n"):
            t = y.get(k) or ""
            for a, b in _WORDS:
                t = t.replace(a, b)
            t = re.sub(r"오른 ([\d,]+개)", r"상승 \1", t)
            t = re.sub(r"내린 ([\d,]+개)", r"하락 \1", t)
            y[k] = t
        out.append(y)
    return out


def facts_now(conn, sn: dict) -> list[dict]:
    """화면 '오늘 시장' 줄 — {k 이름표, v 숫자, n 풀이, t 색}."""
    out = []
    nm = {"KOSPI": "코스피", "KOSDAQ": "코스닥"}
    for code in ("KOSPI", "KOSDAQ"):
        ix = (sn.get("index") or {}).get(code)
        if not ix:
            continue
        c = ix.get("chg") or 0
        fl = (sn.get("flows") or {}).get(code)
        note = ""
        if fl:
            note = (f"외국인 {_eok(fl['frgn'])} · 기관 {_eok(fl['orgn'])} · 개인 {_eok(fl['ind'])} (+ 산 것, − 판 것, 저장 때 잠정)")
        out.append({"k": nm[code], "t": "up" if c > 0 else ("down" if c < 0 else ""),
                    "v": f"{ix['price']:,.2f} · 오늘 {_pct(c, 2)}", "n": note})
    b = sn.get("breadth")
    if b and (b["up"] + b["down"]):
        r = b["up"] / (b["up"] + b["down"])
        w = ("상승 종목이 훨씬 많음 → 고르게 오르는 장" if r >= 0.6 else
             "하락 종목이 훨씬 많음 → 지수보다 체감이 나쁜 장" if r <= 0.4 else "상승·하락 종목 수가 비슷함")
        out.append({"k": "상승·하락 종목", "t": "", "v": f"상승 {b['up']:,}개 · 하락 {b['down']:,}개",
                    "n": f"오늘 1년 최고가 {b['new_high']}개 · 1년 최저가 {b['new_low']}개 — {w}"})
    top = [g for g in sn.get("groups_top") or [] if g["avg"] > 0][:4]
    bot = [g for g in sn.get("groups_bottom") or [] if g["avg"] < 0][:4]
    if top:
        out.append({"k": "강한 묶음", "t": "", "v": " · ".join(f"{g['name']} {_pct(g['avg'])}" for g in top),
                    "n": "분류(업종·테마)별 종목 평균 등락 — 3종목 이상인 묶음만"})
    if bot:
        out.append({"k": "약한 묶음", "t": "", "v": " · ".join(f"{g['name']} {_pct(g['avg'])}" for g in bot), "n": ""})
    ix = (sn.get("index") or {}).get("KOSPI")
    ov = index_overnight(conn, "KOSPI", ix.get("chg") if ix else None)
    if ov and ov.get("same", {}).get("n"):
        sm, a = ov["same"], ov["all"]
        w = ("다음 날 높게 시작한 날이 많았음" if sm["win"] >= 60 else "다음 날 낮게 시작한 날이 많았음" if sm["win"] <= 40
             else "반반에 가까움")
        out.append({"k": "종가→시가 기록", "t": "",
                    "v": f"코스피가 오늘처럼 {sm['label'].replace('날', '')}때 다음 날 시가가 높게 시작 {sm['win']}% (평균 {_pct(sm['avg'], 2)})",
                    "n": f"지난 {IDX_YEARS}년 {sm['n']:,}번 — {w}. 모든 날은 {a['win']}% · 평균 {_pct(a['avg'], 2)}"})
    return out


def snap_text(conn, sn: dict) -> str:
    _after = (sn.get('at') or '')[11:16] >= '15:30'
    L = [f"오늘 {_d(sn['date'])} {sn['at'][11:16]} 저장 (TRP 서버 — 키움·네이버). "
         + ("장 마감 뒤라 가격은 종가, 수급은 잠정(밤에 확정되며 조금 바뀔 수 있음)." if _after else "장중 값이라 종가와 다를 수 있다.")]
    for r in facts_now(conn, sn):
        if r["k"] in ("강한 묶음", "약한 묶음", "종가→시가 기록"):   # 아래에 더 자세히
            continue
        L.append(f"- {r['k']}: {r['v']}" + (f" — {r['n']}" if r["n"] else ""))
    gt = sn.get("groups_top") or []
    gb = sn.get("groups_bottom") or []
    if gt:
        L.append("- 업종·테마 평균 등락 위 8: " + " · ".join(f"{g['kind']} {g['name']} {_pct(g['avg'])}({g['up']}/{g['n']} 오름)" for g in gt))
    if gb:
        L.append("- 업종·테마 평균 등락 아래 8: " + " · ".join(f"{g['kind']} {g['name']} {_pct(g['avg'])}({g['up']}/{g['n']} 오름)" for g in gb))
    for code, name in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
        ix = (sn.get("index") or {}).get(code)
        ov = index_overnight(conn, code, ix.get("chg") if ix else None)
        L.append(f"- {name} 종가 매수 → 다음 날 시가 (지난 {IDX_YEARS}년): {_ov_txt(ov, '오늘처럼 ')}")
    return "\n".join(L)


def morning_text(conn, sn: dict) -> str:
    """오늘 아침 시황 (기준일 = 전 거래일)."""
    r = conn.execute("SELECT base_date, pred, conf, summary, data FROM market_briefs WHERE kind='morning' AND base_date=?",
                     (sn.get("prev_date"),)).fetchone()
    if not r:
        return "오늘 아침 시황 없음"
    d = json.loads(r["data"] or "{}")
    j = d.get("judge") or {}
    L = [f"예상: 오늘 코스피 {PRED[r['pred']]} (확신 {CONF[r['conf']]})", f"한 줄: {r['summary']}"]
    if j.get("text"):
        L.append(f"판단: {j['text']}")
    for x in j.get("plan") or []:
        L.append(f"대응: {x.get('if', '')} → {x.get('then', '')}")
    if j.get("wrong_if"):
        L.append(f"틀렸다고 볼 조건: {j['wrong_if']}")
    if d.get("watch"):
        L.append(f"다음에 볼 것: {d['watch']}")
    return "\n".join(L)


# ==================== 채점·지난 점검 ====================

def _bench(conn) -> dict:
    return {r[0]: (r[1], r[2]) for r in conn.execute("SELECT date, open, close FROM sector_bench WHERE code='KOSPI'")}


def grade(row: dict, bench: dict, days: list[str]) -> dict:
    """오늘 종가 → 다음 거래일 코스피 시가로 채점."""
    b = row["base_date"]
    nxt = next((d for d in days if d > b), None)
    if not nxt or b not in bench or not bench[nxt][0]:
        return {"target": None, "result": None, "actual": None, "hit": None}
    r = (bench[nxt][0] / bench[b][1] - 1) * 100
    actual = "flat" if abs(r) < CLOSE_FLAT else ("up" if r > 0 else "down")
    return {"target": _d(nxt), "result": round(r, 2), "actual": actual, "hit": actual == row["pred"]}


def history(conn, limit: int = 30) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        "SELECT id, base_date, pred, conf, summary, data, saved_at FROM market_briefs WHERE kind='close' "
        "ORDER BY base_date DESC LIMIT ?", (limit,))]
    if rows:
        bench = _bench(conn)
        days = sorted(bench)
        for r in rows:
            r.update(grade(r, bench, days))
            r["stance"] = (json.loads(r["data"] or "{}")).get("stance")
    return rows


def score(hist: list[dict]) -> dict:
    done = [h for h in hist if h["hit"] is not None][:20]
    return {"n": len(done), "hit": sum(1 for h in done if h["hit"])}


def history_text(conn) -> str:
    hist = history(conn, 20)
    if not hist:
        return "지난 마감 점검 없음 (오늘이 처음)"
    sc = score(hist)
    L = [f"채점(다음 날 코스피 시가가 그날 종가 ±{CLOSE_FLAT}% 안 = 보합): 최근 {sc['n']}번 중 {sc['hit']}번 맞음"] if sc["n"] else []
    for h in hist[:HIST_DAYS]:
        res = (f"→ {h['target']} 시가 {_pct(h['result'], 2)} = {PRED[h['actual']]}, {'맞음' if h['hit'] else '틀림'}"
               if h["hit"] is not None else "→ 아직 채점 전")
        L.append(f"[{_d(h['base_date'])}] 내일 시가 {PRED[h['pred']]} 예상(확신 {CONF[h['conf']]}) · {STANCE.get(h['stance'], '')} {res}")
        L.append(f"  한 줄: {h['summary']}")
    return "\n".join(L)


# ==================== 프롬프트 ====================

GUIDE = """[고정 지시 — 마감 점검 저장 형식 (save_market_close)]
- 오늘 장 숫자(지수·수급·상승·하락 종목·묶음 등락·종가→시가 기록)와 내 종목 자리·기록은 위 서버 값만 쓴다. 새로 계산하거나 지어내지 않는다.
  화면에 따로 나오므로 글에 다시 늘어놓지 않는다 — 판단에 쓰는 한두 개만 인용한다.
- 해외 숫자(night.chips: 미국 선물·환율 등 지금 값)는 웹 검색으로 찾은 값만, 출처(source)·기준 시각(at)과 함께. 못 찾으면 뺀다.
- 칸별 길이(넘으면 저장 거부 → 줄여서 다시 저장):
  summary 최대 {SUM_MAX}자 · review 최대 {REVIEW_MAX}자 · today.points 2~4개, 각 최대 {POINT_MAX}자 ·
  night.risk 최대 {RISK_MAX}자 · mine.text 각 최대 {LINE_MAX}자 · watch 최대 {WATCH_MAX}자
- summary 는 '~습니다'로 끝나는 자연스러운 문장 2개(오늘 종가 매수를 어떻게 볼지 → 가장 큰 이유). 가운뎃점·쉼표로 늘어놓지 않는다.
- pred = 내일 코스피 시가가 오늘 종가보다 위(up)·아래(down)·비슷(flat, ±{CLOSE_FLAT}% 안). conf = high·mid·low.
- stance = 오늘 종가 매수를 대하는 태도: buy(괜찮음) · pick(골라서만 — 자리 온 종목만) · skip(오늘은 쉬기).
- mine 은 [내 종목 오늘] 중 자리(이탈·돌파·근접)이거나 오늘 크게 움직였거나 소식이 있는 종목만, stock 은 목록의 이름 그대로.
  종목을 사라·팔라고 하지 않는다. 자리·기록·오늘 밤 위험을 엮어 '종가 매수로 볼 때 무엇을 조심할지'를 쓴다.
- 저장은 사용자 확인 없이 save_market_close 로 바로 한다."""


def start_prompt(conn) -> dict:
    from ..prompts import body
    sn = snap(conn, _today())
    if not sn:
        return {"ok": False, "message": f"오늘({_d(_today())}) 마감 뒤 저장(market_snaps)이 없음 — 휴장이거나 15:50 'cli market-snap'이 안 돌았음. 저장하지 말고 끝낸다."}
    now = datetime.now(KST)
    mine = my_now(conn, sn)
    vals = {"장중재료": snap_text(conn, sn), "아침시황": morning_text(conn, sn), "내종목장중": my_now_text(mine),
            "지난점검": history_text(conn), "날짜": now.strftime("%Y-%m-%d") + f"({'월화수목금토일'[now.weekday()]}) {now:%H:%M}"}
    text = body("market_close")
    for k, v in vals.items():
        text = text.replace("{" + k + "}", v)
    guide = GUIDE
    for k, v in (("SUM_MAX", SUM_MAX), ("REVIEW_MAX", REVIEW_MAX), ("POINT_MAX", POINT_MAX), ("RISK_MAX", RISK_MAX),
                 ("LINE_MAX", LINE_MAX), ("WATCH_MAX", WATCH_MAX), ("CLOSE_FLAT", CLOSE_FLAT)):
        guide = guide.replace("{" + k + "}", str(v))
    return {"ok": True, "date": _d(sn["date"]), "snap_at": sn["at"], "prompt": text + "\n\n" + guide}


# ==================== 저장 ====================

BRIEF_SCHEMA = {"type": "object", "properties": {
    "pred": {"type": "string", "enum": ["up", "down", "flat"], "description": "내일 코스피 시가 방향(오늘 종가 대비)"},
    "conf": {"type": "string", "enum": ["high", "mid", "low"]},
    "stance": {"type": "string", "enum": ["buy", "pick", "skip"], "description": "오늘 종가 매수: 괜찮음·골라서만·쉬기"},
    "summary": {"type": "string", "description": f"'~습니다' 문장 2개, 최대 {SUM_MAX}자"},
    "review": {"type": "string", "description": f"아침 예상·대응 조건이 오늘 장에서 어떻게 됐나, 최대 {REVIEW_MAX}자"},
    "today": {"type": "object", "properties": {"points": {"type": "array", "items": {"type": "object", "properties": {
        "area": {"type": "string", "description": "수급·업종·이유 등 짧은 이름표"},
        "text": {"type": "string", "description": f"최대 {POINT_MAX}자"}}, "required": ["area", "text"]}}},
        "required": ["points"]},
    "night": {"type": "object", "properties": {
        "chips": {"type": "array", "items": CHIP, "description": "미국 선물·환율 등 지금 값 (웹 검색, 출처·시각)"},
        "schedule": {"type": "array", "items": {"type": "string"}, "description": "오늘 밤·내일 아침 일정 (예: '22:30 미국 CPI')"},
        "risk": {"type": "string", "description": f"밤사이 위험 한두 문장, 최대 {RISK_MAX}자"}}},
    "mine": {"type": "array", "items": {"type": "object", "properties": {
        "stock": {"type": "string"}, "effect": {"type": "string", "enum": list(EFFECT)},
        "text": {"type": "string", "description": f"최대 {LINE_MAX}자"}}, "required": ["stock", "text"]}},
    "watch": {"type": "string", "description": f"오늘 밤·내일 시초까지 볼 것, 최대 {WATCH_MAX}자"},
}, "required": ["pred", "conf", "stance", "summary", "today"]}


def save(brief: dict, user: str | None) -> dict:
    pred, conf, stance = brief.get("pred"), brief.get("conf"), brief.get("stance")
    if pred not in PRED or conf not in CONF or stance not in STANCE:
        raise ValueError("pred(up·down·flat)·conf(high·mid·low)·stance(buy·pick·skip) 필요")
    summary = _s(brief.get("summary"))
    t = brief.get("today") or {}
    points = [{"area": _s(x.get("area"), 20), "text": _s(x.get("text"))} for x in (t.get("points") or [])[:5]
              if isinstance(x, dict) and _s(x.get("text"))]
    if not summary or not points:
        raise ValueError("summary · today.points 필요")
    n = brief.get("night") or {}
    chk = [("summary", summary, SUM_MAX), ("review", _s(brief.get("review")), REVIEW_MAX),
           ("night.risk", _s(n.get("risk")), RISK_MAX), ("watch", _s(brief.get("watch")), WATCH_MAX)]
    chk += [(f"today.points[{i}]", x["text"], POINT_MAX) for i, x in enumerate(points)]
    chk += [(f"mine[{i}].text", _s(x.get("text")), LINE_MAX) for i, x in enumerate(brief.get("mine") or []) if isinstance(x, dict)]
    long = [f"{k} {len(v)}자(최대 {m})" for k, v, m in chk if len(v) > m]
    if long:
        raise ValueError("너무 김 — 줄여서 다시 저장: " + ", ".join(long))
    wconn = db.connect()
    try:
        sn = snap(wconn, _today())
        if not sn:
            raise ValueError("오늘 마감 뒤 저장 없음 — 저장 안 함")
        now_items = {x["code"]: x for x in my_now(wconn, sn)}
        by_name = {x["name"]: x for x in now_items.values()}
        mine, skipped = [], []
        for m in (brief.get("mine") or [])[:10]:
            nm = _s(m.get("stock"))
            x = by_name.get(nm) or now_items.get(nm) or next((v for k, v in by_name.items() if nm and (nm in k or k in nm)), None)
            if not x:
                skipped.append(nm)
                continue
            ov = x.get("ov") or {}
            mine.append({"code": x["code"], "name": x["name"], "tier": x["tier"],
                         "effect": m.get("effect") if m.get("effect") in EFFECT else "mid", "text": _s(m.get("text"), 200),
                         "price": x["price"], "chg": x["now_chg"], "verdict": x.get("verdict"), "verdict_label": x.get("verdict_label"),
                         "pos_line": x.get("pos_line"), "ov_all": ov.get("all"), "ov_same": ov.get("same")})
        data = {
            "stance": stance, "review": _s(brief.get("review"), 300), "today": {"points": points},
            "night": {"chips": [{k: _s(c.get(k), 60) for k in ("name", "value", "chg", "source", "at", "note") if c.get(k)}
                                for c in (n.get("chips") or [])[:10] if isinstance(c, dict) and c.get("name")],
                      "schedule": [_s(x, 120) for x in (n.get("schedule") or [])[:5] if _s(x)], "risk": _s(n.get("risk"), 300)},
            "mine": mine, "watch": _s(brief.get("watch"), 200),
            "facts2": facts_now(wconn, sn), "snap_at": sn["at"],
        }
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        wconn.execute(
            "INSERT INTO market_briefs(kind, base_date, pred, conf, summary, data, saved_at, saved_by) VALUES('close',?,?,?,?,?,?,?) "
            "ON CONFLICT(kind, base_date) DO UPDATE SET pred=excluded.pred, conf=excluded.conf, summary=excluded.summary, "
            "data=excluded.data, saved_at=excluded.saved_at, saved_by=excluded.saved_by",
            (sn["date"], pred, conf, summary, json.dumps(data, ensure_ascii=False), now, user))
        wconn.commit()
    finally:
        wconn.close()
    msg = f"마감 점검 저장 — {_d(sn['date'])}, 내일 시가 {PRED[pred]}(확신 {CONF[conf]}), {STANCE[stance]}, 내 종목 {len(mine)}개"
    msg += ". " + telegram_once(sn["date"])
    if skipped:
        msg += f". 내 종목 목록에 없어 뺀 이름: {', '.join(skipped)}"
    return {"saved": True, "date": _d(sn["date"]), "skipped": skipped, "message": msg}


# ==================== 화면 API ====================

@router.get("/api/market/close-brief")
def api_close(id: int | None = Query(None)):
    conn = db.connect(readonly=True)
    try:
        try:
            hist = history(conn, 60)
        except Exception:
            hist = []
        if not hist:
            return {"brief": None, "history": [], "score": None, "prev": None}
        cur = next((h for h in hist if h["id"] == id), None) if id else hist[0]
        if not cur:
            raise HTTPException(404, "없는 점검")
        i = hist.index(cur)
        d = json.loads(cur.get("data") or "{}")
        brief = {k: cur[k] for k in ("id", "pred", "conf", "summary", "saved_at", "target", "result", "actual", "hit")}
        brief["base_date"] = _d(cur["base_date"])
        brief.update(d)
        brief["facts2"] = words_fix(brief.get("facts2"))
        prev = hist[i + 1] if i + 1 < len(hist) else None
        return {"brief": brief,
                "prev": {"base_date": _d(prev["base_date"]), "pred": prev["pred"], "conf": prev["conf"], "target": prev["target"],
                         "result": prev["result"], "hit": prev["hit"]} if prev else None,
                "history": [{"id": h["id"], "base_date": _d(h["base_date"]), "pred": h["pred"], "conf": h["conf"],
                             "stance": h["stance"], "hit": h["hit"], "result": h["result"]} for h in hist],
                "score": score(hist)}
    finally:
        conn.close()
