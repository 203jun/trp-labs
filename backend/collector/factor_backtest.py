"""효과 백테스트 (2026-12-25): 연구에서 알려진 효과들이 우리 종목(코스피·코스닥 개별종목)에서도 통했나.

시험하는 효과 (전부 그날까지의 일봉만 씀):
- 모멘텀 12-1: 1년 전 → 1달 전 등락 (최근 1달은 뺌 — 단기 반전과 섞이지 않게)
- 모멘텀 3개월: 60거래일 등락
- 52주 고점 근접: 종가 ÷ 250일 최고가 (1 = 신고가)
- 단기 반전: 5거래일 등락 (빠진 종목이 되돌리나)
- 거래 폭발: 그날 거래대금 ÷ 직전 60일 평균
- (비교용 보조지표) RSI 14, 볼린저 %B 20
방법:
- 기준일 = 거래일 STEP(5)일마다. 그날 조건을 갖춘 종목(우선주 제외, 250일 이상 일봉, 20일 평균 거래대금 MIN_TV 이상, 종가 1,000원 이상) 전부.
- 매수 = 다음 날 시가, 수익 = 5·20·60거래일 뒤 종가. 초과 수익 = 그 종목 수익 − 같은 날 모든 종목 평균(시장 몫 뺌).
- 효과마다 그날 종목을 다섯 칸(하위 20% … 상위 20%)으로 나눠 칸별 평균 초과 수익 → 날짜 평균.
  위−아래 = 상위 칸 − 하위 칸. t = 날짜별 위−아래의 평균 ÷ 표준편차 × √(독립 기간 수) (보유 기간이 겹치는 만큼 줄여 셈).
- 해마다 위−아래, 앞(마지막 1년 전) / 뒤(마지막 1년).
주의: 상장폐지 종목은 DB 에서 지워져 없다(살아남은 종목만) — 빠진 종목을 사는 효과(반전 등)는 좋게 보일 수 있다.
비용(왕복 약 0.25%)은 빼지 않음 — 위−아래가 보유 기간마다 비용보다 커야 쓸모.
실행: cli factor-backtest → DB 폴더 factor_backtest.json + 표 출력
"""
import json
import math
import time
from collections import defaultdict
from datetime import datetime

from .. import db, settings

STEP = 5
HORIZONS = (5, 20, 60)
MIN_TV = 5e8          # 20일 평균 거래대금 5억 원 이상
MIN_PRICE = 1000
NQ = 5
FACTORS = [
    ("mom12_1", "모멘텀 12-1 (1년→1달 전 등락)"),
    ("mom3", "모멘텀 3개월 (60일 등락)"),
    ("hi52", "52주 고점 근접 (종가÷250일 최고가)"),
    ("rev5", "단기 반전 (5일 등락)"),
    ("volx", "거래 폭발 (그날 거래대금÷60일 평균)"),
    ("rsi14", "RSI 14 (비교용 보조지표)"),
    ("bbp", "볼린저 %B 20 (비교용 보조지표)"),
]


def _rsi(closes: list, i: int, n: int = 14):
    up = dn = 0.0
    for k in range(i - n + 1, i + 1):
        d = closes[k] - closes[k - 1]
        if d > 0:
            up += d
        else:
            dn -= d
    if up + dn == 0:
        return 50.0
    return 100 * up / (up + dn)


def _features(b: dict, i: int) -> dict | None:
    c, h, tv = b["close"], b["high"], b["tv"]
    if c[i] < MIN_PRICE or c[i - 250] <= 0 or c[i - 60] <= 0 or c[i - 5] <= 0:
        return None
    tv20 = sum(tv[i - 19:i + 1]) / 20
    if tv20 < MIN_TV:
        return None
    tv60 = sum(tv[i - 60:i]) / 60
    w = c[i - 19:i + 1]
    ma = sum(w) / 20
    sd = math.sqrt(sum((x - ma) ** 2 for x in w) / 20)
    return {"mom12_1": c[i - 20] / c[i - 250] - 1,
            "mom3": c[i] / c[i - 60] - 1,
            "hi52": c[i] / max(h[i - 249:i + 1]),
            "rev5": c[i] / c[i - 5] - 1,
            "volx": tv[i] / tv60 if tv60 > 0 else None,
            "rsi14": _rsi(c, i),
            "bbp": (c[i] - (ma - 2 * sd)) / (4 * sd) if sd > 0 else None}


