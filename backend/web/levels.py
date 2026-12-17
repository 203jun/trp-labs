"""가격대 후보 (2026-12-17): 카드 '계획' 칸의 재료. 저장 없이 DB 로 그때그때 계산(신호 칩과 같은 방식).

AI 는 가격을 만들지 않는다 — 서버가 정해진 공식으로 후보를 계산하고(같은 데이터면 늘 같은 숫자),
카드 만들 때 AI 는 이 중에서 골라 이름(관심·저항·과열…)과 이유만 붙인다(저장 때 후보 ±2% 밖이면 거부 — 2단계).

후보 묶음(family) — 가까운 후보끼리 묶은 '구간'의 겹침 수 = 서로 다른 묶음 수:
- 차트   : 여러 번 닿은 고점·저점(스윙, 3% 안에 2번 이상), 250일·3년 고가·저가, 120일 최대 거래일의 저가·고가
- 매물대 : 최근 250일 가격대별 거래대금(일봉의 고가~저가에 고르게 나눔 — 근사), 상위 마디
- 이평   : 120일·240일 이동평균
- 수급   : 외국인·기관이 최근 60거래일 중 순매수한 날의 평균 가격(그 기간 순매수 합이 + 일 때만)
- 밸류   : 지금 주당순자산 × 과거 연말 PBR(최저·중간·최고, PBR 1배) · 다음 해 예상 EPS × 과거 연말 PER
- 리포트 : 최근 90일 증권사별 최신 목표가의 최저·중간, 목표가를 내린 증권사의 새 목표가
화면: 종목상세 '가격대 후보'(stock/levels.js, /api/stocks/{code}/levels).
"""
import json
import re
import statistics
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter

from .. import db

router = APIRouter()
KST = timezone(timedelta(hours=9))

PIVOT_W = 5            # 스윙: 앞뒤 5거래일 중 가장 높은(낮은) 날
SWING_TOL = 0.03       # 스윙 고점·저점을 같은 자리로 보는 폭
ZONE_TOL = 0.025       # 후보를 한 구간으로 묶는 폭 (구간 평균 대비)
RANGE = (0.5, 2.0)     # 현재가 대비 이 범위 밖 후보는 버림
VP_BINS = 40
VP_DAYS = 250
FLOW_DAYS = 60
MIN_YEARS = 3          # 밸류 띠에 필요한 연말 수

FAMILY_ORDER = ["차트", "매물대", "수급", "밸류", "리포트", "이평"]


def _d(s: str) -> str:
    return f"{s[4:6]}/{s[6:8]}" if s and len(s) == 8 else (s or "")


def _ymd(s: str) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 else (s or "")


def _r(p: float) -> int:
    """계산으로 나온 가격은 유효숫자 3자리로 (531,357 → 531,000). 실제 체결가(고가·저가·목표가)는 그대로."""
    p = float(p)
    n = len(str(int(abs(p)))) - 3
    return int(round(p, -n)) if n > 0 else int(round(p))


def _num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


# ==================== 후보 계산 ====================

def _swings(bars: list) -> list[dict]:
    """스윙 고점·저점을 3% 안에서 묶어 2번 이상 닿은 자리."""
    piv = []
    n = len(bars)
    for i in range(PIVOT_W, n - PIVOT_W):
        win = bars[i - PIVOT_W:i + PIVOT_W + 1]
        if bars[i]["high"] == max(b["high"] for b in win):
            piv.append((bars[i]["high"], bars[i]["date"], "고점"))
        if bars[i]["low"] == min(b["low"] for b in win):
            piv.append((bars[i]["low"], bars[i]["date"], "저점"))
    piv.sort()
    out, grp = [], []

    def flush():
        if len(grp) >= 2:
            ps = [p for p, _, _ in grp]
            dates = sorted(grp, key=lambda x: x[1], reverse=True)
            kinds = {k for _, _, k in grp}
            what = "막히고 받친" if len(kinds) == 2 else ("막힌" if "고점" in kinds else "받친")
            ev = " · ".join(f"{_d(d)} {k}" for _, d, k in dates[:5]) + (f" 외 {len(grp) - 5}번" if len(grp) > 5 else "")
            out.append({"family": "차트", "kind": "swing", "price": round(statistics.median(ps)),
                        "lo": min(ps), "hi": max(ps), "touches": len(grp),
                        "label": f"{len(grp)}번 {what} 자리", "evidence": ev})
    for p in piv:
        if grp and p[0] > grp[0][0] * (1 + SWING_TOL):
            flush()
            grp = []
        grp.append(p)
    flush()
    return out


