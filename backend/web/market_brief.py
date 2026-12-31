"""아침 시황 (2026-12-20): 오늘 국장을 어떻게 볼지 판단해 주는 아침 글 — claude.ai 예약 작업(평일 07:00).

흐름: MCP market_start(프롬프트 market_morning.md + {시장재료}·{지난시황}·{내종목} + 고정 지시 GUIDE)
     → AI 가 웹 검색으로 밤사이 세계 시장(미국·일본·대만·중국·환율·금리·유가·코인)·일정을 보고 판단
     → save_market(사용자 확인 없이, 국장 기준일당 한 줄 — 다시 돌리면 덮어씀).
나누는 일: 국장 숫자(연속 등락·이평 이격·과거 통계·시장 수급·시장 폭·옵션 만기·가격대 후보)는 서버가 우리 DB 로 계산,
          해외 숫자(칩)는 AI 가 웹 검색(출처·기준 시각 함께, 못 찾으면 빼기). 섹터 데이터는 따로 만들지 않음 — 글에 녹임.
방향 예상(pred 상승 up·하락 down·보합 flat + 자신 conf high·mid·low)만 칸으로 저장 → 다음 거래일 코스피 종가로 서버가 채점
(±FLAT_PCT% 안 = 보합). 지난 시황 최근 10일 + 채점 20일 요약을 다음 날 {지난시황}으로 넘겨 이어서 판단하게 한다.
화면 = 시장분석 맨 위 '아침 시황' 카드(market/brief.js, /api/market/brief).
"""
import json
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query

from .. import db

router = APIRouter()
KST = timezone(timedelta(hours=9))

# 칸별 최대 글자 수 (넘으면 저장 거부 → AI 가 줄여서 다시 저장)
SUM_MAX, POINT_MAX, KOREA_MAX, REVIEW_MAX, JUDGE_MAX, PLAN_MAX, LINE_MAX = 110, 90, 150, 120, 220, 70, 90
FLAT_PCT = 0.3          # 채점: 다음 거래일 코스피 ±0.3% 안이면 보합
HIST_DAYS = 10          # {지난시황}에 넘기는 최근 시황 수
SCORE_DAYS = 20         # 채점 요약 기간
PRED = {"up": "상승", "down": "하락", "flat": "보합"}
CONF = {"high": "높음", "mid": "보통", "low": "낮음"}
EFFECT = {"good": "좋음", "bad": "나쁨", "mid": "중간"}
MARKETS = [("KOSPI", "코스피"), ("KOSDAQ", "코스닥")]
DISP_EDGES = [-8, -5, -2, 2, 5, 8]     # 20일선 이격(%) 구간 경계


def _d(s: str | None) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 else (s or "")


def _pct(v: float, nd: int = 1) -> str:
    return f"{v:+.{nd}f}%"


def _eok(v: float) -> str:
    """억원 값 → '−4.2조' / '+2,675억'."""
    if v is None:
        return "-"
    return f"{v / 1e4:+.1f}조" if abs(v) >= 1e4 else f"{v:+,.0f}억"


def base_date(conn) -> str | None:
    """국장 기준일 = 코스피 지수 일봉(sector_bench) 마지막 날."""
    return conn.execute("SELECT MAX(date) FROM sector_bench WHERE code='KOSPI'").fetchone()[0]


# ==================== 국장 통계 (서버 계산) ====================

def _bars(conn, code: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT b.date, b.close, b.high, b.low, t.tv FROM sector_bench b LEFT JOIN index_tv t ON t.code=b.code AND t.date=b.date "
        "WHERE b.code=? ORDER BY b.date", (code,))]


def _series(bars: list[dict]) -> list[dict]:
    """날마다 등락·연속 등락일(+ 상승 / − 하락)·20·60·120일선 이격·다음 날·5일 뒤 수익률."""
    cl = [b["close"] for b in bars]
    out, streak = [], 0
    for i, b in enumerate(bars):
        chg = (cl[i] / cl[i - 1] - 1) * 100 if i else 0.0
        if i:
            streak = (streak + 1 if streak > 0 else 1) if chg > 0 else ((streak - 1 if streak < 0 else -1) if chg < 0 else 0)
        row = {"date": b["date"], "close": cl[i], "chg": chg, "streak": streak, "tv": b.get("tv")}
        for n in (20, 60, 120):
            row[f"d{n}"] = (cl[i] / (sum(cl[i - n + 1:i + 1]) / n) - 1) * 100 if i >= n - 1 else None
        row["next1"] = (cl[i + 1] / cl[i] - 1) * 100 if i + 1 < len(cl) else None
        row["next5"] = (cl[i + 5] / cl[i] - 1) * 100 if i + 5 < len(cl) else None
        out.append(row)
    return out


def _bucket(v: float | None) -> int | None:
    if v is None:
        return None
    return sum(1 for e in DISP_EDGES if v >= e)


def _bucket_name(k: int) -> str:
    lo = DISP_EDGES[k - 1] if k > 0 else None
    hi = DISP_EDGES[k] if k < len(DISP_EDGES) else None
    if lo is None:
        return f"{hi}% 아래"
    if hi is None:
        return f"+{lo}% 이상" if lo > 0 else f"{lo}% 이상"
    return f"{lo:+d}~{hi:+d}%"


def _stat(rows: list[dict]) -> dict | None:
    rs = [r for r in rows if r["next1"] is not None]
    if not rs:
        return None
    r5 = [r["next5"] for r in rs if r["next5"] is not None]
    return {"n": len(rs), "up": sum(1 for r in rs if r["next1"] > 0) / len(rs) * 100,
            "avg1": sum(r["next1"] for r in rs) / len(rs), "avg5": sum(r5) / len(r5) if r5 else None}


def _stat_txt(label: str, s: dict | None) -> str:
    if not s:
        return f"- {label}: 과거에 없음"
    a5 = f" · 5일 뒤 평균 {_pct(s['avg5'], 2)}" if s["avg5"] is not None else ""
    return f"- {label}: {s['n']}번 → 다음 날 상승 {s['up']:.0f}% · 평균 {_pct(s['avg1'], 2)}{a5}"


def _streak_txt(k: int) -> str:
    if abs(k) == 1:
        return "상승" if k > 0 else "하락"
    return f"{k}일 연속 상승" if k > 0 else (f"{-k}일 연속 하락" if k < 0 else "보합")


