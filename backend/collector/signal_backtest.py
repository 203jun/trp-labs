"""신호 백테스트 (2026-12-25): 신호 탭의 신호(signals.py)가 난 뒤 주가가 시장보다 어땠나.

- 신호 = 지금 설정(signal_settings 위에 기본값)의 규칙 그대로, 그날까지 데이터로:
  추세 전환(바닥·상승·천장·하락 사이, confirm 일 연속) · 60일 최대거래 양봉·음봉·중간 · 20일·52주 신고가·신저가 ·
  동반 매수·매도(수급 약 4개월뿐) · 공시 좋음·나쁨·중간(약 4개월) · 리포트 목표가·의견(종목당 최근 20건뿐).
- 결과 = 신호 난 날(공시·리포트는 그날 또는 다음 거래일) 다음 날 시가에 샀다면 5·20·60거래일 뒤 종가 − 같은 날 대상 종목 평균 = 초과 수익 %.
- 대상 = 우선주 제외, 20일 평균 거래대금 5억 이상, 종가 1,000원 이상. 기간 = 최근 years 년. 앞 / 뒤(마지막 1년).
- t = 평균 ÷ 표준편차 × √개수 (보유 기간 겹침·같은 날 몰림은 보정 안 함 — 실제론 더 약함). 상장폐지 종목 없음(생존 편향).
실행: cli signal-backtest [--years 5] → DB 폴더 signal_backtest.json + 표 출력
"""
import bisect
import json
import math
import time
from collections import defaultdict, deque
from datetime import datetime

from .. import db, settings
from ..web import signals as S

HORIZONS = (5, 20, 60)
MIN_TV = 5e8
MIN_PRICE = 1000


class Acc:
    def __init__(self):
        self.d = defaultdict(lambda: {h: [0, 0.0, 0.0, 0, 0, 0.0, 0, 0.0] for h in HORIZONS})   # n s ss win na sa nb sb

    def add(self, key, h, ex, late):
        c = self.d[key][h]
        c[0] += 1
        c[1] += ex
        c[2] += ex * ex
        c[3] += ex > 0
        if late:
            c[6] += 1
            c[7] += ex
        else:
            c[4] += 1
            c[5] += ex

    def rows(self):
        out = {}
        for k, hs in self.d.items():
            out[k] = {}
            for h, c in hs.items():
                n = c[0]
                if not n:
                    continue
                m = c[1] / n
                sd = math.sqrt(max(0.0, c[2] / n - m * m))
                out[k][h] = {"n": n, "ex": round(m, 2), "t": round(m / sd * math.sqrt(n), 1) if sd else None,
                             "win": round(c[3] / n * 100), "early": round(c[5] / c[4], 2) if c[4] else None,
                             "late": round(c[7] / c[6], 2) if c[6] else None}
        return out


def _roll(vals, n, fn):
    """i 날 '직전 n 일'(i 제외)의 최대(fn=max)/최소 — deque 로 O(N). 모자라면 None."""
    out = [None] * len(vals)
    dq = deque()
    better = (lambda a, b: a >= b) if fn is max else (lambda a, b: a <= b)
    for i, v in enumerate(vals):
        while dq and dq[0] < i - n:
            dq.popleft()
        if i >= n:
            out[i] = vals[dq[0]]
        while dq and better(v, vals[dq[-1]]):
            dq.pop()
        dq.append(i)
    return out


