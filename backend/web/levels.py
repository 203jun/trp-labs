"""가격대 후보 (2026-12-17): 카드 '계획' 칸의 재료. 저장 없이 DB 로 그때그때 계산(신호 칩과 같은 방식).

AI 는 가격을 만들지 않는다 — 서버가 정해진 공식으로 후보를 계산하고(같은 데이터면 늘 같은 숫자),
카드 만들 때 AI 는 이 중에서 골라 이름(관심·저항·과열…)과 이유만 붙인다(저장 때 후보 ±2% 밖이면 거부 — 2단계).

후보 묶음(family) — 가까운 후보끼리 묶은 '구간'의 겹침 수 = 서로 다른 묶음 수(참고 묶음은 안 셈):
- 차트     : 여러 번 닿은 고점·저점(스윙, 3% 안 2번 이상 — 현재가 위·아래 가까운 2개씩),
             120일 최대 거래일(평소 2배 이상)의 저가·고가·시가·몸통 절반
- 매물대   : 최근 250일 가격대별 거래대금(일봉의 고가~저가에 고르게 나눔 — 근사), 상위 마디
- 평균단가 : 사건(최근 실적 공시·250일 저점·고점·최대 거래일) 다음 날부터 지금까지 거래 평균가(거래대금÷거래량, 최대 3개)
- 이평     : 120·240일 이동평균
- 수급     : 외국인·기관이 최근 60거래일 중 순매수한 날의 평균 가격(그 기간 순매수 합이 + 일 때만)
- 밸류     : 지금 주당순자산 × 과거 연말 PBR(최저·중간·최고, PBR 1배) · 다음 해 예상 EPS × 과거 연말 PER
- 리포트   : 최근 90일 증권사별 최신 목표가의 최저·중간, 목표가를 내린 증권사의 새 목표가
- 참고(겹침에 안 셈): 심리(딱 떨어지는 가격 — 위·아래 하나씩, 혼자서는 구간을 못 만듦) ·
             고저(1년·3년·가진 데이터 전체 기간 최고가·최저가 — 긴 기간은 짧은 기간보다 더 높거나 낮을 때만,
             혼자서도 약한 구간(●○○, ref_only)이 됨 — 2026-12-20, '돌파 감시' 줄 대신)
성적표(2026-12-18, 150종목 5년)로 뺀 것: 250일·3년 고가·저가(기준선과 같음 → 정식 묶음에서 빼고 참고 '고저'로), 갭(상승 갭은 기준선보다 못함),
기준봉 규칙(직전 20일 2.5배·몸통 4% — 120일 최대 거래일보다 못함). 이평은 참고 → 정식 묶음으로.
구간마다 prob = 성적표의 같은 방향·겹침·폭 칸의 20일 지킴 %(그리고 같은 폭 기준선 %) — levels_backtest.json 이 있을 때만.
asof(YYYYMMDD) = 그날까지의 데이터만으로 계산. 성적표(backend/collector/levels_backtest.py)는 bar_candidates 를
과거 날짜마다 불러 구간이 실제로 막고 받쳤는지 센다.
화면: 종목상세 '가격대 후보'(stock/levels.js, /api/stocks/{code}/levels).
"""
import json
import math
import re
import statistics
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request

from .. import db

router = APIRouter()
KST = timezone(timedelta(hours=9))

PIVOT_W = 5            # 스윙: 앞뒤 5거래일 중 가장 높은(낮은) 날
SWING_TOL = 0.03       # 스윙 고점·저점을 같은 자리로 보는 폭
SWING_EACH = 2         # 스윙은 현재가 위·아래 가까운 것 이만큼씩
ZONE_TOL = 0.025       # 후보를 한 구간으로 묶는 폭 (구간 평균 대비)
RANGE = (0.5, 2.0)     # 현재가 대비 이 범위 밖 후보는 버림
VP_BINS = 40
VP_DAYS = 250
FLOW_DAYS = 60
MIN_YEARS = 3          # 밸류 띠에 필요한 연말 수
VOL_DAYS = 120         # 최대 거래일을 찾는 기간
VOL_MULT = 2.0         # 최대 거래일: 그 기간 평균 거래대금의 이 배수 이상일 때만
ANCHOR_MIN = 10        # 평균단가: 사건이 10거래일 넘게 지난 것만 (너무 가까우면 현재가와 같음)
ANCHOR_MAX = 3