def _flows(conn, code: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT date, frgn, orgn, ind FROM index_flows WHERE code=? ORDER BY date", (code,))]


def _run(vals: list[float]) -> int:
    """마지막에서 같은 부호가 이어진 날 수 (+ 순매수 / − 순매도)."""
    k = 0
    for v in reversed(vals):
        if v is None or v == 0:
            break
        if k == 0:
            k = 1 if v > 0 else -1
        elif (v > 0) == (k > 0):
            k += 1 if k > 0 else -1
        else:
            break
    return k


def _run_txt(k: int) -> str:
    if abs(k) == 1:
        return "순매수" if k > 0 else "순매도"
    return f"{k}일 연속 순매수" if k > 0 else (f"{-k}일 연속 순매도" if k < 0 else "-")


def market_facts(conn, base: str | None = None) -> dict:
    """국장 상태 (지수별) — {시장재료}와 저장 때 화면 '국장 상태'(TRP 계산)에 같이 쓴다."""
    from .levels import index_compute
    base = base or base_date(conn)
    out = {"base_date": _d(base), "markets": []}
    if not base:
        return out
    for code, name in MARKETS:
        ser = [r for r in _series(_bars(conn, code)) if r["date"] <= base]
        if len(ser) < 130:
            continue
        cur = ser[-1]
        hist = ser[:-1]
        m = {"code": code, "name": name, "close": cur["close"], "chg": cur["chg"], "streak": cur["streak"],
             "d20": cur["d20"], "d60": cur["d60"], "d120": cur["d120"]}
        m["chg5"] = (cur["close"] / ser[-6]["close"] - 1) * 100
        m["chg20"] = (cur["close"] / ser[-21]["close"] - 1) * 100
        y = ser[-250:]
        m["hi250"] = max(r["close"] for r in y)
        m["off_hi"] = (cur["close"] / m["hi250"] - 1) * 100
        tvs = [r["tv"] for r in ser[-21:-1] if r["tv"]]
        m["tv"] = cur["tv"]
        m["tv_x"] = cur["tv"] / (sum(tvs) / len(tvs)) if cur["tv"] and tvs else None
        # 과거 통계 — 같은 연속 등락(2일 이상, 7일+ 는 7로) · 같은 20일선 이격 구간 · 둘 다
        st = []
        k = max(-7, min(7, cur["streak"]))
        if abs(k) >= 2:
            same = [r for r in hist if (r["streak"] >= k if k > 0 else r["streak"] <= k)]
            st.append((f"{abs(k)}일+ 연속 {'상승' if k > 0 else '하락'} 뒤", _stat(same)))
        b = _bucket(cur["d20"])
        if b is not None:
            same_b = [r for r in hist if _bucket(r["d20"]) == b]
            st.append((f"20일선 대비 {_bucket_name(b)}인 날", _stat(same_b)))
            if abs(k) >= 2:
                both = [r for r in hist if _bucket(r["d20"]) == b and (r["streak"] >= k if k > 0 else r["streak"] <= k)]
                s = _stat(both)
                if s and s["n"] >= 10:
                    st.append(("둘 다", s))
        st.append(("모든 날(기준선)", _stat(hist)))
        m["stats"] = [{"label": lb, **(s or {"n": 0})} for lb, s in st]
        m["years"] = round(len(ser) / 250)
        # 시장 수급
        fl = [f for f in _flows(conn, code) if f["date"] <= base]
        if fl:
            last = fl[-1]
            m["flow"] = {"date": _d(last["date"]), "stale": last["date"] != base, "frgn": last["frgn"], "orgn": last["orgn"], "ind": last["ind"],
                         "frgn_run": _run([f["frgn"] for f in fl]), "orgn_run": _run([f["orgn"] for f in fl]),
                         "frgn5": sum(f["frgn"] or 0 for f in fl[-5:]), "frgn20": sum(f["frgn"] or 0 for f in fl[-20:]),
                         "orgn20": sum(f["orgn"] or 0 for f in fl[-20:]), "ind20": sum(f["ind"] or 0 for f in fl[-20:])}
            fr = m["flow"]["frgn_run"]
            if abs(fr) >= 3:   # 외국인 같은 방향 연속 뒤 지수 다음 날
                close_of = {r["date"]: r for r in ser}
                runs, k2 = [], 0
                for f in fl[:-1]:
                    v = f["frgn"] or 0
                    k2 = (k2 + 1 if k2 > 0 else 1) if v > 0 else ((k2 - 1 if k2 < 0 else -1) if v < 0 else 0)
                    if (k2 >= fr if fr > 0 else k2 <= fr) and f["date"] in close_of:
                        runs.append(close_of[f["date"]])
                m["flow"]["stat"] = {"label": f"외국인 {abs(fr)}일+ 연속 {'순매수' if fr > 0 else '순매도'} 뒤",
                                     **(_stat(runs) or {"n": 0})}
        # 가까운 가격대 후보 (먼저 볼 구간 중 바로 위·지금·아래)
        try:
            lv = index_compute(conn, code)
            zs = [z for z in lv.get("zones") or [] if z.get("key")]
            pick = {}
            for z in zs:
                if z["side"] == "at":
                    pick["at"] = z
                elif z["side"] == "above" and ("above" not in pick or z["lo"] < pick["above"]["lo"]):
                    pick["above"] = z
                elif z["side"] == "below" and ("below" not in pick or z["hi"] > pick["below"]["hi"]):
                    pick["below"] = z
            m["levels"] = [{"side": s, "lo": z["lo"], "hi": z["hi"], "dist": z["dist"], "score": z["score"],
                            "families": z["families"]} for s in ("above", "at", "below") if (z := pick.get(s))]
        except Exception:
            m["levels"] = []
        out["markets"].append(m)
    out["breadth"] = breadth(conn, base)
    out["expiry"] = expiry_info(datetime.strptime(base, "%Y%m%d").date())
    return out


def breadth(conn, base: str) -> dict | None:
    """기준일 시장 폭 — 개별종목(코스피·코스닥) 오른·내린 수, 52주(250거래일) 신고가·신저가 수 (종가 기준)."""
    days = [r[0] for r in conn.execute("SELECT date FROM trading_days WHERE date<=? ORDER BY date DESC LIMIT 251", (base,))]
    if len(days) < 2 or days[0] != base:
        return None
    prev, start = days[1], days[-1]
    r = conn.execute(
        "SELECT SUM(b.close>p.close) up, SUM(b.close<p.close) dn, SUM(b.close=p.close) eq FROM daily_bars b "
        "JOIN daily_bars p ON p.code=b.code AND p.date=? WHERE b.date=? AND b.is_final=1", (prev, base)).fetchone()
    if not r or not (r["up"] or r["dn"]):
        return None
    hl = conn.execute(
        "SELECT SUM(b.close>=m.hi) nh, SUM(b.close<=m.lo) nl FROM daily_bars b JOIN ("
        " SELECT code, MAX(close) hi, MIN(close) lo, COUNT(*) n FROM daily_bars WHERE date>=? AND date<? GROUP BY code"
        ") m ON m.code=b.code AND m.n>=200 WHERE b.date=? AND b.is_final=1", (start, base, base)).fetchone()
    return {"up": r["up"] or 0, "down": r["dn"] or 0, "flat": r["eq"] or 0,
            "new_high": hl["nh"] or 0, "new_low": hl["nl"] or 0}


def _second_thu(y: int, m: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(3 - d.weekday()) % 7)
    return d + timedelta(days=7)


def expiry_info(base: date) -> dict:
    """옵션 만기 = 매달 둘째 목요일 (3·6·9·12월은 선물 동시 만기). 휴장이면 앞당겨지는 것은 반영 안 함."""
    today = datetime.now(KST).date()
    ref = max(today, base + timedelta(days=1))
    y, m = ref.year, ref.month
    nxt = _second_thu(y, m)
    if nxt < ref:
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        nxt = _second_thu(y, m)
    py, pm = (ref.year - 1, 12) if ref.month == 1 else (ref.year, ref.month - 1)
    prev = _second_thu(ref.year, ref.month) if _second_thu(ref.year, ref.month) < ref else _second_thu(py, pm)
    wd = "월화수목금토일"
    return {"next": nxt.isoformat(), "next_wd": wd[nxt.weekday()], "days": (nxt - ref).days,
            "quad": nxt.month in (3, 6, 9, 12), "prev": prev.isoformat(), "this_week": nxt.isocalendar()[:2] == ref.isocalendar()[:2]}


def facts_lines(f: dict) -> list[str]:
    """화면 '국장 상태'(TRP 계산)에 붙일 짧은 줄들 — 코스피 위주."""
    out = []
    for m in f["markets"]:
        s = (f"{m['name']} {m['close']:,.2f} ({_pct(m['chg'], 2)}) · {_streak_txt(m['streak'])} · 20일선 대비 {_pct(m['d20'])}"
             f" · 5일 {_pct(m['chg5'])}")
        out.append(s)
        if m["code"] != "KOSPI":
            continue
        best = next((x for x in m["stats"] if x["label"] == "둘 다"), None) or (m["stats"][0] if m["stats"] else None)
        if best and best.get("n"):
            a5 = f" · 5일 뒤 평균 {_pct(best['avg5'])}" if best.get("avg5") is not None else ""
            out.append(f"과거 {m['years']}년 코스피 비슷한 때({best['label']}) {best['n']}번 → 다음 날 상승 {best['up']:.0f}%{a5}")
        fl = m.get("flow")
        if fl:
            out.append(f"코스피 외국인 {_run_txt(fl['frgn_run'])}(20일 {_eok(fl['frgn20'])}) · 기관 {_run_txt(fl['orgn_run'])}(20일 {_eok(fl['orgn20'])})")
    b = f.get("breadth")
    if b:
        out.append(f"시장 폭: 상승 {b['up']:,} · 하락 {b['down']:,} · 52주 신고가 {b['new_high']} · 신저가 {b['new_low']}")
    e = f.get("expiry")
    if e:
        out.append(f"옵션 만기 {e['next'][5:].replace('-', '/')}({e['next_wd']}) D-{e['days']}" + (" · 선물 동시 만기" if e["quad"] else ""))
    return out


# ---- 화면 '국장 상태' — 숫자마다 쉬운 풀이를 붙인 줄 (2026-12-20) ----
# 줄 = {k: 이름표, v: 숫자 한 줄, n: 풀이(무슨 뜻인지), t: 색 up·down·''}

def _d20_word(v: float) -> str:
    if v is None:
        return ""
    if v >= 5:
        return "많이 올라 있음(단기 과열 쪽)"
    if v >= 2:
        return "조금 올라 있음"
    if v > -2:
        return "평소 자리"
    if v > -5:
        return "조금 빠져 있음"
    return "많이 빠져 있음(단기 과매도 쪽)"


def _day_word(c: float, k: int) -> str:
    if abs(k) >= 2:
        return f"{abs(k)}일째 {'오름' if k > 0 else '내림'}"
    if abs(c) < 0.3:
        return "거의 그대로"
    return "오름" if c > 0 else "내림"


def _plain_label(lb: str) -> str:
    """통계 조건 이름을 쉬운 말로 — '3일+ 연속 하락 뒤' → '3일 넘게 연속으로 내린 뒤'."""
    import re
    m = re.match(r"(\d+)일\+ 연속 (상승|하락) 뒤", lb)
    if m:
        return f"{m[1]}일 넘게 연속으로 {'상승한' if m[2] == '상승' else '하락한'} 뒤"
    m = re.match(r"20일선 대비 (.+)인 날", lb)
    if m:
        r = m[1]
        if r == "-2~+2%":
            return "20일 평균 가격 근처(±2% 안)였던 날"
        m2 = re.match(r"([+-]\d+)~([+-]\d+)%", r)
        if m2:
            lo, hi = int(m2[1]), int(m2[2])
            return f"20일 평균 가격보다 {min(abs(lo), abs(hi))}~{max(abs(lo), abs(hi))}% {'위' if lo >= 0 else '아래'}였던 날"
        m2 = re.match(r"([+-]?\d+)%", r)
        if m2:
            return f"20일 평균 가격보다 {abs(int(m2[1]))}% 넘게 {'위' if '이상' in r else '아래'}였던 날"
    return lb


def _odds_word(up: float) -> str:
    if up >= 60:
        return "상승한 날이 많았음"
    if up <= 40:
        return "하락한 날이 많았음"
    return "반반에 가까워 이것만으로는 방향을 알 수 없음"


def facts_view(f: dict) -> list[dict]:
    out = []
    for m in f.get("markets") or []:
        c = m["chg"]
        out.append({"k": m["name"], "t": "up" if c > 0 else ("down" if c < 0 else ""),
                    "v": f"{m['close']:,.2f} · 어제 {_pct(c, 2)} ({_day_word(c, m['streak'])})",
                    "n": f"최근 1주일 {_pct(m['chg5'])} · 20일 평균 가격(20일선)보다 {abs(m['d20']):.1f}% "
                         f"{'위' if m['d20'] >= 0 else '아래'} → {_d20_word(m['d20'])}"})
        if m["code"] != "KOSPI":
            continue
        both = next((x for x in m["stats"] if x["label"] == "둘 다" and x.get("n")), None)
        first = next((x for x in m["stats"] if x.get("n") and not x["label"].startswith("모든")), None)
        best = both or first
        base_s = next((x for x in m["stats"] if x["label"].startswith("모든") and x.get("n")), None)
        if best:
            cond = (" + ".join(_plain_label(x["label"]) for x in m["stats"][:2]) if best is both else _plain_label(best["label"]))
            base_txt = f" (모든 날 평균은 {base_s['up']:.0f}%)" if base_s else ""
            out.append({"k": "과거 통계", "t": "",
                        "v": f"비슷한 날 다음 날 코스피가 상승한 비율 {best['up']:.0f}%{base_txt}",
                        "n": f"지난 {m['years']}년 중 {cond} {best['n']:,}번 — {_odds_word(best['up'])}"})
        fl = m.get("flow")
        if fl:
            fr, orr = fl["frgn_run"], fl["orgn_run"]
            fw = (f"{abs(fr)}일째 {'사는 중' if fr > 0 else '파는 중'}" if abs(fr) >= 2 else ("어제 샀음" if fr > 0 else "어제 팔았음"))
            ow = (f"{abs(orr)}일째 {'사는 중' if orr > 0 else '파는 중'}" if abs(orr) >= 2 else ("어제 샀음" if orr > 0 else "어제 팔았음"))
            note = f"최근 20일 외국인 {_eok(fl['frgn20'])} · 기관 {_eok(fl['orgn20'])} · 개인 {_eok(fl['ind20'])} (+ 산 것, − 판 것)"
            st = fl.get("stat")
            if st and st.get("n"):
                note += f". 과거 외국인이 이렇게 {abs(fr)}일 넘게 {'산' if fr > 0 else '판'} 뒤 다음 날 상승한 비율 {st['up']:.0f}%({st['n']}번)"
            if fl["stale"]:
                note += f" — {fl['date']} 수급(기준일 수급 아직 없음)"
            out.append({"k": "코스피 수급", "t": "", "v": f"외국인 {fw} · 기관 {ow}", "n": note})
    b = f.get("breadth")
    if b and (b["up"] + b["down"]):
        r = b["up"] / (b["up"] + b["down"])
        if r >= 0.6:
            w = "상승 종목이 훨씬 많음 → 지수보다 체감이 좋은 날, 고르게 올랐음"
        elif r <= 0.4:
            w = "하락 종목이 훨씬 많음 → 지수보다 체감이 나쁜 날, 몇몇 큰 종목만 버팀"
        else:
            w = "상승·하락 종목 수가 비슷함 → 특별히 한쪽으로 쏠리지 않음"
        out.append({"k": "상승·하락 종목", "t": "", "v": f"상승 종목 {b['up']:,}개 · 하락 종목 {b['down']:,}개",
                    "n": f"코스피·코스닥 전체 종목 중 어제 상승·하락한 수 — {w}"})
        nh, nl = b["new_high"], b["new_low"]
        if nh >= nl * 2 and nh >= 20:
            w2 = "1년 최고가 종목이 훨씬 많음 → 위로 뚫는 종목이 많은 강한 장"
        elif nl >= nh * 2 and nl >= 20:
            w2 = "1년 최저가 종목이 훨씬 많음 → 아래로 밀리는 종목이 많은 약한 장"
        elif nl > nh:
            w2 = "1년 최저가 종목이 조금 더 많음 → 약한 종목이 조금 더 많음"
        else:
            w2 = "1년 최고가 종목이 조금 더 많거나 비슷함"
        out.append({"k": "신고가·신저가", "t": "", "v": f"1년 최고가 {nh}개 · 1년 최저가 {nl}개",
                    "n": f"어제 종가가 최근 1년 중 가장 높은(낮은) 종목 수 — {w2}"})
    e = f.get("expiry")
    if e:
        d = date.fromisoformat(e["next"])
        if e["days"] <= 7 or e["this_week"]:
            w = "만기 주간 — 선물·옵션을 정리하는 매매로 장 막판에 크게 흔들릴 수 있음"
        else:
            w = "아직 멀어 오늘 장에는 영향 없음"
        if e["quad"]:
            w += " · 선물도 같이 끝나는 날(쿼드러플 위칭)이라 더 크게 흔들릴 수 있음"
        out.append({"k": "옵션 만기", "t": "", "v": f"{d.month}월 {d.day}일({e['next_wd']}) · {e['days']}일 남음", "n": w})
    return out


def facts_text(f: dict) -> str:
    """{시장재료} — 국장 숫자 전부 (TRP 서버 계산)."""
    if not f["markets"]:
        return "국장 데이터 없음 — 지수 배치(코스피·코스닥 일봉)가 아직 안 돌았음"
    L = [f"국장 기준일 {f['base_date']} 종가 — TRP 서버가 우리 DB 로 계산(같은 데이터면 늘 같은 값)."]
    for m in f["markets"]:
        L.append("")
        L.append(f"[{m['name']}] {m['close']:,.2f} ({_pct(m['chg'], 2)}) · {_streak_txt(m['streak'])} · 5일 {_pct(m['chg5'])} · 20일 {_pct(m['chg20'])}")
        L.append(f"  이평 이격: 20일선 {_pct(m['d20'])} · 60일선 {_pct(m['d60'])} · 120일선 {_pct(m['d120'])} · 1년 최고 종가 대비 {_pct(m['off_hi'])}")
        if m.get("tv"):
            L.append(f"  거래대금 {m['tv'] / 1e12:.1f}조" + (f" (20일 평균의 {m['tv_x']:.1f}배)" if m.get("tv_x") else ""))
        if m.get("levels"):
            nm = {"above": "위", "at": "지금 걸침", "below": "아래"}
            L.append("  가까운 가격대 후보: " + " · ".join(
                f"{nm[z['side']]} {z['lo']:,}~{z['hi']:,}({_pct(z['dist'])}, 겹침 {z['score']} {'·'.join(z['families'])})" for z in m["levels"]))
        L.append(f"  과거 {m['years']}년 같은 상황 다음 날:")
        L += ["  " + _stat_txt(x["label"], x if x.get("n") else None) for x in m["stats"]]
        fl = m.get("flow")
        if fl:
            L.append(f"  수급(억원, {fl['date']}{' — 기준일 수급 아직 없음' if fl['stale'] else ''}): 외국인 {fl['frgn']:+,.0f} {_run_txt(fl['frgn_run'])} · 기관 {fl['orgn']:+,.0f} {_run_txt(fl['orgn_run'])} · 개인 {fl['ind']:+,.0f}")
            L.append(f"  누적: 외국인 5일 {_eok(fl['frgn5'])} · 20일 {_eok(fl['frgn20'])} · 기관 20일 {_eok(fl['orgn20'])} · 개인 20일 {_eok(fl['ind20'])}")
            if fl.get("stat"):
                L.append("  " + _stat_txt(fl["stat"]["label"], fl["stat"] if fl["stat"].get("n") else None))
        else:
            L.append("  수급: 시장 수급 없음 (시장 수급 배치 전)")
    b = f.get("breadth")
    L.append("")
    if b:
        L.append(f"[시장 폭 — 개별종목, 종가 기준] 상승 {b['up']:,} · 하락 {b['down']:,} · 보합 {b['flat']:,} · 52주 신고가 {b['new_high']} · 52주 신저가 {b['new_low']}")
    e = f["expiry"]
    L.append(f"[옵션 만기 — 매달 둘째 목요일] 다음 {e['next']}({e['next_wd']}) D-{e['days']}"
             + (" · 선물 동시 만기(쿼드러플 위칭)" if e["quad"] else "") + (" · 이번 주" if e["this_week"] else "")
             + f" / 지난 만기 {e['prev']} (휴장이면 앞당겨짐 — 서버는 반영 안 함)")
    return "\n".join(L)


# ==================== 내 종목 ({내종목}) ====================

def my_stocks(conn, base: str | None) -> list[dict]:
    rows = conn.execute(
        "SELECT t.code, t.tier, s.name, c.sector, c.industry FROM stock_tier t JOIN stocks s ON s.code=t.code "
        "LEFT JOIN stock_class c ON c.code=t.code WHERE t.tier IN ('focus','wait') ORDER BY t.tier, s.name").fetchall()
    out = []
    from .daily import _card
    for r in rows:
        th = [x["theme"] for x in conn.execute("SELECT theme FROM stock_class_themes WHERE code=? ORDER BY level, theme", (r["code"],))]
        bars = conn.execute("SELECT date, close FROM daily_bars WHERE code=? AND is_final=1 AND date<=? ORDER BY date DESC LIMIT 6",
                            (r["code"], base or "99999999")).fetchall()
        chg = (bars[0]["close"] / bars[1]["close"] - 1) * 100 if len(bars) > 1 else None
        chg5 = (bars[0]["close"] / bars[5]["close"] - 1) * 100 if len(bars) > 5 else None
        one = None
        try:
            cd = _card(conn, r["code"])
            if cd and cd["data"]:
                one = (json.loads(cd["data"]) or {}).get("oneline")
        except Exception:
            pass
        touch = []                                     # ◆ 알림 선 도달 (2026-12-31): 기준일 매일 점검에 남은 것
        if base:
            ck = conn.execute("SELECT data FROM daily_checks WHERE code=? AND base_date=?", (r["code"], base)).fetchone()
            try:
                touch = ((json.loads(ck["data"]) or {}).get("plan_pos") or {}).get("touch") or [] if ck else []
            except (ValueError, TypeError):
                touch = []
        out.append({"code": r["code"], "name": r["name"], "tier": r["tier"], "sector": r["sector"], "industry": r["industry"],
                    "themes": th, "chg": chg, "chg5": chg5, "oneline": one,
                    "touch": [f"{t.get('label') or t.get('role')}" + (f" (볼 것: {t['watch']})" if t.get("watch") else "") for t in touch]})
    return out


def my_text(items: list[dict]) -> str:
    if not items:
        return "초관심·관심 종목 없음"
    L = ["★ = 초관심, ☆ = 관심. 분류(섹터 › 업종 · 테마)는 AI 가 붙인 대략값 — 한 종목이 여러 테마에 걸칠 수 있음.",
         "◆ = 기준일에 카드의 알림 선에 닿은 종목 (매일 점검이 이미 봄) — 오늘 대응에서 그 종목을 먼저 짚는다."]
    for x in items:
        cls = " › ".join(v for v in (x["sector"], x["industry"]) if v) or "분류 없음"
        if x["themes"]:
            cls += " · " + ", ".join(x["themes"])
        ch = (f" · 기준일 {_pct(x['chg'])}" if x["chg"] is not None else "") + (f" · 5일 {_pct(x['chg5'])}" if x["chg5"] is not None else "")
        one = f" — 카드: {x['oneline']}" if x["oneline"] else ""
        L.append(f"{'★' if x['tier'] == 'focus' else '☆'} {x['name']}({x['code']}) [{cls}]{ch}{one}")
        for t in x.get("touch") or []:
            L.append(f"    ◆ 기준일 알림 선 도달: {t}")
    return "\n".join(L)


# ==================== 채점·지난 시황 ({지난시황}) ====================

def _closes(conn) -> dict:
    return {r[0]: r[1] for r in conn.execute("SELECT date, close FROM sector_bench WHERE code='KOSPI'")}


def grade(row: dict, closes: dict, days: list[str]) -> dict:
    """기준일 다음 거래일 코스피 종가로 채점. 아직 그날 데이터가 없으면 None."""
    b = row["base_date"]
    nxt = next((d for d in days if d > b), None)
    if not nxt or b not in closes:
        return {"target": None, "result": None, "actual": None, "hit": None}
    r = (closes[nxt] / closes[b] - 1) * 100
    actual = "flat" if abs(r) < FLAT_PCT else ("up" if r > 0 else "down")
    return {"target": _d(nxt), "result": round(r, 2), "actual": actual, "hit": actual == row["pred"]}


def history(conn, limit: int = 30) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        "SELECT id, base_date, pred, conf, summary, data, saved_at FROM market_briefs WHERE kind='morning' "
        "ORDER BY base_date DESC LIMIT ?", (limit,))]
    if not rows:
        return []
    closes = _closes(conn)
    days = sorted(closes)
    for r in rows:
        r.update(grade(r, closes, days))
    return rows


