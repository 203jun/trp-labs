"""가격대 성적표 (2026-12-18): 가격대 후보(backend/web/levels.py)를 과거로 돌려, 구간이 실제로 막고 받쳤는지 센다.

방법 (그날까지의 데이터만 씀 — 미래를 보지 않음):
- 종목마다 STEP 거래일마다 그날 기준 후보·구간을 계산 (밸류는 뺌 — 과거 시점 재무를 몰라서).
- 현재가 ±20% 안 구간에 다음 20거래일 안에 처음 닿으면 '시험'. (아래 구간 = 저가가 구간 윗선 이하, 위 구간 = 고가가 아랫선 이상)
- 닿은 날부터 5·20거래일:
    지킴 = 종가가 구간 밖으로 2% 넘게 나간 날이 없음 (아래 구간이면 아랫선 −2% 밑으로 마감한 날이 없음)
    튕김 = 깨지기 전에 반대쪽으로 3% 넘게 움직임 (아래 구간이면 윗선 +3% 고가)
- 기준선 = 같은 날 아무 근거 없는 가격(현재가 ±3·6·10·15%, 폭 0.5·2·4.5·8%, 진짜 구간과 안 겹치는 것)에 같은 시험.
  '나음' = 진짜 구간 지킴 % − 같은 거리·같은 폭 기준선 지킴 % (거리×폭 칸별로 맞춰 비교). 이게 + 여야 그 근거가 쓸모 있다.
  (폭을 맞추는 이유: 구간이 넓을수록 '지킴'이 저절로 쉬워짐 — 2026-12-18 첫 실행 뒤 보탬)
- 같은 날 같은 자리를 여러 기준일이 시험하면 한 번만 셈.
수급·리포트는 쌓인 기간이 짧아 표본이 적다(앞으로 쌓이며 채점). 실행: cli levels-backtest → DB 폴더 levels_backtest.json
"""
import bisect
import json
import math
import random
import time
from collections import defaultdict
from datetime import datetime

from .. import db, settings
from ..web import levels as L

WIN = 20               # 기준일 뒤 이 안에 닿아야 시험
HORIZONS = (5, 20)
BREAK = 0.02           # 구간 밖으로 이만큼 넘게 마감하면 깨짐
BOUNCE = 0.03          # 깨지기 전에 반대로 이만큼 움직이면 튕김
MAX_DIST = 20          # 현재가 ±20% 안 구간만
CTRL = (-15, -10, -6, -3, 3, 6, 10, 15)
BUCKETS = ((0, 4), (4, 8), (8, 12), (12, 20.01))
CTRL_W = (0.5, 2, 4.5, 8)                         # 기준선 폭(%) — 폭 칸(levels.width_bucket) 하나에 하나씩
WB_NAMES = ("0~1", "1~3", "3~6", "6+")


def _bucket(dist: float) -> str:
    a = abs(dist)
    for lo, hi in BUCKETS:
        if lo <= a < hi:
            return f"{lo}~{int(hi)}%"
    return ""


def _wbucket(lo: float, hi: float) -> str:
    return L.width_bucket(lo, hi)


def _test(bars: list, t: int, lo: float, hi: float, side: str):
    """기준일 t 뒤 처음 닿은 날과 지평별 (지킴, 튕김). 안 닿으면 None."""
    n = len(bars)
    j = None
    for k in range(t + 1, min(t + WIN, n - 1) + 1):
        if (side == "below" and bars[k]["low"] <= hi) or (side == "above" and bars[k]["high"] >= lo):
            j = k
            break
    if j is None:
        return None
    res = {}
    for h in HORIZONS:
        if j + h > n - 1:
            continue
        broke = bounced = False
        for k in range(j, j + h + 1):
            b = bars[k]
            if side == "below":
                if b["close"] < lo * (1 - BREAK):
                    broke = True
                    break
                if b["high"] >= hi * (1 + BOUNCE):
                    bounced = True
            else:
                if b["close"] > hi * (1 + BREAK):
                    broke = True
                    break
                if b["low"] <= lo * (1 - BOUNCE):
                    bounced = True
        res[h] = (not broke, bounced)
    return j, res