def run(years: int = 5, out_path: str | None = None, log=print) -> dict:
    conn = db.connect(readonly=True)
    t0 = time.time()
    cfg = S.settings(conn)
    pp, tp = cfg["price"]["params"], cfg["trend"]["params"]
    vd, mv, sh, lg = pp["vol_days"], pp["move"], pp["short"], pp["long"]
    m1n, m2n, m3n = tp["ma"]
    conf, split, rng = tp["confirm"], tp["split"], tp["range"]
    H = max(HORIZONS)
    days = [r[0] for r in conn.execute("SELECT DISTINCT date FROM daily_bars WHERE is_final=1 ORDER BY date")]
    start_day = days[-(years * 250 + H)] if len(days) > years * 250 + H else days[0]
    load_from = days[max(0, days.index(start_day) - 400)]
    last = days[-1]
    cut = f"{int(last[:4]) - 1}{last[4:]}"
    codes = [r[0] for r in conn.execute("SELECT code FROM stocks ORDER BY code") if r[0].endswith("0")]
    day_sum = defaultdict(lambda: [[0, 0.0] for _ in HORIZONS])
    evs = []                     # (key, date, {h: ret})
    for ci, code in enumerate(codes, 1):
        rows = conn.execute("SELECT date, open, high, low, close, volume, trade_value FROM daily_bars "
                            "WHERE code=? AND is_final=1 AND date>=? ORDER BY date", (code, load_from)).fetchall()
        n = len(rows)
        if n < max(rng, m3n, lg) + 30:
            continue
        dt = [r[0] for r in rows]
        op = [r[1] or 0 for r in rows]
        hi = [r[2] or 0 for r in rows]
        lo = [r[3] or 0 for r in rows]
        cl = [r[4] or 0 for r in rows]
        vol = [r[5] or 0 for r in rows]
        tv = [r[6] or 0 for r in rows]
        pre, pt = [0.0], [0.0]
        for c in cl:
            pre.append(pre[-1] + c)
        for v in tv:
            pt.append(pt[-1] + v)
        ma = lambda i, k: (pre[i + 1] - pre[i + 1 - k]) / k
        vmax = _roll(vol, vd - 1, max)
        hs, ls_ = _roll(hi, sh, max), _roll(lo, sh, min)
        hl, ll = _roll(hi, lg, max), _roll(lo, lg, min)
        hr, lr = _roll(hi, rng - 1, max), _roll(lo, rng - 1, min)
        ok = [False] * n
        fw = [None] * n
        for i in range(n - 1):
            if dt[i] < start_day or i < 20 or cl[i] < MIN_PRICE or (pt[i + 1] - pt[i - 19]) / 20 < MIN_TV:
                continue
            e = op[i + 1]
            if e <= 0:
                continue
            f = {}
            for k, h in enumerate(HORIZONS):
                if i + h < n and cl[i + h] > 0:
                    r = (cl[i + h] / e - 1) * 100
                    f[h] = r
                    ds = day_sum[dt[i]][k]
                    ds[0] += 1
                    ds[1] += r
            if f:
                ok[i], fw[i] = True, f
        # 가격·거래
        for i in range(1, n):
            if not ok[i]:
                continue
            chg = (cl[i] / cl[i - 1] - 1) * 100 if cl[i - 1] else 0
            if vmax[i] is not None and vol[i] > vmax[i] and vol[i] > 0:
                evs.append(("vol_up" if chg >= mv else "vol_down" if chg <= -mv else "vol_mid", dt[i], fw[i]))
            long_hit = None
            if hl[i] is not None:
                if cl[i] > hl[i]:
                    long_hit = "high"
                    evs.append(("high_long", dt[i], fw[i]))
                elif cl[i] < ll[i]:
                    long_hit = "low"
                    evs.append(("low_long", dt[i], fw[i]))
            if hs[i] is not None:
                if cl[i] > hs[i] and long_hit != "high":
                    evs.append(("high_short", dt[i], fw[i]))
                elif cl[i] < ls_[i] and long_hit != "low":
                    evs.append(("low_short", dt[i], fw[i]))
        # 추세 단계 + 전환 (signals.stage 와 같은 규칙)
        cur, raws = None, []
        for i in range(m3n - 1, n):
            h_, l_ = hr[i], lr[i]
            h_ = max(h_, hi[i]) if h_ is not None else hi[i]
            l_ = min(l_, lo[i]) if l_ is not None else lo[i]
            pos = (cl[i] - l_) / (h_ - l_) * 100 if h_ > l_ else 50
            r = S._raw_stage(cl[i], ma(i, m1n), ma(i, m2n), ma(i, m3n), pos, split)
            raws.append(r)
            if cur is None:
                cur = r
            elif r != cur and len(raws) >= conf and all(x == r for x in raws[-conf:]):
                if ok[i]:
                    evs.append((f"stage_{S.STAGE_NAMES[cur]}→{S.STAGE_NAMES[r]}", dt[i], fw[i]))
                    evs.append((f"stage_to_{S.STAGE_NAMES[r]}", dt[i], fw[i]))
                cur = r
            if ok[i] and i % 5 == 0:
                evs.append((f"state_{S.STAGE_NAMES[cur]}", dt[i], fw[i]))      # 상태 (5일마다 표본)
        # 수급·공시·리포트 (데이터 짧음) — signals.py 함수 그대로
        allw = set(dt)
        idx = {d: i for i, d in enumerate(dt)}

        def at(d):
            j = bisect.bisect_left(dt, d)        # 그날 또는 다음 거래일 (공시·리포트는 장중·장 뒤일 수 있음)
            return j if j < n else None
        try:
            fl = S._flow_events(conn, code, None, cfg, allw)
        except Exception:
            fl = []
        for e in fl + S._disc_events(conn, code, None, cfg, start_day, "99999999") \
                + S._report_events(conn, code, None, cfg, start_day, "99999999"):
            j = idx.get(e["date"]) if e["key"] in ("duo_buy", "duo_sell") else at(e["date"])
            if j is not None and ok[j]:
                evs.append((e["key"], dt[j], fw[j]))
        if ci % 300 == 0:
            log(f"  {ci}/{len(codes)} 종목 · 사건 {len(evs):,} · {time.time() - t0:.0f}초")
    conn.close()
    mkt = {d: [v[0] and v[1] / v[0] for v in hs] for d, hs in day_sum.items()}
    acc = Acc()
    for key, d, f in evs:
        m = mkt.get(d)
        for k, h in enumerate(HORIZONS):
            if h in f and m and day_sum[d][k][0]:
                acc.add(key, h, f[h] - m[k], d >= cut)
    out = {"made": datetime.now().strftime("%Y-%m-%d %H:%M"), "years": years, "from": start_day, "to": last,
           "late_from": cut, "rows": acc.rows(), "seconds": round(time.time() - t0),
           "params": {"price": pp, "trend": tp}}
    path = out_path or str(settings.DB_PATH.parent / "signal_backtest.json")
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(out, fp, ensure_ascii=False, indent=1)
    out["path"] = path
    return out