FAMILY_ORDER = ["차트", "매물대", "평균단가", "수급", "밸류", "리포트", "이평", "고저", "심리"]
REF_FAMILIES = {"심리", "고저"}   # 참고만 — 겹침에 안 셈
SOLO_REF = {"고저"}              # 참고지만 혼자서도 (약한) 구간이 됨 — 사용자가 골라 차트에 그릴 수 있게
EARN_RE = re.compile(r"잠정\)?\s*실적")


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


def _nearest(cands: list[dict], close: float, each: int) -> list[dict]:
    """현재가 위·아래에서 가까운 것 each 개씩만."""
    up = sorted((c for c in cands if c["price"] >= close), key=lambda c: c["price"])[:each]
    dn = sorted((c for c in cands if c["price"] < close), key=lambda c: -c["price"])[:each]
    return dn[::-1] + up


# ==================== 후보 계산 (일봉·수급·리포트) ====================

def _swings(bars: list) -> list[dict]:
    """스윙 고점·저점을 3% 안에서 묶어 2번 이상 닿은 자리. 현재가 위·아래 가까운 SWING_EACH 개씩."""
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
                        "lo": min(ps), "hi": max(ps), "touches": len(grp), "date": dates[0][1],
                        "label": f"{len(grp)}번 {what} 자리", "evidence": ev})
    for p in piv:
        if grp and p[0] > grp[0][0] * (1 + SWING_TOL):
            flush()
            grp = []
        grp.append(p)
    flush()
    return _nearest(out, bars[-1]["close"], SWING_EACH)


def highlow(wins: list, unit: str = "원") -> list[dict]:
    """고저(참고) 후보 — wins = [(기간 이름, 최고 봉, 최저 봉)] 짧은 기간부터. 긴 기간은 앞보다 더 높거나 낮을 때만.
    성적표에서 막고 받치는 힘이 아무 가격과 같아 겹침에 안 세지만, 넘거나 깨면 신고가·신저가라 기준선으로 고를 수 있게."""
    out, top, bot = [], None, None
    for name, h, l in wins:
        if top is None or h["high"] > top:
            top = h["high"]
            out.append({"family": "고저", "kind": "hl_high", "price": h["high"], "label": f"{name} 최고가 ({_ymd(h['date'])})",
                        "evidence": f"{round(h['high']):,}{unit} — 넘으면 {name} 신고가 · 막는 힘은 아무 가격과 비슷(성적표) — 참고"})
        if bot is None or l["low"] < bot:
            bot = l["low"]
            out.append({"family": "고저", "kind": "hl_low", "price": l["low"], "label": f"{name} 최저가 ({_ymd(l['date'])})",
                        "evidence": f"{round(l['low']):,}{unit} — 깨면 {name} 신저가 · 받치는 힘은 아무 가격과 비슷(성적표) — 참고"})
    return out


def _hl_wins(bars: list, full: tuple | None) -> list:
    """1년(250일)·3년(가진 750일)·전체(full = (일수, 최고 봉, 최저 봉)) 창."""
    hi = lambda bs: max(bs, key=lambda b: b["high"])
    lo = lambda bs: min(bs, key=lambda b: b["low"])
    y1 = bars[-250:]
    wins = [("1년", hi(y1), lo(y1))]
    if len(bars) > len(y1) + 100:
        wins.append((f"{round(len(bars) / 250)}년", hi(bars), lo(bars)))
    if full and full[0] > len(bars) + 250:
        wins.append((f"{round(full[0] / 250)}년", full[1], full[2]))
    return wins


def _hl_full(conn, sql_from: str, args: tuple) -> tuple | None:
    """전체 기간 일수·최고 봉·최저 봉 (sql_from = 'FROM 표 WHERE …', high·low·date 열)."""
    n = conn.execute(f"SELECT COUNT(*) {sql_from}", args).fetchone()[0]
    if not n:
        return None
    h = conn.execute(f"SELECT date, high FROM (SELECT date, COALESCE(high, close) high {sql_from}) ORDER BY high DESC LIMIT 1", args).fetchone()
    l = conn.execute(f"SELECT date, low FROM (SELECT date, COALESCE(low, close) low {sql_from}) ORDER BY low LIMIT 1", args).fetchone()
    return (n, {"date": h["date"], "high": h["high"]}, {"date": l["date"], "low": l["low"]})