def score(hist: list[dict]) -> dict:
    done = [h for h in hist if h["hit"] is not None][:SCORE_DAYS]
    by = {}
    for c in CONF:
        xs = [h for h in done if h["conf"] == c]
        by[c] = {"n": len(xs), "hit": sum(1 for h in xs if h["hit"])}
    return {"n": len(done), "hit": sum(1 for h in done if h["hit"]), "by_conf": by, "days": SCORE_DAYS}


def history_text(conn) -> str:
    hist = history(conn, max(HIST_DAYS, SCORE_DAYS))
    if not hist:
        return "지난 시황 없음 (오늘이 처음)"
    sc = score(hist)
    L = []
    if sc["n"]:
        bc = " · ".join(f"자신 {CONF[c]} {v['hit']}/{v['n']}" for c, v in sc["by_conf"].items() if v["n"])
        L.append(f"채점 요약(최근 {sc['n']}번, 다음 거래일 코스피 ±{FLAT_PCT}% 안 = 보합): 맞음 {sc['hit']}/{sc['n']} ({sc['hit'] / sc['n'] * 100:.0f}%) · {bc}")
    for h in hist[:HIST_DAYS]:
        d = json.loads(h["data"] or "{}")
        res = (f"→ {h['target']} 코스피 {_pct(h['result'], 2)} = {PRED[h['actual']]}, {'맞음' if h['hit'] else '틀림'}"
               if h["hit"] is not None else "→ 아직 채점 전")
        L.append("")
        L.append(f"[{_d(h['base_date'])} 기준] 예상 {PRED[h['pred']]}(자신 {CONF[h['conf']]}) {res}")
        L.append(f"  한 줄: {h['summary']}")
        j = d.get("judge") or {}
        if j.get("text"):
            L.append(f"  판단: {j['text']}")
        for x in j.get("plan") or []:
            L.append(f"  오늘 대응: {x.get('if', '')} → {x.get('then', '')}")
        if j.get("wrong_if"):
            L.append(f"  틀렸다고 볼 조건: {j['wrong_if']}")
        if d.get("watch"):
            L.append(f"  다음에 확인할 것: {d['watch']}")
    return "\n".join(L)


