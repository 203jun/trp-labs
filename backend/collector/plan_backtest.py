"""계획 백테스트 (2026-12-25): 가격대 후보로 '위 1·아래 1·아래 2' 선을 정해 사고팔았다면 벌었나.

가격대 성적표(levels_backtest.py)는 '구간 하나가 지켜졌나'를 쟀다. 이건 '그 구간들로 만든 매매 규칙이 돈이 됐나'를 잰다.
카드 계획 칸을 '현재가 위 2·아래 2 선 + 그날 손익비로 행동'으로 바꾸기 전에 근거를 보려고 만듦.

방법 (그날까지의 데이터만 씀 — 미래를 보지 않음, DB 읽기만):
- 종목마다 STEP 거래일마다 그날(t) 종가 기준으로 가격대 후보 구간 계산 (levels.bar_candidates — 밸류 제외, 참고만인 구간 제외).
  위 1 = 현재가 위 가장 가까운 구간, 아래 1 = 현재가에 걸치거나 아래 가장 가까운 구간, 아래 2 = 그다음 아래 구간.
- 매수 = 다음 날(t+1) 시가 (매일 점검이 밤에 보고 다음 날 산다고 봄).
  목표 = 위 1(가까운 저항) 또는 위 2(그다음 저항) 하단에 지정가 매도 — 두 가지를 따로 잰다(시가가 이미 위면 시가). 손절 = 종가가 손절 구간 하단 −2% 아래로 마감하면 그 종가.
  손절 구간 = 아래 1(가까운 손절) 또는 아래 2(무효선) — 두 가지를 따로 잰다.
  둘 다 안 나면 관점별 기간(단기 10 · 스윙 40 · 중장기 120거래일) 마지막 날 종가에 판다.
- 손익비(매수 때) = (목표 − 매수가) ÷ (매수가 − 손절선). 손익비 칸별로 결과를 본다 — '손익비가 높을 때 사면 나았나'.
- 수익 = 비용(왕복 COST) 뺀 %.
- 비교 1 '아무 날 보유' = 같은 기준일들에 다음 날 시가에 사서 기간 끝 종가에 판 수익 (시장·종목이 그냥 오른 몫).
- 비교 2 '같은 폭 아무 선' = 거래마다 손절·목표 거리(%)를 그대로 두고, 다른 무작위 종목·날짜에 같은 규칙을 적용한 수익.
  '나음' = 진짜 거래 평균 수익 − 비교 2 평균 수익. 이게 + 여야 '그 가격대가 쓸모 있었다'.
  (손절·목표 거리만 같으면 무작위 가격에서도 승률은 저절로 맞춰지므로, 거리 맞춘 비교가 핵심)
- 기간 나눔: 마지막 1년(뒤) vs 그 전(앞) — 앞에서 좋고 뒤에서도 좋아야 믿을 만.
주의: 기준일이 5일 간격이라 같은 선으로 이어진 거래가 겹친다(표본 수가 실제 독립 거래보다 많아 보임).
실행: cli plan-backtest → DB 폴더 plan_backtest.json + 표 출력
"""
import bisect
import json
import random
import time
from collections import defaultdict
from datetime import datetime

from .. import db, settings
from ..web import levels as L

VIEWS = (("단기", 10), ("스윙", 40), ("중장기", 120))
STOPS = (("아래1", 0), ("아래2", 1))   # 손절 구간 = 아래 몇 번째
TARGETS = (("위1", 0), ("위2", 1))     # 목표 구간 = 위 몇 번째
BREAK = 0.02           # 손절 = 손절 구간 하단에서 이만큼 더 아래 종가
COST = 0.25            # 왕복 비용 % (수수료 + 거래세)
RR_BUCKETS = ((0, 0.5), (0.5, 1), (1, 1.5), (1.5, 2), (2, 3), (3, 1e9))
MAX_H = max(h for _, h in VIEWS)


def _rr_name(rr: float) -> str:
    for lo, hi in RR_BUCKETS:
        if lo <= rr < hi:
            return f"{lo:g}~{hi:g}" if hi < 1e9 else f"{lo:g}+"
    return "?"


RR_NAMES = [_rr_name(lo) for lo, _ in RR_BUCKETS]


def _lines(zs: list[dict], close: float):
    """[위 1, 위 2], [아래 1, 아래 2] — 참고만인 구간은 뺌."""
    zs = [z for z in zs if not z.get("ref_only")]
    above = sorted([z for z in zs if z["side"] == "above"], key=lambda z: z["lo"])
    below = sorted([z for z in zs if z["side"] in ("below", "at")], key=lambda z: -z["hi"])
    return above[:2], below[:2]


