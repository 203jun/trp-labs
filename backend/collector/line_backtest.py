"""선 백테스트 (2026-12-25): 매일 점검 판정을 '계획 선(위 1·아래 1…)'으로 할까 '이평선(20·60·120일)'으로 할까.

같은 종목·같은 기간에서 두 가지 선의 사건을 똑같이 잰다 (그날까지의 데이터만, DB 읽기만):
- 사건 (종가 기준, 전날은 아니고 오늘 처음 그렇게 된 날만):
  돌파 = 선 위로 마감 · 이탈 = 선 아래로 마감 · 위 근접 = 선 아래 3% 안(또는 구간 안)으로 올라옴 · 아래 근접 = 선 위 3% 안(또는 구간 안)으로 내려옴.
- 계획 선 = plan.auto_pick (서버가 카드에 고르는 것과 같은 방법, 밸류 제외) — 5거래일마다 다시 고르고 그 사이엔 고정(주간 갱신과 같음).
  이평선 = 그날 이평(매일 움직임).
- 결과 = 다음 날 시가에 샀다면 5·20거래일 뒤 종가 수익 − 같은 날 표본 전체 평균(시장 몫 뺌) = 초과 수익 %.
  이어짐 = 돌파 뒤 h일 뒤에도 선 위(이탈은 아래) 비율 — 판정이 '맞는 쪽'을 가리켰나.
- 표본 = 무작위 150종목(우선주 제외), 최근 5년. 앞 / 뒤(마지막 1년) 나눔.
읽는 법: 초과 수익이 ±0.3% 안이면 비용(왕복 0.25%)을 생각하면 의미 없음. 사건 뒤 같은 방향(돌파 → +, 이탈 → −)이면 추세, 반대면 되돌림.
실행: cli line-backtest → DB 폴더 line_backtest.json + 표 출력
"""
import bisect
import json
import math
import time
from collections import defaultdict
from datetime import datetime

from .. import db, settings
from ..web import levels as L
from ..web import plan as P
from .plan_backtest import _pick_codes

HORIZONS = (5, 20)
NEAR = 0.03
MAS = (20, 60, 120)
STEP = 5


def _ev_line(prev: float, cur: float, lo: float, hi: float, side: str) -> str | None:
    """선(구간 lo~hi) 하나에 대해 오늘 처음 생긴 사건. side = 위 선(above)·아래 선(below) — 근접 방향을 정함."""
    if prev <= hi < cur:
        return "돌파"
    if prev >= lo > cur:
        return "이탈"
    if side == "above":
        inn = lambda x: lo * (1 - NEAR) <= x <= hi
        return "위 근접" if inn(cur) and not inn(prev) and prev < cur else None
    inn = lambda x: lo <= x <= hi * (1 + NEAR)
    return "아래 근접" if inn(cur) and not inn(prev) and prev > cur else None


class Acc:
    def __init__(self):
        self.d = defaultdict(lambda: {h: {"n": 0, "s": 0.0, "ss": 0.0, "win": 0, "cont": 0, "a": [0, 0.0], "b": [0, 0.0]}
                                      for h in HORIZONS})

    def add(self, key, h, ex, cont, late):
        c = self.d[key][h]
        c["n"] += 1
        c["s"] += ex
        c["ss"] += ex * ex
        c["win"] += ex > 0
        c["cont"] += bool(cont)
        p = c["b" if late else "a"]
        p[0] += 1
        p[1] += ex

    def rows(self):
        out = {}
        for k, hs in self.d.items():
            out[k] = {}
            for h, c in hs.items():
                n = c["n"]
                if not n:
                    continue
                m = c["s"] / n
                sd = math.sqrt(max(0.0, c["ss"] / n - m * m))
                out[k][h] = {"n": n, "ex": round(m, 2), "t": round(m / sd * math.sqrt(n), 1) if sd else None,
                             "win": round(c["win"] / n * 100), "cont": round(c["cont"] / n * 100),
                             "early": round(c["a"][1] / c["a"][0], 2) if c["a"][0] else None,
                             "late": round(c["b"][1] / c["b"][0], 2) if c["b"][0] else None}
        return out