def _vol_day(bars: list):
    """120일 최대 거래일 인덱스와 평소 대비 배수 (평소 2배 미만이면 None)."""
    recent = bars[-VOL_DAYS:]
    if len(recent) < 40:
        return None
    i = max(range(len(recent)), key=lambda k: recent[k]["trade_value"] or 0)
    avg = sum(x["trade_value"] or 0 for x in recent) / len(recent)
    tv = recent[i]["trade_value"] or 0
    if not avg or tv < avg * VOL_MULT:
        return None
    return len(bars) - len(recent) + i, tv / avg


def _volume_day(bars: list, vd) -> list[dict]:
    """120일 최대 거래일의 저가·고가·시가·몸통 절반."""
    if not vd:
        return []
    b = bars[vd[0]]
    up = b["close"] >= b["open"]
    ev = (f"{_ymd(b['date'])} {'양봉' if up else '음봉'} {(b['close'] / b['open'] - 1) * 100:+.1f}% · "
          f"거래대금 {(b['trade_value'] or 0) / 1e8:,.0f}억(120일 평균의 {vd[1]:.1f}배)")
    tag = f"최대 거래일 {_d(b['date'])}"
    dt = b["date"]
    return [{"family": "차트", "kind": "volday_low", "price": b["low"], "label": f"{tag} 저가", "evidence": ev, "date": dt},
            {"family": "차트", "kind": "volday_high", "price": b["high"], "label": f"{tag} 고가", "evidence": ev, "date": dt},
            {"family": "차트", "kind": "volday_open", "price": b["open"], "label": f"{tag} 시가", "evidence": ev, "date": dt},
            {"family": "차트", "kind": "volday_mid", "price": _r((b["open"] + b["close"]) / 2),
             "label": f"{tag} 몸통 절반", "evidence": ev, "date": dt}]


def _volume_profile(bars: list) -> list[dict]:
    bars = bars[-VP_DAYS:]
    if len(bars) < 60:
        return []
    lo = min(b["low"] for b in bars)
    hi = max(b["high"] for b in bars)
    if lo <= 0 or hi <= lo:
        return []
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


def _anchored(bars: list, vd, earn_dates: list[str]) -> list[dict]:
    """사건 다음 날부터 지금까지 거래 평균가(거래대금÷거래량) — 그때 산 사람들의 평균 단가."""
    n = len(bars)
    anchors = []
    ed = [d for d in earn_dates if bars[0]["date"] <= d <= bars[-1]["date"]]
    if ed:
        d = max(ed)
        i = max(k for k, b in enumerate(bars) if b["date"] <= d)      # 공시일(장 끝난 뒤·휴일이면 그 전 거래일)
        anchors.append((i, f"실적 공시({_d(d)})", "avg_earn"))
    lo_i = min(range(n), key=lambda k: bars[k]["low"])
    hi_i = max(range(n), key=lambda k: bars[k]["high"])
    anchors.append((lo_i, f"{n}일 저점({_d(bars[lo_i]['date'])})", "avg_low"))
    anchors.append((hi_i, f"{n}일 고점({_d(bars[hi_i]['date'])})", "avg_high"))
    if vd:
        i = vd[0]
        anchors.append((i, f"최대 거래일({_d(bars[i]['date'])})", "avg_base"))
    out, seen = [], set()
    for i, name, kind in anchors:
        if i in seen or n - 1 - i < ANCHOR_MIN:
            continue
        seen.add(i)
        seg = bars[i + 1:]
        vol = sum(b["volume"] or 0 for b in seg)
        tv = sum(b["trade_value"] or 0 for b in seg)
        if vol <= 0 or tv <= 0:
            continue
        out.append({"family": "평균단가", "kind": kind, "price": _r(tv / vol), "label": f"{name} 이후 평균단가",
                    "date": bars[i]["date"],
                    "evidence": f"{_ymd(seg[0]['date'])}~{_ymd(seg[-1]['date'])} {len(seg)}거래일 거래대금÷거래량"})
        if len(out) >= ANCHOR_MAX:
            break
    return out


def _ma(bars: list) -> list[dict]:
    out = []
    closes = [b["close"] for b in bars]
    for n in (120, 240):
        if len(closes) >= n:
            out.append({"family": "이평", "kind": f"ma{n}", "price": _r(sum(closes[-n:]) / n),
                        "label": f"{n}일 이동평균", "evidence": f"최근 {n}거래일 종가 평균"})
    return out