class Tally:
    """그룹 → (방향, 지평, 거리 칸, 폭 칸) → [시험 수, 지킴, 튕김]."""

    def __init__(self):
        self.d = defaultdict(lambda: [0, 0, 0])

    def add(self, group: str, side: str, h: int, bucket: str, wb: str, held: bool, bounced: bool):
        for s in (side, "all"):
            c = self.d[(group, s, h, bucket, wb)]
            c[0] += 1
            c[1] += held
            c[2] += bounced

    def get(self, group, side, h, bucket=None, wb=None):
        tot = [0, 0, 0]
        for k, c in self.d.items():
            if k[0] == group and k[1] == side and k[2] == h and (bucket is None or k[3] == bucket) \
                    and (wb is None or k[4] == wb):
                tot = [a + b for a, b in zip(tot, c)]
        return tot

    def groups(self):
        return sorted({k[0] for k in self.d})

    def lift(self, group, side, h):
        """같은 거리·같은 폭 기준선 대비 지킴 % 차이 (거리×폭 분포 맞춤). 맞는 기준선 칸이 없는 시험은 뺌."""
        n = held = exp = 0
        for k, c in self.d.items():
            if k[0] != group or k[1] != side or k[2] != h:
                continue
            base = self.d.get(("기준선", side, h, k[3], k[4]))
            if not c[0] or not base or base[0] < 30:
                continue
            n += c[0]
            held += c[1]
            exp += c[0] * base[1] / base[0]
        return (held - exp) / n * 100 if n else None


def _pick_codes(conn, sample: int, need: int, seed: int) -> list[str]:
    rows = conn.execute(
        "SELECT b.code FROM daily_bars b JOIN stocks s ON s.code=b.code WHERE b.is_final=1 "
        "AND COALESCE(s.is_suspended,0)=0 GROUP BY b.code HAVING COUNT(*)>=?", (need,)).fetchall()
    codes = sorted(r["code"] for r in rows if r["code"].endswith("0"))      # 우선주(끝자리 0 아님)는 뺌
    random.Random(seed).shuffle(codes)
    return codes[:sample]