# ==================== 프롬프트 ====================

GUIDE = """[고정 지시 — 아침 시황 저장 형식 (save_market)]
- 국장 숫자(연속 등락·이격·과거 통계·수급·시장 폭·옵션 만기·가격대 후보)는 위 [시장 재료]의 서버 값만 쓴다. 새로 계산하거나 지어내지 않는다.
  서버 숫자는 화면 '국장 상태'에 따로 나오므로 글에 다시 늘어놓지 않는다 — 판단에 쓰는 한두 개만 인용한다.
- 해외 숫자(world.chips)는 웹 검색으로 찾은 값만, 출처(source)와 기준 시각(at)을 함께 적는다. 못 찾으면 그 칩을 뺀다. 장 마감 전 값이면 note 에 '잠정'.
- 칸별 길이(넘으면 저장이 거부된다 — 줄여서 다시 저장):
  summary 최대 {SUM_MAX}자 · world.points 3~5개, 각 최대 {POINT_MAX}자 · korea 최대 {KOREA_MAX}자 ·
  judge.review 최대 {REVIEW_MAX}자 · judge.text 최대 {JUDGE_MAX}자 · judge.plan 2~3개(if·then 각 최대 {PLAN_MAX}자) · judge.wrong_if 최대 {PLAN_MAX}자 ·
  mine.text·outside.text 각 최대 {LINE_MAX}자
- summary 는 '~습니다'로 끝나는 자연스러운 문장 2개(예상과 이유 → 오늘 어떻게). 가운뎃점·쉼표로 재료를 늘어놓거나 명사로 끊지 않는다.
- pred = 오늘(기준일 다음 거래일) 코스피 종가 방향 하나: up(상승)·down(하락)·flat(보합, ±0.3% 안). conf = high·mid·low.
- 채점 요약에서 약했던 상황(예: 만기 주간)이 오늘과 같으면 conf 를 낮춘다.
- 지난 시황이 있으면 judge.review 에 어제 예상·조건이 어떻게 됐는지 먼저 쓴다(첫 시황이면 비움).
- mine 은 [내 종목]에 있는 종목 중 오늘 영향이 있는 것만(없으면 빈 목록), stock 은 그 목록의 이름 그대로.
- 특정 종목을 사라고 콕 집지 않는다. 시장을 대하는 태도(사볼 만한지·쉬어야 하는지)는 judge.plan 에.
- 저장은 사용자 확인 없이 save_market 으로 바로 한다."""