def run(sample: int = 150, years: int = 5, seed: int = 1, out_path: str | None = None, log=print) -> dict:
    conn = db.connect(readonly=True)
    t0 = time.time()
    codes = _pick_codes(conn, sample, 500, seed)
    H = max(HORIZONS)
    stocks = []
    for code in codes:
        bars = [dict(r) for r in conn.execute(
            "SELECT date, open, high, low, close, volume, trade_value FROM daily_bars WHERE code=? AND is_final=1 "
            "ORDER BY date DESC LIMIT ?", (code, years * 250 + 750 + H))][::-1]
        if len(bars) >= 500:
            stocks.append((code, bars))
    # 같은 날 표본 평균 (시장 몫)
    day_sum = defaultdict(lambda: {h: [0, 0.0] for h in HORIZONS})
    fwd_all = []
    for code, bars in stocks:
        fw = {}
        for t in range(len(bars) - 1):
            e = bars[t + 1]["open"]
            if not e:
                continue
            for h in HORIZONS:
                if t + h < len(bars) and bars[t + h]["close"]:
                    r = (bars[t + h]["close"] / e - 1) * 100
                    fw[(t, h)] = r
                    ds = day_sum[bars[t]["date"]][h]
                    ds[0] += 1
                    ds[1] += r
        fwd_all.append(fw)
    mkt = {d: {h: v[h][1] / v[h][0] for h in HORIZONS if v[h][0]} for d, v in day_sum.items()}
    last = max(b[-1]["date"] for _, b in stocks)
    cut = f"{int(last[:4]) - 1}{last[4:]}"
    acc = Acc()
    n_days = 0

    def record(key, bars, fw, t, cont_fn):
        d = bars[t]["date"]
        for h in HORIZONS:
            r = fw.get((t, h))
            m = mkt.get(d, {}).get(h)
            if r is None or m is None:
                continue
            acc.add(key, h, r - m, cont_fn(t + h), d >= cut)

    for si, ((code, bars), fw) in enumerate(zip(stocks, fwd_all), 1):
        closes = [b["close"] for b in bars]
        start = max(250, len(bars) - years * 250 - H)
        # 이평 (누적합)
        cs = [0.0]
        for c in closes:
            cs.append(cs[-1] + c)
        ma = {n: [None if i + 1 < n else (cs[i + 1] - cs[i + 1 - n]) / n for i in range(len(closes))] for n in MAS}
        flows = [dict(r) for r in conn.execute(
            "SELECT f.date, f.foreign_ fo, f.institution ins, b.high, b.low, b.close FROM investor_flows f "
            "JOIN daily_bars b ON b.code=f.code AND b.date=f.date WHERE f.code=? ORDER BY f.date", (code,))]
        fdates = [f["date"] for f in flows]
        reps = [dict(r) for r in conn.execute(
            "SELECT date, broker, target_price tp FROM reports WHERE code=? AND target_price>0 ORDER BY date", (code,))]
        rdates = [r["date"] for r in reps]
        earn = L.earn_dates(conn, code, "99999999")
        lines = []
        for t in range(start, len(bars) - 1):
            n_days += 1
            # 모든 날 (비교 기준)
            record("모든 날", bars, fw, t, lambda k: False)
            prev, cur = closes[t - 1], closes[t]
            if not prev or not cur:
                continue
            # 이평선
            for n in MAS:
                a, b = ma[n][t - 1], ma[n][t]
                if a is None or b is None:
                    continue
                # 이평 위/아래 판단은 어제 위치로: 어제 위면 '아래 선'(받칠 곳), 아래면 '위 선'(막힐 곳)
                side = "below" if prev >= a else "above"
                ev = None
                if prev <= a and cur > b:
                    ev = "돌파"
                elif prev >= a and cur < b:
                    ev = "이탈"
                elif side == "above" and b * (1 - NEAR) <= cur <= b and not (a * (1 - NEAR) <= prev):
                    ev = "위 근접"
                elif side == "below" and b <= cur <= b * (1 + NEAR) and not (prev <= a * (1 + NEAR)):
                    ev = "아래 근접"
                if ev:
                    up = ev in ("돌파", "아래 근접")
                    mk = ma[n]
                    record(f"이평 {n}일 · {ev}", bars, fw, t,
                           lambda k, mk=mk, up=up, ev=ev: k < len(closes) and mk[k] is not None and (
                               (closes[k] > mk[k]) if ev in ("돌파", "아래 근접") else (closes[k] < mk[k])))
            # 계획 선 (5일마다 다시 고름, 그날 종가 기준 — 다음 날부터 사건을 봄)
            if (t - start) % STEP == 0:
                fi = bisect.bisect_right(fdates, bars[t]["date"])
                ri = bisect.bisect_right(rdates, bars[t]["date"])
                cands = L.bar_candidates(bars[max(0, t - 749):t + 1], flows[max(0, fi - L.FLOW_DAYS):fi],
                                         reps[:ri][::-1], earn)
                zs = L.zones(L.in_range(cands, cur), cur)
                lv = {"zones": zs, "close": cur, "base_date": bars[t]["date"], "candidates": []}
                new_lines = P.auto_pick(lv) if zs else []
                lines_next = new_lines
            else:
                lines_next = None
            for x in lines:
                ev = _ev_line(prev, cur, x["lo"], x["hi"], P.ROLES[x["role"]])
                if not ev:
                    continue
                lo, hi = x["lo"], x["hi"]
                good = ev in ("돌파", "아래 근접")
                record(f"계획 {x['role']} · {ev}", bars, fw, t,
                       lambda k, lo=lo, hi=hi, good=good: k < len(closes) and ((closes[k] > hi) if good else (closes[k] < lo)))
            if lines_next is not None:
                lines = lines_next
        if si % 25 == 0:
            log(f"  {si}/{len(stocks)} 종목 · {time.time() - t0:.0f}초")
    conn.close()
    out = {"made": datetime.now().strftime("%Y-%m-%d %H:%M"), "stocks": len(stocks), "years": years, "to": last,
           "late_from": cut, "days": n_days, "rows": acc.rows(), "seconds": round(time.time() - t0)}
    path = out_path or str(settings.DB_PATH.parent / "line_backtest.json")
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(out, fp, ensure_ascii=False, indent=1)
    out["path"] = path
    return out