NAMES = {s["key"]: s["chip"] for s in S.SIGNALS}


def report(o: dict) -> str:
    f = lambda v: "    -" if v is None else f"{v:+5.1f}"
    L = [f"신호 백테스트 — {o['from']}~{o['to']} · {o['seconds']}초 · 뒤 = {o['late_from']}~",
         "초과 = 다음 날 시가 → h일 뒤 종가, 같은 날 대상 종목 평균 대비 % · t 는 겹침 보정 안 함(실제론 더 약함) · "
         "동반 매매·공시는 약 4개월, 리포트는 종목당 최근 20건뿐", ""]
    L.append(f"{'신호':26} {'개수':>8} | {'5일':>6} {'t':>5} | {'20일':>6} {'t':>5} {'이긴%':>4} {'앞':>5} {'뒤':>5} | {'60일':>6} {'t':>5}")

    def order(k):
        g = 0 if k.startswith("state_") else 1 if k.startswith("stage_to") else 2 if k.startswith("stage_") else 3
        return (g, k)
    for k in sorted(o["rows"], key=order):
        r = o["rows"][k]
        name = NAMES.get(k, k).replace("{vol_days}", "60").replace("{short}", "20")
        a, b, c = r.get(5) or r.get("5"), r.get(20) or r.get("20"), r.get(60) or r.get("60")
        if not a:
            continue
        L.append(f"{name:26} {a['n']:8,} | {a['ex']:+6.2f} {f(a['t']):>5} | "
                 + (f"{b['ex']:+6.2f} {f(b['t']):>5} {b['win']:4d} {f(b['early']):>5} {f(b['late']):>5}" if b else " " * 36)
                 + (f" | {c['ex']:+6.2f} {f(c['t']):>5}" if c else ""))
    L.append("")
    L.append(f"저장: {o.get('path', '')}")
    return "\n".join(L)