def start_prompt(conn) -> dict:
    from ..prompts import body
    base = base_date(conn)
    f = market_facts(conn, base)
    mine = my_stocks(conn, base)
    now = datetime.now(KST)
    vals = {"시장재료": facts_text(f), "지난시황": history_text(conn), "내종목": my_text(mine),
            "날짜": now.strftime("%Y-%m-%d") + f"({'월화수목금토일'[now.weekday()]}) {now:%H:%M}"}
    text = body("market_morning")
    for k, v in vals.items():
        text = text.replace("{" + k + "}", v)
    guide = GUIDE
    for k, v in (("SUM_MAX", SUM_MAX), ("POINT_MAX", POINT_MAX), ("KOREA_MAX", KOREA_MAX), ("REVIEW_MAX", REVIEW_MAX),
                 ("JUDGE_MAX", JUDGE_MAX), ("PLAN_MAX", PLAN_MAX), ("LINE_MAX", LINE_MAX)):
        guide = guide.replace("{" + k + "}", str(v))
    return {"base_date": _d(base), "prompt": text + "\n\n" + guide}


# ==================== 저장 ====================

CHIP = {"type": "object", "properties": {
    "name": {"type": "string", "description": "예: S&P500 · 나스닥 · 필라델피아 반도체 · 닛케이 · 대만 가권 · 원/달러 · 미 10년 금리 · WTI · 비트코인"},
    "value": {"type": "string", "description": "값 (예: 6,120.5 · 1,438원 · 4.12%)"},
    "chg": {"type": "string", "description": "등락 (예: +0.9% · -12원 · +5bp)"},
    "source": {"type": "string", "description": "출처 (사이트 이름 또는 URL)"},
    "at": {"type": "string", "description": "기준 시각 (예: 12/19 미국 종가)"},
    "note": {"type": "string", "description": "잠정 등 짧은 메모"}}, "required": ["name", "chg"]}