def _round(close: int) -> list[dict]:
    """딱 떨어지는 가격(맨 앞 한 자리 단위). 10% 넘게 멀면 그 절반 단위로, 그래도 멀면 없음."""
    step = 10 ** (len(str(int(close))) - 1)
    out = []
    for side in ("dn", "up"):
        for s in (step, step // 2):
            if s <= 0:
                continue
            p = (close // s) * s if side == "dn" else (close // s + 1) * s
            if p > 0 and p != close and abs(p / close - 1) <= 0.10:
                out.append({"family": "심리", "kind": "round", "price": int(p), "label": f"{int(p):,}원 (딱 떨어지는 가격)",
                            "evidence": "주문이 몰리기 쉬운 가격 — 참고만"})
                break
    return out


def _flows(rows: list) -> list[dict]:
    """rows = 최근 FLOW_DAYS 거래일 (fo, ins, high, low, close)."""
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


def _reports(rows: list, asof: str) -> list[dict]:
    """rows = 그날까지의 리포트(date, broker, tp), 최신순."""
    since = (datetime.strptime(asof, "%Y%m%d") - timedelta(days=90)).strftime("%Y%m%d")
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
    out.append({"family": "리포트", "kind": "tp_min", "price": lo["tp"], "label": "최근 90일 최저 목표가", "date": lo["date"],
                "evidence": f"{lo['broker']} {_ymd(lo['date'])} · 증권사 {len(cur)}곳 중 가장 낮음"})
    if len(cur) >= 3:
        md = _r(statistics.median(r["tp"] for r in cur))
        out.append({"family": "리포트", "kind": "tp_median", "price": md, "label": "최근 90일 목표가 중간값",
                    "evidence": f"증권사 {len(cur)}곳 최신 목표가의 중간"})
    for b, r in latest.items():
        p = prev.get(b)
        if r["date"] >= since and p and r["tp"] < p["tp"] and r is not lo:
            out.append({"family": "리포트", "kind": "tp_cut", "price": r["tp"], "label": f"목표가 하향 ({b})", "date": r["date"],
                        "evidence": f"{_ymd(r['date'])} {p['tp']:,} → {r['tp']:,}원"})
    return out


def bar_candidates(all_bars: list, flows: list | None = None, reports: list | None = None,
                   earn_dates: list | None = None) -> list[dict]:
    """일봉(오름차순, 마지막 = 기준일, 최대 750일) + 수급·리포트·실적 공시일 → 후보(범위 거르기 전, 밸류 제외).
    성적표가 과거 날짜마다 부른다 — 그날까지의 데이터만 넘길 것."""
    bars = all_bars[-250:]
    vd = _vol_day(bars)
    c = (_swings(bars) + _volume_day(bars, vd) + _volume_profile(bars) + _anchored(bars, vd, earn_dates or [])
         + _ma(all_bars) + _round(bars[-1]["close"]))
    if flows:
        c += _flows(flows)
    if reports:
        c += _reports(reports, bars[-1]["date"])
    return c


# ==================== 밸류 (재무) ====================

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


def _valuation(conn, code: str, close: int, today: str) -> tuple[list[dict], list[str]]:
    notes = []
    years = _annual(conn, code)
    if not years:
        return [], ["밸류: 재무 이력 없음 (종목상세 재무를 한 번 열거나 컨센서스를 켜면 생김)"]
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
        span = f"{min(h['y'] for h in acts)}~{max(h['y'] for h in acts)}년"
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


def valuation_text(conn, code: str) -> str:
    """밸류 재료 (카드 만들기 — AI 가 밸류 후보를 판단과 이어 볼 때): 해마다 EPS·BPS(실적·예상) + 연말 종가·PER·PBR + 지금 BPS."""
    years = _annual(conn, code)
    if not years:
        return "밸류 재료 없음 (재무 이력 없음)"
    L = ["연도 | 실적/예상 | EPS | BPS | 연말 종가 | 연말 PER | 연말 PBR | 출처"]
    for y, v in sorted(years.items()):
        c = None
        if not v["est"]:
            b = conn.execute("SELECT close FROM daily_bars WHERE code=? AND date<=? AND date>=? AND is_final=1 "
                             "ORDER BY date DESC LIMIT 1", (code, f"{y}{v['month']}31", f"{y}{v['month']}01")).fetchone()
            c = b["close"] if b else None
        per = f"{c / v['eps']:.1f}" if c and v["eps"] and v["eps"] > 0 else ("적자" if v["eps"] is not None and v["eps"] <= 0 else "-")
        pbr = f"{c / v['bps']:.2f}" if c and v["bps"] and v["bps"] > 0 else "-"
        f = lambda x: f"{x:,.0f}" if isinstance(x, (int, float)) else "-"
        L.append(f"{y}.{v['month']} | {'예상' if v['est'] else '실적'} | {f(v['eps'])} | {f(v['bps'])} | {f(c)} | {per if c else '-'} | {pbr} | {v['src']}")
    info = conn.execute("SELECT date, bps FROM stock_info WHERE code=? AND bps>0 ORDER BY date DESC LIMIT 1", (code,)).fetchone()
    if info:
        L.append(f"지금 BPS {info['bps']:,.0f}원 (키움 기본정보 {info['date']})")
    return "\n".join(L)


# ==================== 구간 ====================

def in_range(cands: list[dict], close: int) -> list[dict]:
    """현재가 0.5~2배 안만, lo·hi 채움."""
    lo_ok, hi_ok = close * RANGE[0], close * RANGE[1]
    out = []
    for c in cands:
        if lo_ok <= c["price"] <= hi_ok:
            c.setdefault("lo", c["price"])
            c.setdefault("hi", c["price"])
            out.append(c)
    return out


def zones(cands: list[dict], close: int) -> list[dict]:
    """가까운 후보를 한 구간으로 (가격 오름차순). 겹침(score) = 서로 다른 묶음 수(참고 묶음 제외).
    참고 묶음만 있는 구간은 버린다 — 단 고저(SOLO_REF)만 있으면 약한 구간(score 1, ref_only)으로 남김."""
    cs = sorted(cands, key=lambda c: c["price"])
    out, cur = [], []

    def flush():
        if not cur:
            return
        fams = sorted({c["family"] for c in cur}, key=FAMILY_ORDER.index)
        strong = [f for f in fams if f not in REF_FAMILIES]
        solo = not strong and any(f in SOLO_REF for f in fams)
        if not strong and not solo:
            return
        lo = min(c["lo"] for c in cur)
        hi = max(c["hi"] for c in cur)
        mid = (lo + hi) / 2
        out.append({"lo": lo, "hi": hi, "mid": round(mid), "families": fams, "score": len(strong) or 1, "ref_only": solo,
                    "dist": round((mid / close - 1) * 100, 1),
                    "side": "at" if lo <= close <= hi else ("above" if lo > close else "below"),
                    "ids": [c.get("id") for c in cur], "kinds": sorted({c["kind"] for c in cur}),
                    "recent": max((c.get("date") or "" for c in cur), default="") or None})   # 가장 최근 사건 날짜 (계획 선 고르기)
    for c in cs:
        if cur:
            avg = sum(x["price"] for x in cur) / len(cur)
            top = max(x["hi"] for x in cur)
            if c["price"] > avg * (1 + ZONE_TOL) and c["lo"] > top:   # 가깝지도, 겹치지도 않으면 새 구간
                flush()
                cur = []
        cur.append(c)
    flush()
    return out


def compute(conn, code: str, asof: str | None = None) -> dict:
    lim = asof or "99999999"
    all_bars = [dict(r) for r in conn.execute(
        "SELECT date, open, high, low, close, volume, trade_value FROM daily_bars WHERE code=? AND is_final=1 "
        "AND date<=? ORDER BY date DESC LIMIT 750", (code, lim))][::-1]
    if len(all_bars) < 60:
        return {"code": code, "base_date": None, "close": None, "candidates": [], "zones": [],
                "notes": [f"일봉이 {len(all_bars)}일뿐이라 후보를 계산하지 않음 (60일 이상 필요)"]}
    base = all_bars[-1]["date"]
    close = all_bars[-1]["close"]
    flows = [dict(r) for r in conn.execute(
        "SELECT f.date, f.foreign_ fo, f.institution ins, b.high, b.low, b.close FROM investor_flows f "
        "JOIN daily_bars b ON b.code=f.code AND b.date=f.date WHERE f.code=? AND f.date<=? "
        "ORDER BY f.date DESC LIMIT ?", (code, base, FLOW_DAYS))]
    reps = [dict(r) for r in conn.execute(
        "SELECT date, broker, target_price tp FROM reports WHERE code=? AND target_price>0 AND date<=? "
        "ORDER BY date DESC", (code, base))]
    earn = earn_dates(conn, code, base)
    notes = []
    cands = bar_candidates(all_bars, flows, reps, earn)
    val, vnotes = _valuation(conn, code, close, base if asof else datetime.now(KST).strftime("%Y%m%d"))
    cands += val
    notes += vnotes
    cands += highlow(_hl_wins(all_bars, _hl_full(conn, "FROM daily_bars WHERE code=? AND is_final=1 AND date<=?", (code, lim))))
    if not any(c["family"] == "수급" for c in cands):
        notes.append("수급: 최근 60일 외국인·기관 모두 순매도(또는 수급 30일 미만)라 평균가 후보 없음")
    if not any(c["family"] == "리포트" for c in cands):
        notes.append("리포트: 최근 90일 목표가 없음 (리포트 매일 수집이 꺼져 있으면 비어 있음)")
    out = in_range(cands, close)
    out.sort(key=lambda c: -c["price"])
    for i, c in enumerate(out, 1):
        c["id"] = f"p{i}"
    if len(all_bars) < 250:
        notes.append(f"일봉 {len(all_bars)}일 — 신규 상장 등으로 1년이 안 돼 차트 후보가 적음")
    zs = zones(out, close)
    used = {i for z in zs for i in z["ids"]}
    out = [c for c in out if c["id"] in used]          # 참고 묶음만 있던 구간의 후보는 뺌
    keys = key_zones(zs)
    pt = _prob_table()
    for z in zs:
        z["key"] = any(z is k for k in keys)
        z["prob"] = None if z["ref_only"] else _prob(pt, z)
    return {"code": code, "base_date": _ymd(base), "close": close,
            "candidates": out, "zones": zs[::-1], "notes": notes,
            "prob_info": pt.get("info") if pt else None}


_PT = {"mtime": None, "data": None}


def _prob_table() -> dict | None:
    """성적표(levels_backtest.json)의 prob 표 — 파일이 바뀌면 다시 읽음."""
    from .. import settings
    path = settings.DB_PATH.parent / "levels_backtest.json"
    try:
        mt = path.stat().st_mtime
    except OSError:
        return None
    if _PT["mtime"] != mt:
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        _PT["mtime"] = mt
        _PT["data"] = {"cells": d.get("prob") or {},
                       "info": f"{d.get('made', '')} 성적표 · {d.get('codes', 0)}종목 {(d.get('from') or '')[:4]}~{(d.get('to') or '')[:4]}"} \
            if d.get("prob") else None
    return _PT["data"]


def width_bucket(lo: float, hi: float) -> str:
    w = (hi - lo) / ((hi + lo) / 2) * 100 if hi + lo else 0
    return "0~1" if w < 1 else "1~3" if w < 3 else "3~6" if w < 6 else "6+"


def _prob(pt, z):
    """같은 방향·겹침·폭 칸의 과거 20일 지킴 %. 칸 표본이 적으면 폭을 합친 값."""
    if not pt or z["side"] == "at":
        return None
    sc = "4+" if z["score"] >= 4 else str(z["score"])
    cells = pt["cells"]
    c = cells.get(f"{z['side']}|{sc}|{width_bucket(z['lo'], z['hi'])}")
    if not c or c["n"] < 100:
        c = cells.get(f"{z['side']}|{sc}|all")
    if not c or c["n"] < 100:
        return None
    return c


def earn_dates(conn, code: str, upto: str) -> list[str]:
    """실적(잠정) 공시일 — 정정 공시 제외."""
    return [r["rcept_dt"] for r in conn.execute(
        "SELECT rcept_dt, title FROM disclosures WHERE code=? AND rcept_dt<=? ORDER BY rcept_dt", (code, upto))
        if EARN_RE.search(r["title"] or "") and "정정" not in (r["title"] or "")]


def key_zones(zs: list[dict]) -> list[dict]:
    """먼저 보여 줄 구간: 겹침 2 이상 + 지금 걸친 구간 + 현재가 바로 위·아래 하나씩."""
    keep = [z for z in zs if not z.get("ref_only") and (z["score"] >= 2 or z["side"] == "at")]
    above = [z for z in zs if z["side"] == "above" and not z.get("ref_only")]
    below = [z for z in zs if z["side"] == "below" and not z.get("ref_only")]
    if above:
        keep.append(min(above, key=lambda z: z["lo"]))
    if below:
        keep.append(max(below, key=lambda z: z["hi"]))
    return [z for z in zs if any(z is k for k in keep)]


def to_text(d: dict, all_zones: bool = False) -> str:
    """프롬프트 {가격후보}용 — 먼저 보여 줄 구간(key)만. all_zones = 구간 전부(카드 만들기·주간 갱신에서 AI 가 선을 고를 때)."""
    if not d.get("candidates"):
        return "가격대 후보 없음 — " + " / ".join(d.get("notes") or [])
    by = {c["id"]: c for c in d["candidates"]}
    out = [f"기준: {d['base_date']} 종가 {d['close']:,}원 — TRP 서버 계산(같은 데이터면 늘 같은 값). 위에서 아래로 높은 가격.",
           "구간 | 현재가 대비 | 겹침 | 후보(id: 이름 — 근거)"]
    for z in d["zones"]:
        if not z.get("key") and not all_zones:
            continue
        rng = f"{z['lo']:,}" if z["lo"] == z["hi"] else f"{z['lo']:,}~{z['hi']:,}"
        mem = "; ".join(f"{i}: {by[i]['label']} — {by[i]['evidence']}" for i in z["ids"])
        pr = f" · 과거 20일 지킴 {z['prob']['held20']:.0f}%(아무 가격 {z['prob']['base20']:.0f}%)" if z.get("prob") else ""
        tag = " · 참고만(고저)" if z.get("ref_only") else ""
        out.append(f"{rng}원 | {z['dist']:+.1f}% | {z['score']} ({'·'.join(z['families'])}){pr}{tag} | {mem}")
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


# ==================== 지수(코스피·코스닥) 가격대 후보 (2026-12-20) ====================
# 종목과 같은 계산(bar_candidates·in_range·zones·key_zones)을 지수 일봉에 돌린다.
# 재료: 지수 일봉 sector_bench + 시장 거래대금 index_tv(우리 일봉 합) + 시장 수급 index_flows(억원).
# 지수엔 거래량이 없어 평균단가는 거래대금 ÷ (거래대금 ÷ 그날 평균값) = 거래대금 가중 평균 지수로 근사.
# 리포트·밸류 없음, 성적표(지킴 %)는 종목 표본이라 붙이지 않음. 체크 저장은 종목과 같은 level_marks(code = KOSPI·KOSDAQ).

def index_compute(conn, code: str) -> dict:
    rows = [dict(r) for r in conn.execute(
        "SELECT b.date, b.open, b.high, b.low, b.close, t.tv trade_value FROM sector_bench b "
        "LEFT JOIN index_tv t ON t.code=b.code AND t.date=b.date WHERE b.code=? ORDER BY b.date DESC LIMIT 750",
        (code,))][::-1]
    if len(rows) < 60:
        return {"code": code, "base_date": None, "close": None, "candidates": [], "zones": [], "unit": "",
                "notes": [f"지수 일봉이 {len(rows)}일뿐이라 후보를 계산하지 않음 (지수 배치 필요)"]}
    for b in rows:
        o = b["open"] or b["close"]
        b["open"], b["high"], b["low"] = o, b["high"] or b["close"], b["low"] or b["close"]
        typ = (b["high"] + b["low"] + b["close"]) / 3
        b["volume"] = (b["trade_value"] or 0) / typ if typ else 0
    base, close = rows[-1]["date"], rows[-1]["close"]
    flows = [dict(r) for r in conn.execute(
        "SELECT f.date, CAST(ROUND(f.frgn) AS INTEGER) fo, CAST(ROUND(f.orgn) AS INTEGER) ins, b.high, b.low, b.close FROM index_flows f "
        "JOIN sector_bench b ON b.code=f.code AND b.date=f.date WHERE f.code=? AND f.date<=? "
        "ORDER BY f.date DESC LIMIT ?", (code, base, FLOW_DAYS))]
    cands = bar_candidates(rows, flows)
    cands += highlow(_hl_wins(rows, _hl_full(conn, "FROM sector_bench WHERE code=?", (code,))), unit="")
    for c in cands:                      # 지수 단위로 글 바꾸기
        c["label"] = c["label"].replace("원 (딱", " (딱")
        c["evidence"] = (c["evidence"].replace("원에서", "에서").replace("백만원", "억원")
                         .replace("거래대금÷거래량", "거래대금 가중 평균 지수"))
        c["price"] = round(c["price"])   # 지수 후보는 정수로 (5,504.44 → 5,504)
        for k in ("lo", "hi"):
            if c.get(k) is not None:
                c[k] = round(c[k])
    notes = []
    if not any(c["family"] == "수급" for c in cands):
        notes.append("수급: 최근 60일 외국인·기관 모두 순매도(또는 시장 수급 30일 미만)라 평균가 후보 없음")
    if not any(r["trade_value"] for r in rows[-120:]):
        notes.append("시장 거래대금이 없어 매물대·큰 거래일·평균단가 후보 없음 (지수 배치 필요)")
    out = in_range(cands, close)
    out.sort(key=lambda c: -c["price"])
    for i, c in enumerate(out, 1):
        c["id"] = f"p{i}"
    zs = zones(out, close)
    used = {i for z in zs for i in z["ids"]}
    out = [c for c in out if c["id"] in used]
    keys = key_zones(zs)
    for z in zs:
        z["key"] = any(z is k for k in keys)
        z["prob"] = None
    return {"code": code, "base_date": _ymd(base), "close": close, "unit": "",
            "candidates": out, "zones": zs[::-1], "notes": notes}


@router.get("/api/market/index-levels")
def market_index_levels(code: str = "KOSPI"):
    from fastapi import HTTPException
    code = code.upper()
    if code not in ("KOSPI", "KOSDAQ"):
        raise HTTPException(400, "code=KOSPI|KOSDAQ")
    conn = db.connect(readonly=True)
    try:
        return index_compute(conn, code)
    finally:
        conn.close()


# ==================== 차트에 그릴 가격대 체크 저장 (2026-12-19, 두 사람 공용) ====================
# 종목상세 '가격대 후보'에서 체크한 구간(띠)·후보(선)를 종목마다 저장 → 다시 열면 체크·차트 그대로.
# 후보는 매일 다시 계산돼 구간 경계가 조금씩 움직이므로 값(lo·hi, 후보는 이름·근거 묶음)으로 저장하고, 화면이 오늘 후보와 겹치는 것을 찾아 다시 체크한다.

def _marks_clean(v, keys: tuple, limit: int = 30) -> list[dict]:
    out = []
    for x in (v or [])[:limit]:
        if not isinstance(x, dict):
            continue
        try:
            r = {"lo": int(x["lo"]), "hi": int(x["hi"])}
        except (KeyError, TypeError, ValueError):
            continue
        for k in keys:
            r[k] = str(x.get(k) or "")[:60]
        out.append(r)
    return out


@router.get("/api/stocks/{code}/level-marks")
def get_level_marks(code: str):
    conn = db.connect(readonly=True)
    try:
        r = conn.execute("SELECT zones, cands, updated_by, updated_at FROM level_marks WHERE code=?", (code,)).fetchone()
    finally:
        conn.close()
    if not r:
        return {"zones": [], "cands": [], "updated_by": None, "updated_at": None}
    return {"zones": json.loads(r["zones"] or "[]"), "cands": json.loads(r["cands"] or "[]"),
            "updated_by": r["updated_by"], "updated_at": r["updated_at"]}


@router.put("/api/stocks/{code}/level-marks")
async def put_level_marks(code: str, request: Request):
    from .app import _current_user
    body = await request.json()
    zones = _marks_clean(body.get("zones"), ())
    cands = _marks_clean(body.get("cands"), ("label", "family"))
    user = (_current_user(request) or {}).get("username")
    conn = db.connect()
    try:
        if not zones and not cands:
            conn.execute("DELETE FROM level_marks WHERE code=?", (code,))
        else:
            conn.execute("INSERT INTO level_marks(code, zones, cands, updated_by, updated_at) VALUES(?,?,?,?,?) "
                         "ON CONFLICT(code) DO UPDATE SET zones=excluded.zones, cands=excluded.cands, "
                         "updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                         (code, json.dumps(zones, ensure_ascii=False), json.dumps(cands, ensure_ascii=False), user,
                          datetime.now(timezone.utc).isoformat(timespec="seconds")))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "zones": len(zones), "cands": len(cands)}