def run(years: int = 9, out_path: str | None = None, log=print) -> dict:
    conn = db.connect(readonly=True)
    t0 = time.time()
    days = [r[0] for r in conn.execute("SELECT DISTINCT date FROM daily_bars WHERE is_final=1 ORDER BY date")]
    days = days[-(years * 250 + 260 + max(HORIZONS)):]
    rebal = set(days[260::STEP])
    first = min(rebal) if rebal else None
    codes = [r[0] for r in conn.execute("SELECT code FROM stocks ORDER BY code") if r[0].endswith("0")]
    by_date = defaultdict(list)       # 기준일 → [(특징 dict, {h: 수익})]
    for ci, code in enumerate(codes, 1):
        rows = conn.execute("SELECT date, open, high, close, trade_value FROM daily_bars "
                            "WHERE code=? AND is_final=1 AND date>=? ORDER BY date",
                            (code, days[0])).fetchall()
        if len(rows) < 260 + 5:
            continue
        b = {"date": [r[0] for r in rows], "open": [r[1] or 0 for r in rows], "high": [r[2] or 0 for r in rows],
             "close": [r[3] or 0 for r in rows], "tv": [r[4] or 0 for r in rows]}
        n = len(rows)
        for i in range(250, n - 1):
            if b["date"][i] not in rebal:
                continue
            f = _features(b, i)
            if not f:
                continue
            e = b["open"][i + 1]
            if e <= 0:
                continue
            fw = {h: b["close"][i + h] / e - 1 for h in HORIZONS if i + h < n and b["close"][i + h] > 0}
            if fw:
                by_date[b["date"][i]].append((f, fw))
        if ci % 300 == 0:
            log(f"  {ci}/{len(codes)} 종목 · {time.time() - t0:.0f}초")
    conn.close()

    dates = sorted(by_date)
    last = dates[-1] if dates else "0"
    cut = f"{int(last[:4]) - 1}{last[4:]}"
    out_f = {}
    for fk, fname in FACTORS:
        res = {}
        for h in HORIZONS:
            q_sum = [0.0] * NQ
            spreads = []          # (date, 위−아래)
            q_win = [0] * NQ
            nd = 0
            for d in dates:
                xs = [(f[fk], fw[h]) for f, fw in by_date[d] if h in fw and f.get(fk) is not None]
                if len(xs) < NQ * 20:
                    continue
                mean = sum(r for _, r in xs) / len(xs)
                xs.sort(key=lambda x: x[0])
                qs = []
                for q in range(NQ):
                    part = xs[q * len(xs) // NQ:(q + 1) * len(xs) // NQ]
                    qs.append(sum(r for _, r in part) / len(part) - mean)
                for q in range(NQ):
                    q_sum[q] += qs[q]
                    q_win[q] += qs[q] > 0
                spreads.append((d, qs[-1] - qs[0]))
                nd += 1
            if not nd:
                continue
            sp = [s for _, s in spreads]
            m = sum(sp) / nd
            sd = math.sqrt(sum((s - m) ** 2 for s in sp) / max(1, nd - 1))
            n_eff = nd * STEP / h
            t = m / sd * math.sqrt(n_eff) if sd > 0 else None
            a = [s for d, s in spreads if d < cut]
            bb = [s for d, s in spreads if d >= cut]
            years_ = defaultdict(list)
            for d, s in spreads:
                years_[d[:4]].append(s)
            res[h] = {"dates": nd, "q": [round(x / nd * 100, 2) for x in q_sum],
                      "q_win": [round(x / nd * 100) for x in q_win],
                      "spread": round(m * 100, 2), "t": round(t, 1) if t is not None else None,
                      "early": round(sum(a) / len(a) * 100, 2) if a else None,
                      "late": round(sum(bb) / len(bb) * 100, 2) if bb else None,
                      "pos_rate": round(sum(1 for s in sp if s > 0) / nd * 100),
                      "by_year": {y: round(sum(v) / len(v) * 100, 2) for y, v in sorted(years_.items())}}
        out_f[fk] = {"name": fname, "h": res}
    n_obs = sum(len(v) for v in by_date.values())
    out = {"made": datetime.now().strftime("%Y-%m-%d %H:%M"), "from": dates[0] if dates else None, "to": last,
           "late_from": cut, "dates": len(dates), "obs": n_obs,
           "avg_stocks": round(n_obs / len(dates)) if dates else 0,
           "params": {"step": STEP, "horizons": HORIZONS, "min_tv": MIN_TV, "min_price": MIN_PRICE, "nq": NQ},
           "factors": out_f, "seconds": round(time.time() - t0)}
    path = out_path or str(settings.DB_PATH.parent / "factor_backtest.json")
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(out, fp, ensure_ascii=False, indent=1)
    out["path"] = path
    return out


def report(o: dict) -> str:
    f = lambda v: "    -" if v is None else f"{v:+5.2f}"
    L = [f"효과 백테스트 — 기준일 {o['dates']}개({o['from']}~{o['to']}, {STEP}일 간격) · 하루 평균 {o['avg_stocks']}종목 · {o['seconds']}초",
         "칸 = 그날 종목을 효과 값으로 다섯 등분(1 = 하위 20%, 5 = 상위 20%), 숫자 = 다음 날 시가 매수 → h일 뒤 종가, "
         "같은 날 모든 종목 평균 대비 초과 수익 % (비용 빼기 전)",
         "위−아래 = 5칸 − 1칸 · t = 2 넘으면 우연 아닐 가능성 큼 · 이긴 날 = 위−아래가 + 인 기준일 비율 · "
         f"뒤 = {o['late_from']}~", ""]
    for fk, x in o["factors"].items():
        L.append(f"[{x['name']}]")
        L.append(f"  {'':5} {'1칸':>6} {'2칸':>6} {'3칸':>6} {'4칸':>6} {'5칸':>6} | {'위−아래':>7} {'t':>5} {'이긴 날':>6} | {'앞':>6} {'뒤':>6}")
        for h, r in x["h"].items():
            L.append(f"  {str(h) + '일':5} " + " ".join(f"{v:+6.2f}" for v in r["q"])
                     + f" | {r['spread']:+7.2f} {f(r['t']):>5} {r['pos_rate']:5d}% | {f(r['early']):>6} {f(r['late']):>6}")
        r20 = x["h"].get(20) or x["h"].get("20")
        if r20:
            L.append("  20일 위−아래 해마다: " + " · ".join(f"{y} {v:+.1f}" for y, v in r20["by_year"].items()))
        L.append("")
    L.append(f"저장: {o.get('path', '')}")
    return "\n".join(L)