def run(codes: list[str] | None = None, sample: int = 150, years: int = 5, step: int = 5, seed: int = 1,
        out_path: str | None = None, log=print) -> dict:
    conn = db.connect(readonly=True)
    t0 = time.time()
    need = 250 + 120
    codes = codes or _pick_codes(conn, sample, need, seed)
    tally = Tally()
    n_eval = 0
    first_date = last_date = None
    for ci, code in enumerate(codes, 1):
        bars = [dict(r) for r in conn.execute(
            "SELECT date, open, high, low, close, volume, trade_value FROM daily_bars WHERE code=? AND is_final=1 "
            "ORDER BY date DESC LIMIT ?", (code, years * 250 + 750))][::-1]
        if len(bars) < need:
            continue
        dates = [b["date"] for b in bars]
        flows = [dict(r) for r in conn.execute(
            "SELECT f.date, f.foreign_ fo, f.institution ins, b.high, b.low, b.close FROM investor_flows f "
            "JOIN daily_bars b ON b.code=f.code AND b.date=f.date WHERE f.code=? ORDER BY f.date", (code,))]
        fdates = [f["date"] for f in flows]
        reps = [dict(r) for r in conn.execute(
            "SELECT date, broker, target_price tp FROM reports WHERE code=? AND target_price>0 ORDER BY date", (code,))]
        rdates = [r["date"] for r in reps]
        earn = L.earn_dates(conn, code, "99999999")
        seen_real, seen_ctrl = set(), set()
        start = max(250, len(bars) - years * 250)
        for t in range(start, len(bars) - 6, step):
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
            last_date = d
            for z in zs:
                if z["side"] == "at" or abs(z["dist"]) > MAX_DIST:
                    continue
                r = _test(bars, t, z["lo"], z["hi"], z["side"])
                if not r:
                    continue
                j, res = r
                key = (j, z["side"], round(math.log(max(z["mid"], 1)) / 0.02))
                if key in seen_real:
                    continue
                seen_real.add(key)
                b = _bucket(z["dist"])
                wb = _wbucket(z["lo"], z["hi"])
                sc = "겹침 4+" if z["score"] >= 4 else f"겹침 {z['score']}"
                groups = {"구간 전체", sc} | {f"묶음:{f}" for f in z["families"]} | {f"종류:{k}" for k in z["kinds"]}
                if z["score"] >= 2:
                    groups.add("겹침 2+")
                for h, (held, bounced) in res.items():
                    for g in groups:
                        tally.add(g, z["side"], h, b, wb, held, bounced)
            for pct in CTRL:
                c = close * (1 + pct / 100)
                for w in CTRL_W:
                    lo, hi = c * (1 - w / 200), c * (1 + w / 200)
                    if lo <= close <= hi or any(z["lo"] * 0.99 <= hi and lo <= z["hi"] * 1.01 for z in zs):
                        continue
                    side = "above" if pct > 0 else "below"
                    r = _test(bars, t, lo, hi, side)
                    if not r:
                        continue
                    j, res = r
                    key = (j, side, round(math.log(c) / 0.02), w)
                    if key in seen_ctrl:
                        continue
                    seen_ctrl.add(key)
                    for h, (held, bounced) in res.items():
                        tally.add("기준선", side, h, _bucket(pct), _wbucket(lo, hi), held, bounced)
        if ci % 10 == 0:
            log(f"  {ci}/{len(codes)} 종목 · 기준일 {n_eval:,}개 · {time.time() - t0:.0f}초")
    conn.close()

    rows = []
    for g in tally.groups():
        for side in ("all", "below", "above"):
            for h in HORIZONS:
                n, held, bounced = tally.get(g, side, h)
                if not n:
                    continue
                lf = tally.lift(g, side, h) if g != "기준선" else None
                rows.append({"group": g, "side": side, "h": h, "n": n, "held": round(held / n * 100, 1),
                             "bounce": round(bounced / n * 100, 1), "lift": None if lf is None else round(lf, 1)})
    by_bucket = []
    for g in ("기준선", "구간 전체", "겹침 2+"):
        for h in HORIZONS:
            for lo, hi in BUCKETS:
                n, held, bounced = tally.get(g, "all", h, _bucket(lo))
                if n:
                    by_bucket.append({"group": g, "h": h, "bucket": _bucket(lo), "n": n,
                                      "held": round(held / n * 100, 1), "bounce": round(bounced / n * 100, 1)})
    by_width = []
    for g in ("기준선", "구간 전체", "겹침 1", "겹침 2+"):
        for h in HORIZONS:
            for wb in WB_NAMES:
                n, held, bounced = tally.get(g, "all", h, None, wb)
                if n:
                    by_width.append({"group": g, "h": h, "width": wb, "n": n,
                                     "held": round(held / n * 100, 1), "bounce": round(bounced / n * 100, 1)})
    # 화면용 확률 표: 방향|겹침|폭 → 20일 지킴 % (+ 같은 방향·폭 기준선). levels.compute 가 읽어 구간마다 붙임.
    prob = {}
    for side in ("below", "above"):
        for sc in ("1", "2", "3", "4+"):
            for wb in WB_NAMES + ("all",):
                w = None if wb == "all" else wb
                n20, h20, _ = tally.get(f"겹침 {sc}", side, 20, None, w)
                n5, h5, _ = tally.get(f"겹침 {sc}", side, 5, None, w)
                bn, bh, _ = tally.get("기준선", side, 20, None, w)
                if n20 and bn:
                    prob[f"{side}|{sc}|{wb}"] = {"n": n20, "held20": round(h20 / n20 * 100, 1),
                                                 "held5": round(h5 / n5 * 100, 1) if n5 else None,
                                                 "base20": round(bh / bn * 100, 1)}
    out = {"made": datetime.now().strftime("%Y-%m-%d %H:%M"), "codes": len(codes), "evals": n_eval,
           "from": first_date, "to": last_date,
           "params": {"years": years, "step": step, "seed": seed, "win": WIN, "break": BREAK, "bounce": BOUNCE,
                      "max_dist": MAX_DIST, "zone_tol": L.ZONE_TOL, "swing_tol": L.SWING_TOL},
           "rows": rows, "by_bucket": by_bucket, "by_width": by_width, "prob": prob, "seconds": round(time.time() - t0)}
    path = out_path or str(settings.DB_PATH.parent / "levels_backtest.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    out["path"] = path
    return out


def report(o: dict) -> str:
    """사람이 읽는 표."""
    R = {(r["group"], r["side"], r["h"]): r for r in o["rows"]}
    L_ = [f"가격대 성적표 — 종목 {o['codes']}개 · 기준일 {o['evals']:,}개 ({o['from']}~{o['to']}) · {o['seconds']}초",
          "시험 = 현재가 ±20% 안 구간에 20거래일 안 처음 닿음 / 지킴 = 그 뒤 종가가 구간 밖 2% 넘게 안 나감 / "
          "튕김 = 깨지기 전 반대로 3% / 나음 = 같은 거리·같은 폭 아무 가격(기준선)보다 지킴이 몇 %p 높은가", ""]

    def line(g, side="all"):
        cells = []
        for h in HORIZONS:
            r = R.get((g, side, h))
            if not r:
                cells.append(f"{'':>30}")
                continue
            lf = "" if r["lift"] is None else f"{r['lift']:+5.1f}"
            cells.append(f"{r['n']:>6,} 지킴 {r['held']:5.1f}% 튕김 {r['bounce']:5.1f}% 나음 {lf:>5}")
        return " | ".join(cells)

    head = f"{'':16} | " + " | ".join(f"{'— ' + str(h) + '거래일 —':^40}" for h in HORIZONS)
    L_.append(head)
    for g in ["기준선", "구간 전체", "겹침 1", "겹침 2", "겹침 3", "겹침 4+", "겹침 2+"]:
        if any(k[0] == g for k in R):
            L_.append(f"{g:16} | {line(g)}")
    L_.append("")
    L_.append("[아래 구간(지지) / 위 구간(저항)]")
    for g in ["기준선", "구간 전체", "겹침 2+"]:
        for side, nm in (("below", "지지"), ("above", "저항")):
            if (g, side, 5) in R:
                L_.append(f"{g + ' ' + nm:16} | {line(g, side)}")
    L_.append("")
    L_.append("[근거 묶음별 — 그 묶음이 들어간 구간]")
    fams = sorted({k[0] for k in R if k[0].startswith("묶음:")}, key=lambda g: -(R.get((g, "all", 20), {}).get("lift") or -99))
    for g in fams:
        L_.append(f"{g[3:]:16} | {line(g)}")
    L_.append("")
    L_.append("[근거 종류별 — 나음(20일) 높은 순, 시험 30번 이상]")
    kinds = [g for g in {k[0] for k in R} if g.startswith("종류:") and R.get((g, "all", 20), {}).get("n", 0) >= 30]
    kinds.sort(key=lambda g: -(R[(g, "all", 20)]["lift"] or -99))
    for g in kinds:
        L_.append(f"{g[3:]:16} | {line(g)}")
    L_.append("")
    L_.append("[거리별 지킴 % (5일/20일)]")
    B = {(b["group"], b["h"], b["bucket"]): b for b in o["by_bucket"]}
    for lo, hi in BUCKETS:
        bk = _bucket(lo)
        cells = []
        for g in ("기준선", "구간 전체", "겹침 2+"):
            v = [B.get((g, h, bk)) for h in HORIZONS]
            cells.append(f"{g} " + "/".join(f"{x['held']:.0f}%" if x else "-" for x in v)
                         + f" ({v[0]['n'] if v[0] else 0:,})")
        L_.append(f"  {bk:7} " + " · ".join(cells))
    L_.append("")
    L_.append("[구간 폭별 지킴 % (5일/20일) — 폭이 넓을수록 저절로 잘 지켜지는지]")
    W = {(b["group"], b["h"], b["width"]): b for b in o.get("by_width", [])}
    for wb in WB_NAMES:
        cells = []
        for g in ("기준선", "겹침 1", "겹침 2+"):
            v = [W.get((g, h, wb)) for h in HORIZONS]
            cells.append(f"{g} " + "/".join(f"{x['held']:.0f}%" if x else "-" for x in v)
                         + f" ({v[0]['n'] if v[0] else 0:,})")
        L_.append(f"  폭 {wb + '%':6} " + " · ".join(cells))
    L_.append("")
    L_.append(f"저장: {o.get('path', '')}")
    return "\n".join(L_)