def _extremes(bars: list, bars3: list) -> list[dict]:
    out = []
    hi = max(bars, key=lambda b: b["high"])
    lo = min(bars, key=lambda b: b["low"])
    out.append({"family": "차트", "kind": "high250", "price": hi["high"], "label": f"{len(bars)}일 고가",
                "evidence": _ymd(hi["date"])})
    out.append({"family": "차트", "kind": "low250", "price": lo["low"], "label": f"{len(bars)}일 저가",
                "evidence": _ymd(lo["date"])})
    if len(bars3) > len(bars) + 100:
        h3 = max(bars3, key=lambda b: b["high"])
        l3 = min(bars3, key=lambda b: b["low"])
        yrs = round(len(bars3) / 250)
        if h3["high"] > hi["high"]:
            out.append({"family": "차트", "kind": "high3y", "price": h3["high"], "label": f"{yrs}년 고가",
                        "evidence": _ymd(h3["date"])})
        if l3["low"] < lo["low"]:
            out.append({"family": "차트", "kind": "low3y", "price": l3["low"], "label": f"{yrs}년 저가",
                        "evidence": _ymd(l3["date"])})
    return out


def _volume_day(bars: list) -> list[dict]:
    recent = bars[-120:]
    if len(recent) < 40:
        return []
    b = max(recent, key=lambda x: x["trade_value"] or 0)
    avg = sum(x["trade_value"] or 0 for x in recent) / len(recent)
    if not avg or (b["trade_value"] or 0) < avg * 2:
        return []
    up = b["close"] >= b["open"]
    mult = f"평소의 {(b['trade_value'] or 0) / avg:.1f}배"
    ev = f"{_ymd(b['date'])} {'양봉' if up else '음봉'} · 거래대금 {(b['trade_value'] or 0) / 1e8:,.0f}억({mult})"
    return [{"family": "차트", "kind": "volday_low", "price": b["low"], "label": "120일 최대 거래일 저가", "evidence": ev},
            {"family": "차트", "kind": "volday_high", "price": b["high"], "label": "120일 최대 거래일 고가", "evidence": ev}]


def _volume_profile(bars: list) -> list[dict]:
    bars = bars[-VP_DAYS:]
    if len(bars) < 60:
        return []
    lo = min(b["low"] for b in bars)
    hi = max(b["high"] for b in bars)
    if lo <= 0 or hi <= lo:
        return []
    import math
    llo, lhi = math.log(lo), math.log(hi)
    step = (lhi - llo) / VP_BINS
    vol = [0.0] * VP_BINS
    for b in bars:
        a = min(VP_BINS - 1, int((math.log(max(b["low"], lo)) - llo) / step))
        z = min(VP_BINS - 1, int((math.log(max(b["high"], lo)) - llo) / step))
        tv = b["trade_value"] or 0
        for k in range(a, z + 1):
            vol[k] += tv / (z - a + 1)
    tot = sum(vol) or 1
    edge = [math.exp(llo + k * step) for k in range(VP_BINS + 1)]
    peaks = [k for k in range(VP_BINS)
             if vol[k] >= (vol[k - 1] if k else 0) and vol[k] >= (vol[k + 1] if k < VP_BINS - 1 else 0)]
    peaks.sort(key=lambda k: -vol[k])
    out = []
    for rank, k in enumerate(peaks[:4], 1):
        a, z = k, k
        if k > 0 and vol[k - 1] >= vol[k] * 0.85:
            a = k - 1
        elif k < VP_BINS - 1 and vol[k + 1] >= vol[k] * 0.85:
            z = k + 1
        share = sum(vol[a:z + 1]) / tot * 100
        if share < 4:
            continue
        p_lo, p_hi = _r(edge[a]), _r(edge[z + 1])
        out.append({"family": "매물대", "kind": "vp", "price": _r((p_lo + p_hi) / 2), "lo": p_lo, "hi": p_hi,
                    "label": f"1년 매물대 {rank}위",
                    "evidence": f"최근 {len(bars)}일 거래대금의 {share:.0f}%가 {p_lo:,}~{p_hi:,}원에서"})
    return out