def simulate(bars: list, t: int, h: int, stop: float, target: float):
    """t+1 시가 매수 → (결과, 수익 %, 보유 일수). 매수 시가가 이미 손절선 아래·목표 위면 None (안 삼)."""
    if t + h >= len(bars):
        return None
    entry = bars[t + 1]["open"]
    if not entry or entry <= stop or entry >= target:
        return None
    for k in range(t + 1, t + h + 1):
        b = bars[k]
        if k > t + 1 and b["open"] >= target:
            return "목표", (b["open"] / entry - 1) * 100 - COST, k - t
        if b["high"] >= target:
            return "목표", (target / entry - 1) * 100 - COST, k - t
        if b["close"] < stop:
            return "손절", (b["close"] / entry - 1) * 100 - COST, k - t
    return "기간끝", (bars[t + h]["close"] / entry - 1) * 100 - COST, h


class Agg:
    def __init__(self):
        self.d = defaultdict(lambda: {"n": 0, "ret": 0.0, "ctrl": 0.0, "nc": 0, "win": 0, "목표": 0, "손절": 0,
                                      "기간끝": 0, "days": 0, "ret_a": 0.0, "n_a": 0, "ret_b": 0.0, "n_b": 0,
                                      "ctrl_a": 0.0, "nc_a": 0, "ctrl_b": 0.0, "nc_b": 0})

    def add(self, key, tr):
        c = self.d[key]
        c["n"] += 1
        c["ret"] += tr["ret"]
        c["win"] += tr["ret"] > 0
        c[tr["out"]] += 1
        c["days"] += tr["days"]
        p = "b" if tr["late"] else "a"
        c[f"ret_{p}"] += tr["ret"]
        c[f"n_{p}"] += 1
        if tr.get("ctrl") is not None:
            c["ctrl"] += tr["ctrl"]
            c["nc"] += 1
            c[f"ctrl_{p}"] += tr["ctrl"]
            c[f"nc_{p}"] += 1

    def row(self, key):
        c = self.d.get(key)
        if not c or not c["n"]:
            return None
        n = c["n"]
        avg = lambda s, k: round(c[s] / c[k], 2) if c[k] else None
        r = {"n": n, "avg": round(c["ret"] / n, 2), "win": round(c["win"] / n * 100, 1),
             "target": round(c["목표"] / n * 100, 1), "stop": round(c["손절"] / n * 100, 1),
             "timeout": round(c["기간끝"] / n * 100, 1), "days": round(c["days"] / n, 1),
             "ctrl": avg("ctrl", "nc"), "avg_a": avg("ret_a", "n_a"), "avg_b": avg("ret_b", "n_b"),
             "n_a": c["n_a"], "n_b": c["n_b"]}
        r["lift"] = round(r["avg"] - r["ctrl"], 2) if r["ctrl"] is not None else None
        ca, cb = avg("ctrl_a", "nc_a"), avg("ctrl_b", "nc_b")
        r["lift_a"] = round(r["avg_a"] - ca, 2) if r["avg_a"] is not None and ca is not None else None
        r["lift_b"] = round(r["avg_b"] - cb, 2) if r["avg_b"] is not None and cb is not None else None
        return r


def _pick_codes(conn, sample: int, need: int, seed: int) -> list[str]:
    rows = conn.execute(
        "SELECT b.code FROM daily_bars b JOIN stocks s ON s.code=b.code WHERE b.is_final=1 "
        "AND COALESCE(s.is_suspended,0)=0 GROUP BY b.code HAVING COUNT(*)>=?", (need,)).fetchall()
    codes = sorted(r["code"] for r in rows if r["code"].endswith("0"))      # 우선주는 뺌
    random.Random(seed).shuffle(codes)
    return codes[:sample]