BRIEF_SCHEMA = {"type": "object", "properties": {
    "pred": {"type": "string", "enum": list(PRED), "description": "오늘 코스피 종가 방향 예상"},
    "conf": {"type": "string", "enum": list(CONF), "description": "자신"},
    "summary": {"type": "string", "description": f"한 줄 결론 — 무엇 때문에 → 오늘 어떻게. 완결 문장, 최대 {SUM_MAX}자"},
    "world": {"type": "object", "properties": {
        "chips": {"type": "array", "items": CHIP, "description": "밤사이 해외 숫자 (웹 검색, 6~12개)"},
        "points": {"type": "array", "description": "밤사이 세계 시장 중 국장에 닿는 것 3~5개 (중요한 순)", "items": {"type": "object", "properties": {
            "area": {"type": "string", "description": "짧은 이름표 (미국·반도체·환율·일본·중국·코인 등)"},
            "text": {"type": "string", "description": f"한 문장 — 무슨 일 → 국장에 어떤 뜻. 최대 {POINT_MAX}자"}}, "required": ["area", "text"]}}},
        "required": ["points"]},
    "korea": {"type": "string", "description": f"국장 상태 해석 — 서버 숫자 중 오늘 판단에 쓰는 한두 개와 그 뜻. 1~2문장, 최대 {KOREA_MAX}자"},
    "judge": {"type": "object", "properties": {
        "review": {"type": "string", "description": f"어제 예상·조건이 어떻게 됐나 1~2문장, 최대 {REVIEW_MAX}자 (첫 시황이면 비움)"},
        "text": {"type": "string", "description": f"왜 이 방향인가 2~3문장, 최대 {JUDGE_MAX}자"},
        "plan": {"type": "array", "description": "오늘 대응 2~3개 — 장중에 보이는 조건과 그때 할 일", "items": {"type": "object", "properties": {
            "if": {"type": "string", "description": f"조건 (예: 오전 반도체 수출 강하게 나오면) 최대 {PLAN_MAX}자"},
            "then": {"type": "string", "description": f"할 일 (예: 눌릴 때 나눠 사볼 만) 최대 {PLAN_MAX}자"}}, "required": ["if", "then"]}},
        "wrong_if": {"type": "string", "description": f"이 예상을 접을 조건 한 줄 (시각·금액·지수 가격), 최대 {PLAN_MAX}자"},
        "schedule": {"type": "array", "items": {"type": "string"}, "description": "이번 주 일정 (옵션 만기·지표·실적 등, 최대 5, 각 짧게)"}},
        "required": ["text"]},
    "mine": {"type": "array", "description": "내 종목 중 오늘 영향 있는 것만 (최대 8)", "items": {"type": "object", "properties": {
        "stock": {"type": "string", "description": "[내 종목]의 이름 그대로"},
        "effect": {"type": "string", "enum": list(EFFECT)},
        "text": {"type": "string", "description": f"이유 한 문장, 최대 {LINE_MAX}자"}}, "required": ["stock", "effect", "text"]}},
    "outside": {"type": "array", "description": "밖의 큰 이슈 (최대 4)", "items": {"type": "object", "properties": {
        "title": {"type": "string", "description": "짧은 이름표"}, "text": {"type": "string", "description": f"한 문장, 최대 {LINE_MAX}자"}},
        "required": ["title", "text"]}},
    "watch": {"type": "string", "description": "내일 아침 시황이 먼저 확인할 것 한 줄"}},
    "required": ["pred", "conf", "summary", "world", "judge"]}