def _ma(bars: list) -> list[dict]:
    out = []
    closes = [b["close"] for b in bars]
    for n in (120, 240):
        if len(closes) >= n:
            out.append({"family": "이평", "kind": f"ma{n}", "price": _r(sum(closes[-n:]) / n),
                        "label": f"{n}일 이동평균", "evidence": f"최근 {n}거래일 종가 평균"})
    return out


def _flows(conn, code: str) -> list[dict]:
    rows = conn.execute(
        "SELECT f.date, f.foreign_ fo, f.institution ins, b.high, b.low, b.close FROM investor_flows f "
        "JOIN daily_bars b ON b.code=f.code AND b.date=f.date WHERE f.code=? ORDER BY f.date DESC LIMIT ?",
        (code, FLOW_DAYS)).fetchall()
    if len(rows) < 30:
        return []
    out = []
    for key, who in (("fo", "외국인"), ("ins", "기관")):
        net = sum(r[key] or 0 for r in rows)
        buys = [r for r in rows if (r[key] or 0) > 0]
        if net <= 0 or not buys:
            continue
        amt = sum(r[key] for r in buys)
        shares = sum(r[key] / ((r["high"] + r["low"] + r["close"]) / 3) for r in buys)
        if shares <= 0:
            continue
        out.append({"family": "수급", "kind": f"flow_{key}", "price": _r(amt / shares),
                    "label": f"{who} {len(rows)}일 순매수 평균가",
                    "evidence": f"{len(rows)}거래일 순매수 합 {net:+,}백만원 · 순매수한 {len(buys)}일의 평균 가격(일봉 평균값으로 근사)"})
    return out


def _annual(conn, code: str) -> dict:
    """연도 → {bps, eps, est, month}. 컨센서스(WiseReport) 먼저, 없으면 네이버 재무."""
    years: dict = {}
    for r in conn.execute("SELECT period, is_est, eps, bps FROM consensus WHERE code=? AND freq='A'", (code,)):
        y = r["period"][:4]
        years[y] = {"bps": r["bps"], "eps": r["eps"], "est": bool(r["is_est"]), "month": r["period"][4:6] or "12",
                    "src": "컨센서스"}
    row = conn.execute("SELECT data FROM stock_financials WHERE code=?", (code,)).fetchone()
    if row and row["data"]:
        try:
            d = json.loads(row["data"])
        except ValueError:
            d = {}
        n = d.get("annual_count") or 0
        periods = (d.get("periods") or [])[:n]
        rows = {r.get("label") or "": r.get("values") or [] for r in d.get("rows") or []}
        bk = next((k for k in rows if k.startswith("BPS")), None)
        ek = next((k for k in rows if k.startswith("EPS")), None)
        for i, t in enumerate(periods):
            m = re.match(r"(\d{4})\.(\d{2})", t)
            if not m or m.group(1) in years:
                continue
            years[m.group(1)] = {"bps": _num(rows[bk][i]) if bk and i < len(rows[bk]) else None,
                                 "eps": _num(rows[ek][i]) if ek and i < len(rows[ek]) else None,
                                 "est": "(E)" in t, "month": m.group(2), "src": "네이버 재무"}
    return years