def report(o: dict) -> str:
    f = lambda v: "    -" if v is None else f"{v:+5.2f}"
    L_ = [f"선 백테스트 — {o['stocks']}종목 · {o['years']}년(~{o['to']}) · {o['seconds']}초",
          "초과 = 다음 날 시가 → h일 뒤 종가, 같은 날 표본 평균 대비 % · 이어짐 = h일 뒤에도 사건 방향 쪽(돌파·아래 근접 = 선 위, 이탈·위 근접 = 선 아래)",
          f"t = 2 넘으면 우연 아닐 가능성 큼(보유 기간 겹침은 보정 안 함 — 실제론 더 약함) · 뒤 = {o['late_from']}~", ""]
    order = lambda k: (0 if k == "모든 날" else 1 if k.startswith("이평") else 2, k)
    L_.append(f"{'사건':24} {'h':>3} {'개수':>7} {'초과%':>6} {'t':>5} {'이긴%':>5} {'이어짐%':>6} | {'앞':>6} {'뒤':>6}")
    for k in sorted(o["rows"], key=order):
        for h, r in o["rows"][k].items():
            L_.append(f"{k:24} {h:>3} {r['n']:7,} {r['ex']:+6.2f} {f(r['t']):>5} {r['win']:5d} {r['cont']:6d} | {f(r['early']):>6} {f(r['late']):>6}")
    L_.append("")
    L_.append(f"저장: {o.get('path', '')}")
    return "\n".join(L_)