def _s(v, n: int | None = None) -> str:
    s = str(v or "").strip()
    return s[:n] if n else s


def save(brief: dict, user: str | None) -> dict:
    if isinstance(brief, str):
        brief = json.loads(brief)
    if not isinstance(brief, dict):
        raise ValueError("brief 는 객체여야 함")
    pred, conf = brief.get("pred"), brief.get("conf")
    if pred not in PRED or conf not in CONF:
        raise ValueError(f"pred 는 {list(PRED)}, conf 는 {list(CONF)} 중 하나")
    summary = _s(brief.get("summary"))
    w = brief.get("world") or {}
    j = brief.get("judge") or {}
    points = [{"area": _s(x.get("area"), 12), "text": _s(x.get("text"))} for x in (w.get("points") or [])[:6]
              if isinstance(x, dict) and _s(x.get("text"))]
    plan = [{"if": _s(x.get("if")), "then": _s(x.get("then"))} for x in (j.get("plan") or [])[:4]
            if isinstance(x, dict) and _s(x.get("then"))]
    if not summary or not _s(j.get("text")) or not (points or _s(w.get("text"))):
        raise ValueError("summary · world.points · judge.text 필요")
    chk = [("summary", summary, SUM_MAX), ("korea", _s(brief.get("korea")), KOREA_MAX),   # 칸별 길이 검사 — 넘으면 거부해서 AI 가 줄여 다시 저장
           ("judge.review", _s(j.get("review")), REVIEW_MAX), ("judge.text", _s(j.get("text")), JUDGE_MAX),
           ("judge.wrong_if", _s(j.get("wrong_if")), PLAN_MAX)]
    chk += [(f"world.points[{i}]", x["text"], POINT_MAX) for i, x in enumerate(points)]
    chk += [(f"judge.plan[{i}].{k}", x[k], PLAN_MAX) for i, x in enumerate(plan) for k in ("if", "then")]
    chk += [(f"mine[{i}].text", _s(x.get("text")), LINE_MAX) for i, x in enumerate(brief.get("mine") or []) if isinstance(x, dict)]
    chk += [(f"outside[{i}].text", _s(x.get("text")), LINE_MAX) for i, x in enumerate(brief.get("outside") or []) if isinstance(x, dict)]
    long = [f"{n} {len(v)}자(최대 {m})" for n, v, m in chk if len(v) > m]
    if long:
        raise ValueError("너무 김 — 줄여서 다시 저장: " + ", ".join(long))
    wconn = db.connect()
    try:
        base = base_date(wconn)
        if not base:
            raise ValueError("국장 기준일 없음 — 지수 배치 필요")
        mine_all = {x["name"]: x for x in my_stocks(wconn, base)}
        by_code = {x["code"]: x for x in mine_all.values()}
        mine, skipped = [], []
        for m in (brief.get("mine") or [])[:8]:
            nm = _s(m.get("stock"))
            x = mine_all.get(nm) or by_code.get(nm) or next((v for k, v in mine_all.items() if nm and (nm in k or k in nm)), None)
            if not x:
                skipped.append(nm)
                continue
            mine.append({"code": x["code"], "name": x["name"], "tier": x["tier"],
                         "effect": m.get("effect") if m.get("effect") in EFFECT else "mid", "text": _s(m.get("text"), 200)})
        f = market_facts(wconn, base)
        data = {
            "world": {"chips": [{k: _s(c.get(k), 60) for k in ("name", "value", "chg", "source", "at", "note") if c.get(k)}
                                for c in (w.get("chips") or [])[:14] if isinstance(c, dict) and c.get("name")],
                      "points": points, "text": _s(w.get("text"), 600)},
            "korea": _s(brief.get("korea"), 300),
            "facts": facts_lines(f),
            "facts2": facts_view(f),
            "judge": {"review": _s(j.get("review"), 300), "text": _s(j.get("text"), 600), "plan": plan,
                      "wrong_if": _s(j.get("wrong_if"), 300),
                      "schedule": [_s(x, 120) for x in (j.get("schedule") or [])[:5] if _s(x)]},
            "mine": mine,
            "outside": [{"title": _s(o.get("title"), 40), "text": _s(o.get("text"), 300)}
                        for o in (brief.get("outside") or [])[:4] if isinstance(o, dict) and o.get("title")],
            "watch": _s(brief.get("watch"), 200),
        }
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        wconn.execute(
            "INSERT INTO market_briefs(kind, base_date, pred, conf, summary, data, saved_at, saved_by) VALUES('morning',?,?,?,?,?,?,?) "
            "ON CONFLICT(kind, base_date) DO UPDATE SET pred=excluded.pred, conf=excluded.conf, summary=excluded.summary, "
            "data=excluded.data, saved_at=excluded.saved_at, saved_by=excluded.saved_by",
            (base, pred, conf, summary, json.dumps(data, ensure_ascii=False), now, user))
        wconn.commit()
    finally:
        wconn.close()
    msg = f"아침 시황 저장 — 국장 기준일 {_d(base)}, 예상 {PRED[pred]}(자신 {CONF[conf]}), 내 종목 {len(mine)}개"
    msg += ". " + telegram_once(base)
    if skipped:
        msg += f". 내 종목 목록에 없어 뺀 이름: {', '.join(skipped)}"
    return {"saved": True, "base_date": _d(base), "mine": len(mine), "skipped": skipped, "message": msg}