def _valuation(conn, code: str, close: int) -> tuple[list[dict], list[str]]:
    notes = []
    years = _annual(conn, code)
    if not years:
        return [], ["밸류: 재무 이력 없음 (종목상세 재무를 한 번 열거나 컨센서스를 켜면 생김)"]
    today = datetime.now(KST).strftime("%Y%m%d")
    hist = []
    for y, v in sorted(years.items()):
        if v["est"]:
            continue
        end = f"{y}{v['month']}31"
        if end >= today:
            continue
        b = conn.execute("SELECT date, close FROM daily_bars WHERE code=? AND date<=? AND date>=? AND is_final=1 "
                         "ORDER BY date DESC LIMIT 1", (code, end, f"{y}{v['month']}01")).fetchone()
        if b:
            hist.append({"y": y, "close": b["close"], "bps": v["bps"], "eps": v["eps"]})
    out = []
    info = conn.execute("SELECT bps FROM stock_info WHERE code=? AND bps>0 ORDER BY date DESC LIMIT 1", (code,)).fetchone()
    acts = [h for h in hist if h["bps"] and h["bps"] > 0]
    bps = info["bps"] if info else (acts[-1]["bps"] if acts else None)
    pb = [(h["close"] / h["bps"], h["y"]) for h in acts]
    if bps and len(pb) >= MIN_YEARS:
        pb.sort()
        picks = {"최저": pb[0], "중간": pb[len(pb) // 2], "최고": pb[-1]}
        span = f"{pb and min(h['y'] for h in acts)}~{max(h['y'] for h in acts)}년"
        for name, (m, y) in picks.items():
            out.append({"family": "밸류", "kind": f"pbr_{name}", "price": _r(bps * m),
                        "label": f"PBR {m:.1f}배 ({span} {name}, {y}년 말)",
                        "evidence": f"주당순자산 {bps:,.0f}원 × {y}년 말 PBR {m:.2f}배"})
        if pb[0][0] > 1.0:
            out.append({"family": "밸류", "kind": "pbr_1", "price": _r(bps), "label": "PBR 1.0배",
                        "evidence": f"주당순자산 {bps:,.0f}원"})
    elif bps:
        notes.append(f"밸류: 연말 PBR 이력이 {len(pb)}년뿐이라 PBR 띠 생략 (필요 {MIN_YEARS}년)")
    pe = sorted((h["close"] / h["eps"], h["y"]) for h in hist if h["eps"] and h["eps"] > 0)
    this_y = today[:4]
    fwd = next(((y, v["eps"]) for y, v in sorted(years.items()) if v["est"] and y > this_y and v["eps"] and v["eps"] > 0),
               None) or next(((y, v["eps"]) for y, v in sorted(years.items()) if v["est"] and v["eps"] and v["eps"] > 0),
                             None)
    if fwd and len(pe) >= MIN_YEARS:
        y_e, eps = fwd
        for name, (m, y) in {"최저": pe[0], "중간": pe[len(pe) // 2]}.items():
            out.append({"family": "밸류", "kind": f"per_{name}", "price": _r(eps * m),
                        "label": f"{y_e}E PER {m:.0f}배 (과거 {name}, {y}년 말)",
                        "evidence": f"{y_e}년 예상 EPS {eps:,.0f}원 × {y}년 말 PER {m:.1f}배"})
    elif not fwd:
        notes.append("밸류: 예상 EPS 없음(적자이거나 컨센서스 없음) → PER 띠 생략")
    else:
        notes.append(f"밸류: 흑자 연말 PER 이력이 {len(pe)}년뿐이라 PER 띠 생략")
    return out, notes


def _reports(conn, code: str) -> list[dict]:
    since = (datetime.now(KST) - timedelta(days=90)).strftime("%Y%m%d")
    rows = conn.execute("SELECT date, broker, target_price tp FROM reports WHERE code=? AND target_price>0 "
                        "ORDER BY date DESC", (code,)).fetchall()
    latest, prev = {}, {}
    for r in rows:
        if r["broker"] not in latest:
            latest[r["broker"]] = r
        elif r["broker"] not in prev:
            prev[r["broker"]] = r
    cur = [r for r in latest.values() if r["date"] >= since]
    if not cur:
        return []
    out = []
    tps = sorted(cur, key=lambda r: r["tp"])
    lo = tps[0]
    out.append({"family": "리포트", "kind": "tp_min", "price": lo["tp"], "label": "최근 90일 최저 목표가",
                "evidence": f"{lo['broker']} {_ymd(lo['date'])} · 증권사 {len(cur)}곳 중 가장 낮음"})
    if len(cur) >= 3:
        md = _r(statistics.median(r["tp"] for r in cur))
        out.append({"family": "리포트", "kind": "tp_median", "price": md, "label": "최근 90일 목표가 중간값",
                    "evidence": f"증권사 {len(cur)}곳 최신 목표가의 중간"})
    for b, r in latest.items():
        p = prev.get(b)
        if r["date"] >= since and p and r["tp"] < p["tp"] and r is not lo:
            out.append({"family": "리포트", "kind": "tp_cut", "price": r["tp"], "label": f"목표가 하향 ({b})",
                        "evidence": f"{_ymd(r['date'])} {p['tp']:,} → {r['tp']:,}원"})
    return out


def _zones(cands: list[dict], close: int) -> list[dict]:
    """가까운 후보를 한 구간으로. 겹침 = 서로 다른 묶음(family) 수."""
    cs = sorted(cands, key=lambda c: c["price"])
    zones, cur = [], []

    def flush():
        if not cur:
            return
        lo = min(c.get("lo", c["price"]) for c in cur)
        hi = max(c.get("hi", c["price"]) for c in cur)
        fams = sorted({c["family"] for c in cur}, key=FAMILY_ORDER.index)
        strong = [f for f in fams if f != "이평"]
        mid = (lo + hi) / 2
        zones.append({"lo": lo, "hi": hi, "mid": round(mid), "families": fams, "score": len(strong) or 1,
                      "dist": round((mid / close - 1) * 100, 1),
                      "side": "at" if lo <= close <= hi else ("above" if lo > close else "below"),
                      "ids": [c["id"] for c in cur]})
    for c in cs:
        if cur:
            avg = sum(x["price"] for x in cur) / len(cur)
            top = max(x.get("hi", x["price"]) for x in cur)
            if c["price"] > avg * (1 + ZONE_TOL) and c.get("lo", c["price"]) > top:   # 가깝지도, 겹치지도 않으면 새 구간
                flush()
                cur = []
        cur.append(c)
    flush()
    return zones


def compute(conn, code: str) -> dict:
    all_bars = [dict(r) for r in conn.execute(
        "SELECT date, open, high, low, close, trade_value FROM daily_bars WHERE code=? AND is_final=1 "
        "ORDER BY date DESC LIMIT 750", (code,))][::-1]
    if len(all_bars) < 60:
        return {"code": code, "base_date": None, "close": None, "candidates": [], "zones": [],
                "notes": [f"일봉이 {len(all_bars)}일뿐이라 후보를 계산하지 않음 (60일 이상 필요)"]}
    bars = all_bars[-250:]
    close = bars[-1]["close"]
    notes = []
    cands = (_swings(bars) + _extremes(bars, all_bars) + _volume_day(bars) + _volume_profile(bars)
             + _ma(all_bars) + _flows(conn, code) + _reports(conn, code))
    val, vnotes = _valuation(conn, code, close)
    cands += val
    notes += vnotes
    if not any(c["family"] == "수급" for c in cands):
        notes.append("수급: 최근 60일 외국인·기관 모두 순매도(또는 수급 30일 미만)라 평균가 후보 없음")
    if not any(c["family"] == "리포트" for c in cands):
        notes.append("리포트: 최근 90일 목표가 없음 (리포트 매일 수집이 꺼져 있으면 비어 있음)")
    lo_ok, hi_ok = close * RANGE[0], close * RANGE[1]
    out = []
    for c in cands:
        if lo_ok <= c["price"] <= hi_ok:
            c.setdefault("lo", c["price"])
            c.setdefault("hi", c["price"])
            out.append(c)
    out.sort(key=lambda c: -c["price"])
    for i, c in enumerate(out, 1):
        c["id"] = f"p{i}"
    if len(all_bars) < 250:
        notes.append(f"일봉 {len(all_bars)}일 — 신규 상장 등으로 1년이 안 돼 차트 후보가 적음")
    return {"code": code, "base_date": _ymd(bars[-1]["date"]), "close": close,
            "candidates": out, "zones": _zones(out, close)[::-1], "notes": notes}


def to_text(d: dict) -> str:
    """프롬프트 {가격후보}용 (2단계에서 카드 만들기에 넣음)."""
    if not d.get("candidates"):
        return "가격대 후보 없음 — " + " / ".join(d.get("notes") or [])
    by = {c["id"]: c for c in d["candidates"]}
    out = [f"기준: {d['base_date']} 종가 {d['close']:,}원 — TRP 서버 계산(같은 데이터면 늘 같은 값). 위에서 아래로 높은 가격.",
           "구간 | 현재가 대비 | 겹침 | 후보(id: 이름 — 근거)"]
    for z in d["zones"]:
        rng = f"{z['lo']:,}" if z["lo"] == z["hi"] else f"{z['lo']:,}~{z['hi']:,}"
        mem = "; ".join(f"{i}: {by[i]['label']} — {by[i]['evidence']}" for i in z["ids"])
        out.append(f"{rng}원 | {z['dist']:+.1f}% | {z['score']} ({'·'.join(z['families'])}) | {mem}")
    if d.get("notes"):
        out.append("참고: " + " / ".join(d["notes"]))
    return "\n".join(out)


@router.get("/api/stocks/{code}/levels")
def stock_levels(code: str):
    conn = db.connect(readonly=True)
    try:
        return compute(conn, code)
    finally:
        conn.close()