def run(codes: list[str] | None = None, sample: int = 150, years: int = 5, step: int = 5, seed: int = 1,
        out_path: str | None = None, log=print) -> dict:
    conn = db.connect(readonly=True)
    t0 = time.time()
    need = 250 + 250
    codes = codes or _pick_codes(conn, sample, need, seed)
    rng = random.Random(seed)
    all_bars: list[list] = []
    trades: list[dict] = []
    holds = defaultdict(list)          # 관점 → [(date, 수익)]
    points: list[tuple] = []           # (종목 번호, t) — 비교 2 무작위 자리
    n_eval = 0
    first_date = last_date = None
    for ci, code in enumerate(codes, 1):
        bars = [dict(r) for r in conn.execute(
            "SELECT date, open, high, low, close, volume, trade_value FROM daily_bars WHERE code=? AND is_final=1 "
            "ORDER BY date DESC LIMIT ?", (code, years * 250 + 750 + MAX_H))][::-1]
        if len(bars) < need:
            continue
        bi = len(all_bars)
        all_bars.append(bars)
        dates = [b["date"] for b in bars]
        flows = [dict(r) for r in conn.execute(
            "SELECT f.date, f.foreign_ fo, f.institution ins, b.high, b.low, b.close FROM investor_flows f "
            "JOIN daily_bars b ON b.code=f.code AND b.date=f.date WHERE f.code=? ORDER BY f.date", (code,))]
        fdates = [f["date"] for f in flows]
        reps = [dict(r) for r in conn.execute(
            "SELECT date, broker, target_price tp FROM reports WHERE code=? AND target_price>0 ORDER BY date", (code,))]
        rdates = [r["date"] for r in reps]
        earn = L.earn_dates(conn, code, "99999999")
        start = max(250, len(bars) - years * 250 - MAX_H)
        for t in range(start, len(bars) - 2, step):
            d = dates[t]
            close = bars[t]["close"]
            if close <= 0:
                continue
            fi = bisect.bisect_right(fdates, d)
            ri = bisect.bisect_right(rdates, d)
            cands = L.bar_candidates(bars[max(0, t - 749):t + 1], flows[max(0, fi - L.FLOW_DAYS):fi],
                                     reps[:ri][::-1], earn)
            zs = L.zones(L.in_range(cands, close), close)
            n_eval += 1
            first_date = first_date or d
            last_date = max(last_date or d, d)
            points.append((bi, t))
            for vname, h in VIEWS:
                if t + h < len(bars) and bars[t + 1]["open"]:
                    holds[vname].append((d, (bars[t + h]["close"] / bars[t + 1]["open"] - 1) * 100 - COST))
            above, below = _lines(zs, close)
            if not above or not below:
                continue
            for (sname, si), (tname, ti) in [(a, b) for a in STOPS for b in TARGETS]:
                if si >= len(below) or ti >= len(above):
                    continue
                s, r1 = below[si], above[ti]
                stop = s["lo"] * (1 - BREAK)
                target = r1["lo"]
                for vname, h in VIEWS:
                    res = simulate(bars, t, h, stop, target)
                    if not res:
                        continue
                    out, ret, days = res
                    entry = bars[t + 1]["open"]
                    trades.append({"view": vname, "h": h, "stop_by": sname, "target_by": tname, "date": d, "out": out, "ret": ret,
                                   "days": days, "rr": (target - entry) / (entry - stop),
                                   "stop_pct": stop / entry - 1, "target_pct": target / entry - 1,
                                   "r1_score": r1["score"], "s_score": s["score"]})
        if ci % 10 == 0:
            log(f"  {ci}/{len(codes)} 종목 · 기준일 {n_eval:,}개 · 거래 {len(trades):,} · {time.time() - t0:.0f}초")
    conn.close()

    # 기간 나눔: 마지막 1년(뒤)
    cut = f"{int(last_date[:4]) - 1}{last_date[4:]}" if last_date else "99999999"
    # 비교 2: 거래마다 같은 손절·목표 거리로 무작위 자리에서 같은 규칙
    for tr in trades:
        tr["late"] = tr["date"] >= cut
        for _ in range(5):                      # 기간이 모자란 자리면 다시 뽑기
            bi, t = points[rng.randrange(len(points))]
            b = all_bars[bi]
            if t + tr["h"] >= len(b) or not b[t + 1]["open"]:
                continue
            e = b[t + 1]["open"]
            res = simulate(b, t, tr["h"], e * (1 + tr["stop_pct"]) * 0.9999, e * (1 + tr["target_pct"]) * 1.0001)
            if res:
                tr["ctrl"] = res[1]
                break

    agg = Agg()
    for tr in trades:
        base = (tr["view"], tr["stop_by"], tr["target_by"])
        r1 = "목표 겹침 3+" if tr["r1_score"] >= 3 else f"목표 겹침 {tr['r1_score']}"
        s = "손절 겹침 3+" if tr["s_score"] >= 3 else f"손절 겹침 {tr['s_score']}"
        for g in ("전체", f"손익비 {_rr_name(tr['rr'])}", r1, s,
                  "손익비 1.5+ · 둘 다 겹침 2+" if tr["rr"] >= 1.5 and tr["r1_score"] >= 2 and tr["s_score"] >= 2 else None):
            if g:
                agg.add(base + (g,), tr)
    rows = []
    for key in sorted(agg.d):
        r = agg.row(key)
        if r:
            rows.append({"view": key[0], "stop_by": key[1], "target_by": key[2], "group": key[3], **r})
    hold = {}
    for vname, _ in VIEWS:
        xs = holds[vname]
        if xs:
            a = [x for d, x in xs if d < cut]
            b = [x for d, x in xs if d >= cut]
            hold[vname] = {"n": len(xs), "avg": round(sum(x for _, x in xs) / len(xs), 2),
                           "win": round(sum(1 for _, x in xs if x > 0) / len(xs) * 100, 1),
                           "avg_a": round(sum(a) / len(a), 2) if a else None,
                           "avg_b": round(sum(b) / len(b), 2) if b else None}
    out = {"made": datetime.now().strftime("%Y-%m-%d %H:%M"), "codes": len(all_bars), "evals": n_eval,
           "trades": len(trades), "from": first_date, "to": last_date, "late_from": cut,
           "params": {"years": years, "step": step, "seed": seed, "views": dict(VIEWS), "break": BREAK, "cost": COST},
           "rows": rows, "hold": hold, "seconds": round(time.time() - t0)}
    path = out_path or str(settings.DB_PATH.parent / "plan_backtest.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    out["path"] = path
    return out


def report(o: dict) -> str:
    R = {(r["view"], r["stop_by"], r["target_by"], r["group"]): r for r in o["rows"]}
    f = lambda v: "   -  " if v is None else f"{v:+6.2f}"
    L_ = [f"계획 백테스트 — 종목 {o['codes']}개 · 기준일 {o['evals']:,}개 · 거래 {o['trades']:,} "
          f"({o['from']}~{o['to']}, 뒤 = {o['late_from']}~) · {o['seconds']}초",
          "매수 = 다음 날 시가 / 목표 = 목표 구간 하단 / 손절 = 손절 구간 하단 −2% 종가 / 수익 = 비용 "
          f"{o['params']['cost']}% 뺀 평균 % / 비교 = 같은 손절·목표 거리로 무작위 종목·날짜 / 나음 = 평균 − 비교",
          ""]
    L_.append("[아무 날 보유 — 다음 날 시가에 사서 기간 끝 종가]")
    for v, x in o["hold"].items():
        L_.append(f"  {v:4} {x['n']:>7,}번 평균 {f(x['avg'])}% · 오른 비율 {x['win']:.0f}% · 앞 {f(x['avg_a'])} / 뒤 {f(x['avg_b'])}")
    head = (f"  {'':26} {'거래':>7} {'평균':>6} {'비교':>6} {'나음':>6} | {'목표':>4} {'손절':>4} {'기간끝':>4} "
            f"{'이김':>4} {'일수':>5} | {'앞 나음':>7} {'뒤 나음':>7} {'뒤 거래':>6}")
    groups = (["전체"] + [f"손익비 {n}" for n in RR_NAMES] + ["손익비 1.5+ · 둘 다 겹침 2+"]
              + [f"목표 겹침 {s}" for s in ("1", "2", "3+")] + [f"손절 겹침 {s}" for s in ("1", "2", "3+")])
    for vname, h in VIEWS:
      for tname, _ in TARGETS:
        for sname, _ in STOPS:
            L_ += ["", f"[{vname} {h}일 · 목표 = {tname} · 손절 = {sname}{' (가까운 손절)' if sname == '아래1' else ' (무효선)'}]", head]
            for g in groups:
                r = R.get((vname, sname, tname, g))
                if not r:
                    continue
                L_.append(f"  {g:26} {r['n']:>7,} {f(r['avg'])} {f(r['ctrl'])} {f(r['lift'])} | "
                          f"{r['target']:4.0f}% {r['stop']:4.0f}% {r['timeout']:4.0f}% {r['win']:4.0f}% {r['days']:5.1f} | "
                          f"{f(r['lift_a']):>7} {f(r['lift_b']):>7} {r['n_b']:>6,}")
    L_ += ["", f"저장: {o.get('path', '')}"]
    return "\n".join(L_)