def telegram_once(base: str, force: bool = False) -> str:
    """아침 시황을 텔레그램으로 (2026-12-26): 기준일마다 한 번만(다시 저장해도 또 안 보냄 — meta tele_market_<기준일>). force = 다시 보내기."""
    from .. import notify
    conn = db.connect()
    try:
        key = f"tele_market_{base}"
        if db.meta_get(conn, key) and not force:
            return "텔레그램: 이 기준일 시황은 이미 보냄"
        r = conn.execute("SELECT id FROM market_briefs WHERE kind='morning' AND base_date=?", (base,)).fetchone()
        out = notify.send_quiet(notify.market_text(conn, r["id"]) if r else None, "아침 시황")
        if out.endswith("보냄"):
            db.meta_set(conn, key, datetime.now(timezone.utc).isoformat(timespec="seconds"))
            conn.commit()
        return out
    finally:
        conn.close()


_WORDS = [("오른·내린 종목", "상승·하락 종목"), ("오른 종목과 내린 종목이 비슷함", "상승·하락 종목 수가 비슷함"),
          ("오른 종목이", "상승 종목이"), ("내린 종목이", "하락 종목이"), ("오르고 내린 수", "상승·하락한 수"),
          ("오른 비율", "상승한 비율"), ("오른 날이 많았음", "상승한 날이 많았음"), ("내린 날이 많았음", "하락한 날이 많았음"),
          ("연속으로 오른 뒤", "연속으로 상승한 뒤"), ("연속으로 내린 뒤", "연속으로 하락한 뒤"),
          (" 오른 때", " 상승한 때"), (" 내린 때", " 하락한 때")]


def words_fix(fv: list | None) -> list:
    """예전에 저장한 국장 상태·오늘 시장 줄의 오른·내린 → 상승·하락 (2026-12-26 — 화면·텔레그램이 읽을 때)."""
    import re
    out = []
    for x in fv or []:
        y = dict(x)
        for k in ("k", "v", "n"):
            t = y.get(k) or ""
            for a, b in _WORDS:
                t = t.replace(a, b)
            t = re.sub(r"오른 (종목 )?([\d,]+개)", r"상승 \1\2", t)
            t = re.sub(r"내린 (종목 )?([\d,]+개)", r"하락 \1\2", t)
            y[k] = t
        out.append(y)
    return out


# ==================== 화면 API ====================

def _view(r: dict) -> dict:
    d = json.loads(r.get("data") or "{}")
    return {"id": r["id"], "base_date": _d(r["base_date"]), "pred": r["pred"], "conf": r["conf"], "summary": r["summary"],
            "saved_at": r["saved_at"], "target": r.get("target"), "result": r.get("result"), "actual": r.get("actual"),
            "hit": r.get("hit"), **d, "facts2": words_fix(d.get("facts2")) if d.get("facts2") else None}


@router.get("/api/market/brief")
def api_brief(id: int | None = Query(None)):
    conn = db.connect(readonly=True)
    try:
        try:
            hist = history(conn, 60)
        except Exception:      # 표가 아직 없으면 (initdb 전)
            hist = []
        if not hist:
            return {"brief": None, "history": [], "score": None, "prev": None}
        cur = next((h for h in hist if h["id"] == id), None) if id else hist[0]
        if not cur:
            raise HTTPException(404, "없는 시황")
        i = hist.index(cur)
        prev = hist[i + 1] if i + 1 < len(hist) else None      # 이 시황 바로 전 = '어제 예상 채점'
        bv = _view(cur)
        if not bv.get("facts2"):      # 예전 기록 — 그날 기준으로 다시 계산해 쉬운 줄로
            try:
                bv["facts2"] = facts_view(market_facts(conn, cur["base_date"]))
            except Exception:
                pass
        return {"brief": bv,
                "prev": {k: prev[k] for k in ("base_date", "pred", "conf", "target", "result", "actual", "hit")} | {"base_date": _d(prev["base_date"])} if prev else None,
                "history": [{"id": h["id"], "base_date": _d(h["base_date"]), "pred": h["pred"], "conf": h["conf"],
                             "hit": h["hit"], "result": h["result"]} for h in hist],
                "score": score(hist)}
    finally:
        conn.close()
