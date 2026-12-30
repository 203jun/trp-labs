"""사건 백테스트 엔진 (2026-12-30) — 주기적으로 다시 돌리고 결과를 쌓는 공용 틀.

무엇을: '이 사건이 난 뒤 샀다면, 같은 날 아무 종목을 산 것보다 나았나'.
- 사건 = 가격선(지금 방식 A·강한 곳 B·이름 있는 자리 C·아무 선 F) · 1년 최고가 돌파/최저가 이탈 · 신호 탭 신호 · 행동 규칙.
  가격선·1년 고저는 유지 0·1·3·5일(그동안 선 위(아래)에서 마감) 뒤 산 것으로도 잰다 — 사건 날의 선으로 고정.
- 결과 = 유지가 끝난 날 기준: 하룻밤(그날 종가 → 다음 날 시가) · 5·20·60일(다음 날 시가 → h일 뒤 종가)
  − 같은 날 대상 종목 전체 평균 = 초과 수익 %p. 함께: 오른 비율·중앙값·20일 안 가장 크게 빠진 폭·유지 실패 %·변동성 대비(초과 ÷ (60일 일간 변동성 × √h)).
- t = 달(月)로 묶은 강건 t (같은 날·같은 달 몰림 보정, 나눔 칸은 해로 묶음 — 메모리). 60일은 보유 기간이 겹쳐 그래도 조금 부풀 수 있음.
- 나눔 = 시장 · 크기(그해 20일 평균 거래대금 3등분) · 변동성(그해 60일 변동성 3등분) · 섹터(지금 분류) · 장 분위기(코스피 20일 변동성 3등분) ·
  종목 그룹 A/B(코드 해시로 반씩) · 해마다 · 2026년 뺀 값. 가격선은 + 선(위 1…)·겹침·근거 묶음·거리.
- 판정(미리 정함, JUDGE): 20일 초과 ±1%p 이상 · |t| ≥ 3 · 그룹 A·B 같은 방향 · 해마다(표본 30+) 2/3 넘게 같은 방향 · 2026년 빼도 같은 방향
  → + 면 '매수 검토 후보', − 면 '조심 후보', 아니면 '알림용', 사건 300 미만 = '표본 적음'.
- 대상 = 보통주, 종가 1,000원 이상, 20일 평균 거래대금 5억 이상. 상장폐지 종목은 DB 에 없음(생존 편향 — 아래 선·신저가 쪽이 좋게 나옴).
- DB 는 읽기만, 끝에 backtest_runs 에 한 줄(요약) + DB 폴더 backtests/<id>.json(전체).
실행: cli backtest [--sample N] [--years 10] [--jobs 2] [--only lines,hl,signals,actions]
"""
import bisect
import json
import math
import multiprocessing as mp
import random
import statistics
import time
import zlib
from array import array
from collections import defaultdict
from datetime import datetime

from .. import db, settings

HORIZONS = ("on", 5, 20, 60)            # on = 그날 종가 → 다음 날 시가
H_MAX = 60
HOLDS = (0, 1, 3, 5)
MIN_TV, MIN_PRICE = 5e8, 1000
STEP = 5                                # 가격선 다시 고르는 간격 (주간 갱신과 같게)
NEAR = 0.03                             # 근접·진입 폭
DEDUP = 20                              # 같은 선·같은 사건은 20거래일 안에 다시 세지 않음
STRONG_RANGE = 0.20                     # B 강한 곳: 현재가 ±20% 안
FAKE_DIST = (3, 6, 10)                  # F 아무 선: 현재가에서 3·6·10%, 폭 2%
JUDGE = {"ex": 1.0, "t": 3.0, "years": 2 / 3, "min_n": 300, "year_n": 30}
NAMES = ["시장", "크기", "변동성", "섹터", "장 분위기", "그룹"]
LINE_DIMS = ["선", "겹침", "근거", "거리"]
POS_DAYS = 250                          # 위치 = 그날 종가가 1년(250일) 고저 범위의 어디 (아래 ⅓·가운데·위 ⅓)
PRIOR_DAYS = 60                         # 앞 흐름 = 60일 등락 (−10% 아래 빠지던 중 · +10% 위 오르던 중 · 그 사이 옆으로)
BASE_WIN = 20                           # 기준봉 눌림: 최대거래 양봉 뒤 20일 안
HIGH_POS = 80                           # 고점 = 그날 종가가 1년 고저 범위의 80% 이상 (기준봉·최대거래 양봉을 고점 / 고점 아님으로 가름)
LOW_POS = 20                            # 저점 = 20% 미만, 중간 = 20~80%
BASE_MAS = (5, 10, 20, 60, 120)         # 기준봉 날 배열: 큰 정배열 20>60>120 · 작은 정배열 5>10>20 (큰 정배열 아님) · 역배열 20<60<120 · 그 밖 혼조
ON_JUDGE = 0.3                          # 하룻밤 판정 최소 초과 %p (왕복 비용 약 0.25%)
PARTS = ("lines", "hl", "signals", "actions", "pullback", "breakout")
RES_DAYS, PIVOT_W, TOUCH = 120, 5, 0.03   # 전고점: 최근 120일 스윙 고점(앞뒤 5일 중 최고), 3% 안에 닿은 날 = 막힘 (5일 넘게 떨어져야 다른 번)
BOX_DAYS, BOX_MAX = 60, 25              # 박스권: 60일 고저 폭 25% 이하
NEAR_HIGH = 5                           # 52주 고점 근접: 1년 최고가 아래 5% 안
VOL_X = 2.0                             # 거래 동반 = 그날 거래량 ≥ 20일 평균 × 2
MONTH_DIMS = ("전체", "그룹")             # 달로 묶어 t — 다른 나눔은 해로 묶은 t (칸이 많아 메모리를 아낌)


# ==================== 공통 ====================

def _roll(vals, n, fn):
    """i 날 '직전 n 일'(i 제외)의 최대/최소. 모자라면 None."""
    from .signal_backtest import _roll as r
    return r(vals, n, fn)


def _q3(v, cuts):
    if v is None or not cuts:
        return None
    return "하" if v < cuts[0] else "중" if v < cuts[1] else "상"


def _tercile(xs):
    if len(xs) < 30:
        return None
    s = sorted(xs)
    return (s[len(s) // 3], s[2 * len(s) // 3])


def _sd(rets):
    if len(rets) < 20:
        return None
    m = sum(rets) / len(rets)
    return math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1))


def _bars(conn, code, load_from):
    return conn.execute("SELECT date, open, high, low, close, volume, trade_value FROM daily_bars "
                        "WHERE code=? AND is_final=1 AND date>=? ORDER BY date", (code, load_from)).fetchall()


# ==================== 1차: 시장 평균 · 나눔 기준 ====================

def _cap_ok(cap_min, shares, close):
    """그날 시총(지금 상장주식수 × 그날 종가) ≥ cap_min 억 — cap_min 0 이면 거르지 않음."""
    return not cap_min or (shares and close * shares >= cap_min * 1e8)


def _base_pass(conn, codes, load_from, start_day, log, cap_min=0, shares=None):
    """같은 날 대상 종목 평균 수익(시장 몫), 해마다 크기·변동성 3등분 기준."""
    day = defaultdict(lambda: [[0, 0.0] for _ in HORIZONS])
    tv_y, vol_y = defaultdict(list), defaultdict(list)
    t0 = time.time()
    for ci, code in enumerate(codes, 1):
        rows = _bars(conn, code, load_from)
        n = len(rows)
        if n < 80:
            continue
        op = [r[1] or 0 for r in rows]
        cl = [r[4] or 0 for r in rows]
        tv = [r[6] or 0 for r in rows]
        pt = [0.0]
        for v in tv:
            pt.append(pt[-1] + v)
        sh = (shares or {}).get(code)
        for i in range(60, n - 1):
            d = rows[i][0]
            if d < start_day or cl[i] < MIN_PRICE or not _cap_ok(cap_min, sh, cl[i]):
                continue
            tv20 = (pt[i + 1] - pt[i - 19]) / 20
            if tv20 < MIN_TV or op[i + 1] <= 0:
                continue
            fw = _fw(op, cl, i, n)
            for k, h in enumerate(HORIZONS):
                if h in fw:
                    c = day[d][k]
                    c[0] += 1
                    c[1] += fw[h]
            if i % 10 == 0:
                y = d[:4]
                tv_y[y].append(tv20)
                rs = [(cl[j] / cl[j - 1] - 1) * 100 for j in range(i - 59, i + 1) if cl[j - 1]]
                s = _sd(rs)
                if s:
                    vol_y[y].append(s)
        if ci % 500 == 0:
            log(f"  1차 {ci}/{len(codes)} 종목 · {time.time() - t0:.0f}초")
    mkt = {d: tuple((v[0] and v[1] / v[0]) if v[0] else None for v in hs) for d, hs in day.items()}
    return mkt, {y: _tercile(v) for y, v in tv_y.items()}, {y: _tercile(v) for y, v in vol_y.items()}


def _fw(op, cl, j, n):
    """j 날 사건 → {on, 5, 20, 60} 수익 %."""
    out = {}
    e = op[j + 1] if j + 1 < n else 0
    if e > 0 and cl[j] > 0:
        out["on"] = (e / cl[j] - 1) * 100
    if e > 0:
        for h in HORIZONS[1:]:
            if j + h < n and cl[j + h] > 0:
                out[h] = (cl[j + h] / e - 1) * 100
    return out


def _regime(conn):
    """날짜 → 장 분위기(코스피 20일 변동성 3등분, 전체 기간 기준)."""
    rows = conn.execute("SELECT date, close FROM sector_bench WHERE code='KOSPI' ORDER BY date").fetchall()
    cl = [r[1] for r in rows]
    vs = {}
    for i in range(21, len(rows)):
        rs = [(cl[j] / cl[j - 1] - 1) * 100 for j in range(i - 19, i + 1) if cl[j - 1]]
        if len(rs) >= 15:
            m = sum(rs) / len(rs)
            vs[rows[i][0]] = math.sqrt(sum((x - m) ** 2 for x in rs) / (len(rs) - 1))
    cuts = _tercile(list(vs.values()))
    name = {"하": "낮음", "중": "보통", "상": "높음"}
    return {d: name[_q3(v, cuts)] for d, v in vs.items()} if cuts else {}


# ==================== 누적 ====================

class Acc:
    """(사건, 나눔, 값, 기간) → 달마다 [n, 합, 이긴 수, 변동성 대비 합]. '전체'는 값 목록도 (중앙값)."""

    def __init__(self):
        self.m = {}
        self.vals = {}
        self.mdd = defaultdict(lambda: [0, 0.0])
        self.hold = defaultdict(lambda: [0, 0])          # 사건 → [시도, 유지됨]

    def add(self, key, dims, month, ex, vn, mdd):
        for dv in dims:
            cl = month if dv[0] in MONTH_DIMS else month[:4]     # 나눔은 해(年)로 묶음 — 메모리 (서버 1GB)
            for k, h in enumerate(HORIZONS):
                x = ex[k]
                if x is None:
                    continue
                d = self.m.setdefault((key, dv[0], dv[1], h), {})
                c = d.get(cl)
                if c is None:
                    c = d[cl] = [0, 0.0, 0, 0.0]
                c[0] += 1
                c[1] += x
                c[2] += x > 0
                if vn[k] is not None:
                    c[3] += vn[k]
        for k, h in enumerate(HORIZONS):
            if ex[k] is not None and h in (20, 60):
                self.vals.setdefault((key, h), array("f")).append(ex[k])
        if mdd is not None:
            a = self.mdd[key]
            a[0] += 1
            a[1] += mdd

    def merge(self, o):
        for k, d in o.m.items():
            mine = self.m.setdefault(k, {})
            for mo, c in d.items():
                x = mine.get(mo)
                if x is None:
                    mine[mo] = list(c)
                else:
                    for i in range(4):
                        x[i] += c[i]
        for k, v in o.vals.items():
            self.vals.setdefault(k, array("f")).extend(v)
        for k, v in o.mdd.items():
            self.mdd[k][0] += v[0]
            self.mdd[k][1] += v[1]
        for k, v in o.hold.items():
            self.hold[k][0] += v[0]
            self.hold[k][1] += v[1]

    def state(self):
        return {"m": self.m, "vals": self.vals, "mdd": dict(self.mdd), "hold": dict(self.hold)}

    @classmethod
    def load(cls, s):
        a = cls()
        a.m, a.vals = s["m"], s["vals"]
        a.mdd.update(s["mdd"])
        a.hold.update(s["hold"])
        return a


def _stat(months: dict, skip_year: str | None = None):
    ms = {k: v for k, v in months.items() if not skip_year or not k.startswith(skip_year)}
    n = sum(c[0] for c in ms.values())
    if not n:
        return None
    s = sum(c[1] for c in ms.values())
    mu = s / n
    var = sum((c[1] - c[0] * mu) ** 2 for c in ms.values())
    t = s / math.sqrt(var) if var > 0 and len(ms) > 1 else None
    return {"n": n, "ex": round(mu, 2), "t": round(t, 1) if t is not None else None,
            "win": round(sum(c[2] for c in ms.values()) / n * 100), "vn": round(sum(c[3] for c in ms.values()) / n, 3)}


def _years(months: dict):
    ys = defaultdict(lambda: [0, 0.0])
    for mo, c in months.items():
        ys[mo[:4]][0] += c[0]
        ys[mo[:4]][1] += c[1]
    return {y: {"n": v[0], "ex": round(v[1] / v[0], 2)} for y, v in sorted(ys.items()) if v[0]}


def judge(r: dict, h: str = "20", min_ex: float | None = None) -> str:
    """판정 (JUDGE) — h = '20'(20일) 또는 'on'(하룻밤, 최소 초과 ON_JUDGE)."""
    a = r.get(h)
    if not a or a["n"] < JUDGE["min_n"]:
        return "표본 적음"
    ex, t = a["ex"], a["t"] or 0
    sgn = 1 if ex > 0 else -1
    ok = abs(ex) >= (JUDGE["ex"] if min_ex is None else min_ex) and abs(t) >= JUDGE["t"]
    sfx = "" if h == "20" else "_" + h
    g = r.get("groups" + sfx) or {}
    ok = ok and all(g.get(x) is not None and g[x] * sgn > 0 for x in ("A", "B"))
    ys = [v for v in (r.get("years" + sfx) or {}).values() if v["n"] >= JUDGE["year_n"]]
    ok = ok and bool(ys) and sum(1 for v in ys if v["ex"] * sgn > 0) / len(ys) > JUDGE["years"]
    x26 = r.get("ex_no2026" + sfx)
    ok = ok and x26 is not None and x26 * sgn > 0
    if not ok:
        return "알림용"
    return "매수 검토 후보" if sgn > 0 else "조심 후보"


def summarize(acc: Acc) -> dict:
    """사건마다: 전체 기간별 통계 + 중앙값·빠진 폭·유지 실패·그룹·해마다·2026 뺀 값·판정, 나눔별 통계."""
    keys = sorted({k[0] for k in acc.m})
    out = {}
    for key in keys:
        r = {}
        for h in HORIZONS:
            ms = acc.m.get((key, "전체", "", h))
            if ms:
                st = _stat(ms)
                v = acc.vals.get((key, h))
                if st and v and h in (20, 60):
                    st["med"] = round(statistics.median(v), 2)
                r[str(h)] = st
        m20 = acc.m.get((key, "전체", "", 20)) or {}
        r["years"] = _years(m20)
        x = _stat(m20, "2026")
        r["ex_no2026"] = x["ex"] if x and x["n"] >= JUDGE["year_n"] else None   # 2026 빼면 몇 건 안 남는 사건(공시·리포트)은 '-'
        r["groups"] = {g: (_stat(acc.m[(key, "그룹", g, 20)]) or {}).get("ex")
                       for g in ("A", "B") if (key, "그룹", g, 20) in acc.m}
        md = acc.mdd.get(key)
        r["mdd20"] = round(md[1] / md[0], 2) if md and md[0] else None
        hd = acc.hold.get(key)
        r["hold_fail"] = round((1 - hd[1] / hd[0]) * 100) if hd and hd[0] else None
        r["verdict"] = judge(r)
        mo = acc.m.get((key, "전체", "", "on")) or {}
        r["years_on"] = _years(mo)
        x = _stat(mo, "2026")
        r["ex_no2026_on"] = x["ex"] if x and x["n"] >= JUDGE["year_n"] else None
        r["groups_on"] = {g: (_stat(acc.m[(key, "그룹", g, "on")]) or {}).get("ex")
                          for g in ("A", "B") if (key, "그룹", g, "on") in acc.m}
        r["verdict_on"] = judge(r, "on", ON_JUDGE)
        sp = defaultdict(dict)
        for (k, dim, val, h), ms in acc.m.items():
            if k == key and dim not in ("전체",) and h in ("on", 20, 60):
                sp[dim].setdefault(val, {})[str(h)] = _stat(ms)
        r["split"] = sp
        out[key] = r
    return out


# ==================== 2차: 종목마다 사건 ====================

def _pos_bucket(p):
    return None if p is None else "아래" if p < 33.3 else "위" if p >= 66.7 else "가운데"


def _trend_bucket(r):
    return None if r is None else "빠지던 중" if r < -10 else "오르던 중" if r > 10 else "옆으로"


def _ctx_dims(ctx, code, d, tv20, vol60, pos=None, prior=None):
    y = d[:4]
    return [("위치", _pos_bucket(pos) or "?"), ("앞 흐름", _trend_bucket(prior) or "?"), ("전체", ""), ("시장", ctx["market"].get(code) or "?"),
            ("크기", _q3(tv20, ctx["tv_cut"].get(y)) or "?"), ("변동성", _q3(vol60, ctx["vol_cut"].get(y)) or "?"),
            ("섹터", ctx["sector"].get(code) or "분류 없음"), ("장 분위기", ctx["regime"].get(d) or "?"),
            ("그룹", "A" if zlib.crc32(code.encode()) % 2 == 0 else "B")]   # 코드 끝자리는 거의 0 → 해시로 반씩


def _work(args):
    codes, ctx = args
    from ..web import levels as L
    from ..web import plan as P
    from ..web import signals as S
    from ..web import actions as A
    conn = db.connect(readonly=True)
    acc = Acc()
    cfg = S.settings(conn)
    parts = ctx["parts"]
    mkt, start_day, load_from = ctx["mkt"], ctx["start_day"], ctx["load_from"]
    for code in codes:
        rows = _bars(conn, code, load_from)
        n = len(rows)
        if n < 300:
            continue
        bars = [{"date": r[0], "open": r[1] or 0, "high": r[2] or 0, "low": r[3] or 0, "close": r[4] or 0,
                 "volume": r[5] or 0, "trade_value": r[6] or 0} for r in rows]
        dt = [b["date"] for b in bars]
        op = [b["open"] for b in bars]
        hi = [b["high"] for b in bars]
        lo = [b["low"] for b in bars]
        cl = [b["close"] for b in bars]
        vol = [b["volume"] for b in bars]
        pt = [0.0]
        for b in bars:
            pt.append(pt[-1] + b["trade_value"])
        dret = [0.0] + [(cl[i] / cl[i - 1] - 1) * 100 if cl[i - 1] else 0.0 for i in range(1, n)]
        cache = {}
        _h, _l = _roll(hi, POS_DAYS - 1, max), _roll(lo, POS_DAYS - 1, min)     # 그날 포함 250일 고저
        h250w = [max(_h[i], hi[i]) if _h[i] is not None else None for i in range(n)]
        l250w = [min(_l[i], lo[i]) if _l[i] is not None else None for i in range(n)]

        cpre = [0.0]
        for c in cl:
            cpre.append(cpre[-1] + c)

        def ma_at(i, k):
            return (cpre[i + 1] - cpre[i + 1 - k]) / k if i + 1 >= k else None

        def base_tags(i):
            """기준봉(최대거래 양봉) 날의 갈래: 위치(저점·중간·고점 + 고점 아님) · 배열."""
            pv = pos_of(i)
            tags = []
            if pv is not None:
                tags.append("저점" if pv < LOW_POS else "고점" if pv >= HIGH_POS else "중간")
                if pv < HIGH_POS:
                    tags.append("고점 아님")
            m = {k: ma_at(i, k) for k in BASE_MAS}
            if all(v is not None for v in m.values()):
                if m[20] > m[60] > m[120]:
                    tags.append("큰 정배열")
                elif m[5] > m[10] > m[20]:
                    tags.append("작은 정배열")
                elif m[20] < m[60] < m[120]:
                    tags.append("역배열")
                else:
                    tags.append("혼조")
            return tags

        def pos_of(i):
            """그날 종가가 1년(그날 포함 250일) 고저 범위의 몇 % (0 = 최저, 100 = 최고)."""
            a, b = h250w[i], l250w[i]
            return (cl[i] - b) / (a - b) * 100 if a and b and a > b else None

        def info(j):
            """j 날에 샀다면: (나눔, 초과 수익들, 변동성 대비, 20일 빠진 폭) — 대상 아니면 None."""
            if j in cache:
                return cache[j]
            res = None
            d = dt[j]
            if j >= 60 and j + 1 < n and d >= start_day and cl[j] >= MIN_PRICE and op[j + 1] > 0 \
                    and _cap_ok(ctx["cap_min"], ctx["shares"].get(code), cl[j]):
                tv20 = (pt[j + 1] - pt[j - 19]) / 20
                m = mkt.get(d)
                if tv20 >= MIN_TV and m:
                    fw = _fw(op, cl, j, n)
                    sd = _sd(dret[j - 59:j + 1])
                    ex, vn = [], []
                    for k, h in enumerate(HORIZONS):
                        if h in fw and m[k] is not None:
                            x = fw[h] - m[k]
                            ex.append(x)
                            hh = 1 if h == "on" else h
                            vn.append(x / (sd * math.sqrt(hh)) if sd else None)
                        else:
                            ex.append(None)
                            vn.append(None)
                    mdd = None
                    if j + 20 < n:
                        mdd = (min(lo[j + 1:j + 21]) / op[j + 1] - 1) * 100
                    pos = pos_of(j)
                    prior = (cl[j] / cl[j - PRIOR_DAYS] - 1) * 100 if j >= PRIOR_DAYS and cl[j - PRIOR_DAYS] else None
                    res = (_ctx_dims(ctx, code, d, tv20, sd, pos, prior), ex, vn, mdd)
            cache[j] = res
            return res

        def rec(key, j, extra=()):
            x = info(j)
            if x:
                acc.add(key, x[0] + list(extra), dt[j][:6], x[1], x[2], x[3])

        def held(t, N, ok_fn):
            """t 날 사건 → N 일 유지됐으면 유지 끝난 날, 아니면 None."""
            if t + N >= n:
                return None
            for k in range(t + 1, t + N + 1):
                if not ok_fn(cl[k]):
                    return None
            return t + N

        def rec_hold(key, t, ok_fn, extra=(), holds=HOLDS):
            for N in holds:
                kk = f"{key} · 유지 {N}일"
                if t + N >= n or not info(t):
                    continue
                acc.hold[kk][0] += 1
                j = held(t, N, ok_fn)
                if j is not None:
                    acc.hold[kk][1] += 1
                    rec(kk, j, extra)

        first = max(260, bisect.bisect_left(dt, start_day))
        for t in range(first, n - 1, 5):                 # 비교용 (5일마다) — 초과가 0 근처여야 정상
            rec("모든 날", t)

        # ---- 1년 최고가 돌파 · 최저가 이탈 ----
        if "hl" in parts:
            h250, l250 = _roll(hi, 250, max), _roll(lo, 250, min)
            last = {}
            for t in range(first, n - 1):
                if h250[t] and cl[t] > h250[t] and not (h250[t - 1] and cl[t - 1] > h250[t - 1]):
                    if t - last.get("h", -99) > DEDUP:
                        last["h"] = t
                        lv = h250[t]
                        rec_hold("1년 최고가 돌파", t, lambda c, lv=lv: c > lv)
                if l250[t] and cl[t] < l250[t] and not (l250[t - 1] and cl[t - 1] < l250[t - 1]):
                    if t - last.get("l", -99) > DEDUP:
                        last["l"] = t
                        lv = l250[t]
                        rec_hold("1년 최저가 이탈", t, lambda c, lv=lv: c < lv)

        # ---- 가격선 ----
        if "lines" in parts:
            flows = [dict(r) for r in conn.execute(
                "SELECT f.date, f.foreign_ fo, f.institution ins, b.high, b.low, b.close FROM investor_flows f "
                "JOIN daily_bars b ON b.code=f.code AND b.date=f.date WHERE f.code=? ORDER BY f.date", (code,))]
            fdates = [f["date"] for f in flows]
            reps = [dict(r) for r in conn.execute(
                "SELECT date, broker, target_price tp FROM reports WHERE code=? AND target_price>0 ORDER BY date", (code,))]
            rdates = [r["date"] for r in reps]
            earn = L.earn_dates(conn, code, "99999999")
            lines, last = [], {}
            for t in range(first, n - 1):
                if (t - first) % STEP == 0:
                    lines = _pick_lines(L, P, bars, t, flows, fdates, reps, rdates, earn)
                if t == first:
                    continue
                prev, cur = cl[t - 1], cl[t]
                if not prev or not cur:
                    continue
                for x in lines:
                    ev = _line_event(prev, cur, x["lo"], x["hi"], x["side"])
                    if not ev:
                        continue
                    dk = (x["m"], x["row"], ev)
                    lt = last.get(dk)
                    if lt and t - lt[0] <= DEDUP and abs(lt[1] / x["lo"] - 1) < NEAR:
                        continue
                    last[dk] = (t, x["lo"])
                    lo_, hi_ = x["lo"], x["hi"]
                    extra = [("선", x["row"])] + x.get("extra", [])
                    key = f"{x['m']} · {'위' if x['side'] == 'above' else '아래'} 선 {ev}"
                    if ev == "돌파":
                        rec_hold(key, t, lambda c, hi_=hi_: c > hi_, extra)
                    elif ev == "진입":
                        rec_hold(key, t, lambda c, lo_=lo_: c >= lo_, extra)
                    elif ev == "이탈":
                        rec_hold(key, t, lambda c, lo_=lo_: c < lo_, extra)
                    else:
                        rec_hold(key, t, lambda c: True, extra, holds=(0,))

        # ---- 기준봉 눌림 매수: 60일 최대거래 양봉 뒤 20일 안 처음 저가(또는 몸통 절반)까지 내려왔다가 그 위에서 마감한 날 ----
        if "pullback" in parts:
            pp = cfg["price"]["params"]
            vmax = _roll(vol, pp["vol_days"] - 1, max)
            for k in range(first - BASE_WIN, n - 1):
                if k < 1 or vmax[k] is None or not (vol[k] > vmax[k] > 0) or not cl[k - 1]:
                    continue
                if (cl[k] / cl[k - 1] - 1) * 100 < pp["move"]:
                    continue
                base_lo, body = lo[k], (op[k] + cl[k]) / 2
                pk = _pos_bucket(pos_of(k)) or "?"
                tags = [""] + [" · " + x for x in base_tags(k)]      # 전체 + 갈래마다 따로 사건
                for name, tgt in (("몸통 절반", body), ("저가", base_lo)):
                    for t in range(k + 1, min(n - 1, k + 1 + BASE_WIN)):
                        if cl[t] < base_lo:             # 기준봉 저가 아래 마감 = 깨짐 → 이 기준봉은 끝
                            break
                        if lo[t] <= tgt <= cl[t] and t >= first:
                            for tg in tags:
                                rec_hold(f"기준봉 눌림 · {name}{tg}", t, lambda c, b=base_lo: c >= b,
                                         [("기준봉 위치", pk)], holds=(0, 1, 3))
                            break

        # ---- 전고점 돌파 · 박스권 돌파 · 52주 고점 근접 ----
        if "breakout" in parts:
            vpre = [0.0]
            for v in vol:
                vpre.append(vpre[-1] + v)
            vx = lambda t: vol[t] / ((vpre[t] - vpre[t - 20]) / 20) if t >= 20 and vpre[t] > vpre[t - 20] else None
            pivots = [i for i in range(PIVOT_W, n - PIVOT_W)
                      if hi[i] and hi[i] == max(hi[i - PIVOT_W:i + PIVOT_W + 1])]
            h250p = _roll(hi, 250, max)
            last = {}

            def vtag(t):
                x = vx(t)
                return None if x is None else "거래 2배+" if x >= VOL_X else "거래 보통"

            for t in range(first, n - 1):
                if not cl[t] or not cl[t - 1]:
                    continue
                # 전고점: t-1 기준으로 확정된 스윙 고점(t-1-PIVOT_W 이전) 중 어제 종가보다 높은 가장 가까운 것
                j0 = bisect.bisect_left(pivots, t - RES_DAYS)
                j1 = bisect.bisect_right(pivots, t - 1 - PIVOT_W)
                cands = [hi[i] for i in pivots[j0:j1] if hi[i] > cl[t - 1]]
                if cands:
                    R = min(cands)
                    if cl[t] > R and t - last.get("res", -99) > DEDUP:
                        last["res"] = t
                        touches, lastd = 0, -99
                        for i in range(t - RES_DAYS, t):
                            if i >= 0 and hi[i] >= R * (1 - TOUCH):
                                if i - lastd > PIVOT_W:
                                    touches += 1
                                lastd = i
                        tn = "막힘 1번" if touches <= 1 else "막힘 2번" if touches == 2 else "막힘 3번+"
                        vt = vtag(t)
                        ok = lambda c, R=R: c > R
                        for k in ("전고점 돌파", f"전고점 돌파 · {tn}", vt and f"전고점 돌파 · {vt}",
                                  vt == "거래 2배+" and touches >= 2 and "전고점 돌파 · 막힘 2번+ · 거래 2배+"):
                            if k:
                                rec_hold(k, t, ok)
                # 박스권 돌파
                if t >= BOX_DAYS:
                    H, L_ = max(hi[t - BOX_DAYS:t]), min(x for x in lo[t - BOX_DAYS:t] if x) if any(lo[t - BOX_DAYS:t]) else 0
                    if L_ and (H / L_ - 1) * 100 <= BOX_MAX and cl[t] > H and t - last.get("box", -99) > DEDUP:
                        last["box"] = t
                        vt = vtag(t)
                        ok = lambda c, H=H: c > H
                        rec_hold("박스권 돌파", t, ok)
                        if vt:
                            rec_hold(f"박스권 돌파 · {vt}", t, ok)
                # 52주 고점 근접 (아직 안 넘음, 처음 들어온 날)
                hp = h250p[t]
                if hp and hp * (1 - NEAR_HIGH / 100) <= cl[t] <= hp and t - last.get("near", -99) > DEDUP:
                    hq = h250p[t - 1]
                    if not (hq and hq * (1 - NEAR_HIGH / 100) <= cl[t - 1] <= hq):
                        last["near"] = t
                        rec_hold("52주 고점 근접", t, lambda c: True, holds=(0,))

        # ---- 신호 · 행동 규칙 ----
        if "signals" in parts or "actions" in parts:
            evs = _signal_events(S, conn, code, cfg, bars, start_day)
            if "signals" in parts:
                for key, j in evs:
                    if not key.startswith("#") and dt[j] >= start_day:
                        rec(key, j)
                        if key.startswith(f"{cfg['price']['params']['vol_days']}일 최대거래 양봉"):   # 위치·배열 갈래마다 따로
                            for tg in base_tags(j):
                                rec(f"{key} · {tg}", j)
            if "actions" in parts:
                by_day = defaultdict(set)
                for key, j in evs:
                    by_day[j].add(key)
                stg = _stage_series(S, cfg, bars)
                for rule in A.DEFAULT_RULES:
                    for j in range(first, n - 1):
                        if _rule_ok(rule, j, by_day.get(j, ()), stg, bars):
                            rec(f"행동: {rule['name']}", j)
    conn.close()
    return acc.state()


def _line_event(prev, cur, lo, hi, side):
    """선(구간 lo~hi) 하나의 오늘 사건 — 위 선: 돌파·근접 / 아래 선: 진입·이탈."""
    if side == "above":
        if prev <= hi < cur:
            return "돌파"
        inn = lambda x: lo * (1 - NEAR) <= x <= hi
        return "근접" if inn(cur) and not inn(prev) and prev < cur else None
    if prev >= lo > cur:
        return "이탈"
    inn = lambda x: lo <= x <= hi * (1 + NEAR)
    return "진입" if inn(cur) and not inn(prev) and prev > cur else None


def _dist_bucket(mid, close):
    d = abs(mid / close - 1) * 100
    return "3% 안" if d < 3 else "3~6%" if d < 6 else "6~10%" if d < 10 else "10%+"


def _pick_lines(L, P, bars, t, flows, fdates, reps, rdates, earn):
    """t 날 종가 기준 선들: A 지금 방식 · B 강한 곳 · C 이름 있는 자리 · F 아무 선."""
    d, cur = bars[t]["date"], bars[t]["close"]
    if not cur:
        return []
    win = bars[max(0, t - 749):t + 1]
    fi, ri = bisect.bisect_right(fdates, d), bisect.bisect_right(rdates, d)
    cands = L.bar_candidates(win, flows[max(0, fi - L.FLOW_DAYS):fi], reps[:ri][::-1], earn)
    cands += L.highlow(L._hl_wins(win, None))
    cands = L.in_range(cands, cur)
    for i, c in enumerate(cands):
        c["id"] = f"p{i}"
    zs = L.zones(cands, cur)
    out = []

    def line(m, row, lo, hi, side, z=None):
        x = {"m": m, "row": row, "lo": lo, "hi": hi, "side": side}
        if z is not None:
            sc = z.get("score") or 1
            x["extra"] = [("겹침", "3+" if sc >= 3 else str(sc)), ("거리", _dist_bucket((lo + hi) / 2, cur))] + \
                         [("근거", f) for f in z.get("families") or [] if f not in L.REF_FAMILIES]
        out.append(x)

    def zone_of(p):
        return next((z for z in zs if z["lo"] <= p <= z["hi"]), None)

    # A 지금 방식
    if zs:
        for lv in P.auto_pick({"zones": zs, "close": cur, "base_date": d, "candidates": []}):
            z = zone_of((lv["lo"] + lv["hi"]) / 2) or {"score": lv.get("score"), "families": lv.get("families")}
            line("A 지금", lv["role"], lv["lo"], lv["hi"], P.ROLES[lv["role"]], z)
    # B 강한 곳 (거리 무시, ±20%, 점수 높은 순 → 가까운 순, 겹치지 않게 2개씩)
    for s, names in (("above", ("위 1", "위 2")), ("below", ("아래 1", "아래 2"))):
        xs = [z for z in zs if not z.get("ref_only") and P.zside(z, cur) == s and abs(z["mid"] / cur - 1) <= STRONG_RANGE]
        xs.sort(key=lambda z: (-P.strength(z, d), abs(z["mid"] - cur)))
        got = []
        for z in xs:
            if all(z["hi"] < g["lo"] or z["lo"] > g["hi"] for g in got):
                got.append(z)
            if len(got) == 2:
                break
        for nm, z in zip(names, got):
            line("B 강한", nm, z["lo"], z["hi"], s, z)
    # C 이름 있는 자리 (그 후보가 든 구간, 없으면 ±0.5%)
    def named(kind_ok, side, label):
        ps = [c for c in cands if kind_ok(c) and ((c["price"] > cur) if side == "above" else (c["price"] < cur))]
        if not ps:
            return
        c = min(ps, key=lambda c: abs(c["price"] - cur))
        z = zone_of(c["price"])
        lo, hi = (z["lo"], z["hi"]) if z else (c["price"] * 0.995, c["price"] * 1.005)
        if (side == "above" and lo <= cur) or (side == "below" and hi >= cur):
            return
        line("C 이름", label, lo, hi, side, z)
    named(lambda c: c["kind"] == "volday_high", "above", "최대거래일 고가")
    named(lambda c: c["kind"] == "swing", "above", "스윙 고점")
    named(lambda c: c["kind"] == "volday_low", "below", "최대거래일 저가")
    named(lambda c: c["kind"] == "swing", "below", "스윙 저점")
    named(lambda c: c["kind"] == "ma120", "below", "120일선")
    # F 아무 선
    for k in FAKE_DIST:
        for s, sg in (("above", 1), ("below", -1)):
            mid = cur * (1 + sg * k / 100)
            line("F 아무", f"{k}%", mid * 0.99, mid * 1.01, s)
    return out


def _signal_events(S, conn, code, cfg, bars, start_day):
    """신호 탭 신호 (지금 설정 그대로) → [(사건 이름, 날 index)]. signal_backtest 와 같은 규칙 + 눌림목."""
    pp, tp, bp = cfg["price"]["params"], cfg["trend"]["params"], cfg["pb"]["params"]
    vd, mv, sh, lg = pp["vol_days"], pp["move"], pp["short"], pp["long"]
    m1n, m2n, m3n = tp["ma"]
    conf, split, rng = tp["confirm"], tp["split"], tp["range"]
    n = len(bars)
    dt = [b["date"] for b in bars]
    hi = [b["high"] for b in bars]
    lo = [b["low"] for b in bars]
    cl = [b["close"] for b in bars]
    vol = [b["volume"] for b in bars]
    pre, vpre = [0.0], [0.0]
    for c in cl:
        pre.append(pre[-1] + c)
    for v in vol:
        vpre.append(vpre[-1] + v)
    ma = lambda i, k: (pre[i + 1] - pre[i + 1 - k]) / k
    vma = lambda i, k: (vpre[i + 1] - vpre[i + 1 - k]) / k
    vmax = _roll(vol, vd - 1, max)
    hs, ls_ = _roll(hi, sh, max), _roll(lo, sh, min)
    hl, ll = _roll(hi, lg, max), _roll(lo, lg, min)
    hr, lr = _roll(hi, rng - 1, max), _roll(lo, rng - 1, min)
    first = max(1, bisect.bisect_left(dt, start_day) - 1)
    out = []
    names = {s["key"]: s["chip"] for s in S.SIGNALS}
    nm = lambda k: (names.get(k, k).replace("{vol_days}", str(vd)).replace("{short}", str(sh)))
    for i in range(first, n):
        chg = (cl[i] / cl[i - 1] - 1) * 100 if cl[i - 1] else 0
        if vmax[i] is not None and vol[i] > vmax[i] and vol[i] > 0:
            out.append((nm("vol_up" if chg >= mv else "vol_down" if chg <= -mv else "vol_mid"), i))
        long_hit = None
        if hl[i] is not None:
            if cl[i] > hl[i]:
                long_hit = "high"
                out.append((nm("high_long"), i))
            elif cl[i] < ll[i]:
                long_hit = "low"
                out.append((nm("low_long"), i))
        if hs[i] is not None:
            if cl[i] > hs[i] and long_hit != "high":
                out.append((nm("high_short"), i))
            elif cl[i] < ls_[i] and long_hit != "low":
                out.append((nm("low_short"), i))
    # 눌림목 (signals._pullback_events 와 같은 조건, 처음 채운 날)
    lt, ms, hd = bp["pb_trend"], bp["pb_ma"], bp["pb_high"]
    need = max(lt, ms, hd, 20)

    def pb(i):
        if i + 1 < need or not cl[i]:
            return False
        a, l_ = ma(i, ms), ma(i, lt)
        hh = max(hi[i - hd + 1:i + 1])
        drop = (1 - cl[i] / hh) * 100 if hh else 0
        near = abs(cl[i] / a - 1) * 100 if a else 99
        v20 = vma(i, 20)
        vr = vma(i, 5) / v20 * 100 if v20 else 999
        return cl[i] > l_ and a > l_ and bp["pb_min"] <= drop <= bp["pb_max"] and near <= bp["pb_band"] and vr < bp["pb_vol"]
    # + 정배열(20일선 > 60일선)이 시작된 뒤 몇 번째 눌림목인가 (20일선이 60일선 아래로 가면 다시 0부터) · 큰 정배열(20>60>120) 여부
    prev, cnt = False, 0
    for i in range(need - 1, n):
        if ma(i, ms) <= ma(i, lt):
            cnt = 0
        cur = pb(i)
        if cur and not prev:
            cnt += 1
            if i >= first:
                out.append((nm("pullback"), i))
                out.append((f"{nm('pullback')} · {'첫 번째' if cnt == 1 else '두 번째' if cnt == 2 else '세 번째 이상'}", i))
                if i + 1 >= 120:
                    out.append((f"{nm('pullback')} · {'큰 정배열' if ma(i, lt) > ma(i, 120) else '120일선 아래'}", i))
        prev = cur
    # 추세 전환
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
            if i >= first:
                out.append((f"추세 {S.STAGE_NAMES[cur]} → {S.STAGE_NAMES[r]}", i))
            cur = r
    # 수급·공시·리포트 (signals.py 함수 그대로 — 데이터 기간이 짧음)
    allw = set(dt)
    idx = {d: i for i, d in enumerate(dt)}
    try:
        fl = S._flow_events(conn, code, None, cfg, allw)
    except Exception:
        fl = []
    for e in fl + S._disc_events(conn, code, None, cfg, start_day, "99999999") \
            + S._report_events(conn, code, None, cfg, start_day, "99999999"):
        j = idx.get(e["date"]) if e["key"] in ("duo_buy", "duo_sell") else bisect.bisect_left(dt, e["date"])
        if j is not None and j < n:
            out.append((nm(e["key"]) if e["key"] not in ("disc_good", "disc_bad", "disc_mid") else
                        {"disc_good": "공시 좋음", "disc_bad": "공시 나쁨", "disc_mid": "공시 중간"}[e["key"]], j))
    # 신호 키도 같이 (행동 규칙 조건용)
    return out + [("#" + k, j) for k, j in _keys_for_rules(out, names, vd, sh)]


def _keys_for_rules(evs, names, vd, sh):
    back = {(v.replace("{vol_days}", str(vd)).replace("{short}", str(sh))): k for k, v in names.items()}
    return [(back[k], j) for k, j in evs if k in back]


def _stage_series(S, cfg, bars):
    """날 index → 추세 이름 (확정 단계)."""
    tp = cfg["trend"]["params"]
    m1n, m2n, m3n = tp["ma"]
    conf, split, rng = tp["confirm"], tp["split"], tp["range"]
    cl = [b["close"] for b in bars]
    hi = [b["high"] for b in bars]
    lo = [b["low"] for b in bars]
    pre = [0.0]
    for c in cl:
        pre.append(pre[-1] + c)
    ma = lambda i, k: (pre[i + 1] - pre[i + 1 - k]) / k
    hr, lr = _roll(hi, rng - 1, max), _roll(lo, rng - 1, min)
    out, cur, raws = {}, None, []
    for i in range(m3n - 1, len(bars)):
        h_ = max(hr[i], hi[i]) if hr[i] is not None else hi[i]
        l_ = min(lr[i], lo[i]) if lr[i] is not None else lo[i]
        pos = (cl[i] - l_) / (h_ - l_) * 100 if h_ > l_ else 50
        r = S._raw_stage(cl[i], ma(i, m1n), ma(i, m2n), ma(i, m3n), pos, split)
        raws.append(r)
        if cur is None or (r != cur and len(raws) >= conf and all(x == r for x in raws[-conf:])):
            cur = r
        out[i] = S.STAGE_NAMES[cur]
    return out


def _rule_ok(rule, j, sig_keys, stg, bars):
    """행동 규칙 조건 (actions.py 와 같은 값) — 가격 알림 조건이 있는 규칙은 백테스트에서 건너뜀.
    신호·추세 조건을 먼저 보고, 맞을 때만 숫자 조건을 계산 (빠르게)."""
    from ..web.actions import OPS
    conds = rule["conds"]
    for cd in conds:
        t = cd["type"]
        if t == "alert":
            return False
        if t == "signal" and "#" + cd["value"] not in sig_keys:
            return False
        if t == "stage" and stg.get(j) != cd["value"]:
            return False
    nums = [cd for cd in conds if cd["type"] not in ("signal", "stage")]
    if not nums:
        return True
    m = _metrics(bars[max(0, j - 249):j + 1][::-1])
    return all(m.get(cd["type"]) is not None and OPS[cd["op"]](m[cd["type"]], cd["value"]) for cd in nums)


def _metrics(b):
    """actions._metrics 와 같은 계산 (b = 최근 250봉, 0 = 그날)."""
    m = {}
    if len(b) < 2 or not b[0]["close"]:
        return m
    c = b[0]["close"]
    if b[1]["close"]:
        m["chg"] = (c / b[1]["close"] - 1) * 100
    v20 = [x["volume"] for x in b[1:21] if x["volume"]]
    if v20 and b[0]["volume"]:
        m["vol_x"] = b[0]["volume"] / (sum(v20) / len(v20))
    lows = [x["low"] for x in b if x["low"]]
    hi, lo = max(x["high"] for x in b), (min(lows) if lows else 0)
    if hi > lo:
        m["range_pos"] = (c - lo) / (hi - lo) * 100
        m["hi_pos"] = (b[0]["high"] - lo) / (hi - lo) * 100
    h20 = max(x["high"] for x in b[:20])
    if h20:
        m["from_high20"] = (c / h20 - 1) * 100
    return m


# ==================== 실행 · 저장 ====================

def run(sample: int = 0, years: int = 10, jobs: int = 1, parts=PARTS, seed: int = 1, cap_min: int = 0, log=print) -> dict:
    t0 = time.time()
    conn = db.connect(readonly=True)
    days = [r[0] for r in conn.execute("SELECT DISTINCT date FROM daily_bars WHERE is_final=1 ORDER BY date")]
    if len(days) < 400:
        raise SystemExit(f"일봉 날짜가 {len(days)}일뿐 — 백테스트하기엔 짧음")
    need = years * 250 + H_MAX
    start_day = days[-need] if len(days) > need + 300 else days[300]
    load_from = days[max(0, days.index(start_day) - 760)]
    rows = conn.execute("SELECT code, market, listed_shares FROM stocks").fetchall()
    codes = sorted(r[0] for r in rows if r[0].endswith("0"))
    if sample:
        random.Random(seed).shuffle(codes)
        codes = sorted(codes[:sample])
    ctx = {"market": {r[0]: r[1] for r in rows}, "start_day": start_day, "load_from": load_from, "parts": set(parts),
           "sector": {r[0]: r[1] for r in conn.execute("SELECT code, sector FROM stock_class")},
           "cap_min": cap_min, "shares": {r[0]: r[2] for r in rows if r[2]}}
    log(f"사건 백테스트 — {len(codes)}종목 · {start_day}~{days[-1]} · {', '.join(parts)} · 작업 {jobs}개"
        + (f" · 그날 시총 {cap_min:,}억 이상만" if cap_min else ""))
    mkt, tv_cut, vol_cut = _base_pass(conn, codes, load_from, start_day, log, cap_min, ctx["shares"])
    ctx.update(mkt=mkt, tv_cut=tv_cut, vol_cut=vol_cut, regime=_regime(conn))
    conn.close()
    log(f"  1차 끝 {time.time() - t0:.0f}초 — 사건 찾는 중")
    chunks = [codes[i::max(1, jobs * 8)] for i in range(max(1, jobs * 8))]
    acc = Acc()
    done = 0
    if jobs > 1:
        with mp.get_context("spawn").Pool(jobs) as pool:
            for st in pool.imap_unordered(_work, [(c, ctx) for c in chunks if c]):
                acc.merge(Acc.load(st))
                done += 1
                log(f"  2차 {done}/{len(chunks)} 묶음 · {time.time() - t0:.0f}초")
    else:
        for c in chunks:
            if c:
                acc.merge(Acc.load(_work((c, ctx))))
                done += 1
                log(f"  2차 {done}/{len(chunks)} 묶음 · {time.time() - t0:.0f}초")
    res = summarize(acc)
    out = {"name": "가격선·신호 사건" + (f" (시총 {cap_min:,}억+)" if cap_min else ""), "cap_min": cap_min, "made": datetime.now().strftime("%Y-%m-%d %H:%M"), "codes": len(codes),
           "from": start_day, "to": days[-1], "years": years, "parts": list(parts), "seconds": round(time.time() - t0),
           "params": {"HORIZONS": [str(h) for h in HORIZONS], "HOLDS": HOLDS, "STEP": STEP, "NEAR": NEAR, "DEDUP": DEDUP,
                      "STRONG_RANGE": STRONG_RANGE, "FAKE_DIST": FAKE_DIST, "JUDGE": JUDGE, "MIN_TV": MIN_TV,
                      "MIN_PRICE": MIN_PRICE, "sample": sample, "seed": seed, "cap_min": cap_min,
                      "RES_DAYS": RES_DAYS, "PIVOT_W": PIVOT_W, "TOUCH": TOUCH, "BOX_DAYS": BOX_DAYS, "BOX_MAX": BOX_MAX,
                      "NEAR_HIGH": NEAR_HIGH, "VOL_X": VOL_X, "POS_DAYS": POS_DAYS, "HIGH_POS": HIGH_POS, "LOW_POS": LOW_POS, "PRIOR_DAYS": PRIOR_DAYS, "BASE_WIN": BASE_WIN, "ON_JUDGE": ON_JUDGE},
           "rows": res}
    out["id"], out["path"] = save(out)
    return out


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS backtest_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, made_at TEXT NOT NULL,
        data_from TEXT, data_to TEXT, codes INTEGER, seconds INTEGER,
        params TEXT, summary TEXT, path TEXT)""")


def save(o: dict):
    """한 줄 요약(사건마다 전체 통계·판정)은 DB, 나눔까지 전체는 파일."""
    summ = {k: {h: r.get(h) for h in ("on", "5", "20", "60")} | {
        "verdict": r["verdict"], "verdict_on": r.get("verdict_on"), "hold_fail": r["hold_fail"], "mdd20": r["mdd20"], "ex_no2026": r["ex_no2026"],
        "groups": r["groups"]} for k, r in o["rows"].items()}
    with db.connect() as conn:
        ensure(conn)
        cur = conn.execute("INSERT INTO backtest_runs (name, made_at, data_from, data_to, codes, seconds, params, summary) "
                           "VALUES (?,?,?,?,?,?,?,?)",
                           (o["name"], o["made"], o["from"], o["to"], o["codes"], o["seconds"],
                            json.dumps(o["params"], ensure_ascii=False), json.dumps(summ, ensure_ascii=False)))
        rid = cur.lastrowid
        d = settings.DB_PATH.parent / "backtests"
        d.mkdir(exist_ok=True)
        path = str(d / f"{rid}.json")
        conn.execute("UPDATE backtest_runs SET path=? WHERE id=?", (path, rid))
    o["id"], o["path"] = rid, path
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(o, fp, ensure_ascii=False, indent=1)
    return rid, path


def previous(name: str, before_id: int):
    """같은 이름의 바로 전 실행 요약 (판정 바뀜 보기)."""
    with db.connect(readonly=True) as conn:
        try:
            r = conn.execute("SELECT id, made_at, summary FROM backtest_runs WHERE name=? AND id<? ORDER BY id DESC LIMIT 1",
                             (name, before_id)).fetchone()
        except Exception:
            return None
    return {"id": r[0], "made": r[1], "summary": json.loads(r[2])} if r else None


# ==================== 표 ====================

def _f(v, w=6, p=2):
    return " " * (w - 1) + "-" if v is None else f"{v:+{w}.{p}f}"


def report(o: dict, split_all: bool = False, keys=None) -> str:
    """큰 표 + 판정 통과(20일·하룻밤)한 사건의 나눔별 표. keys = 이 글자가 든 사건은 판정과 상관없이 나눔별로."""
    rows = o["rows"]
    L = [f"사건 백테스트 #{o.get('id', '')} — {o['codes']}종목 · {o['from']}~{o['to']} · {o['seconds']}초"
         + (f" · 그날 시총 {o['cap_min']:,}억 이상만" if o.get("cap_min") else ""),
         "초과 = 같은 날 대상 종목 평균 대비 %p · 하룻밤 = 종가 → 다음 날 시가 · 5/20/60 = 다음 날 시가 → h일 뒤 종가 · "
         "t = 달로 묶은 t · 유지 n일 = 그동안 선 위(아래) 마감한 뒤 산 것",
         f"판정(20일): ±{JUDGE['ex']}%p · |t|≥{JUDGE['t']:.0f} · 그룹 A·B 같은 방향 · 해마다 2/3 넘게 · 2026 빼도 같은 방향 · 사건 {JUDGE['min_n']}+ "
         f"/ 밤 판정 = 같은 기준을 하룻밤에 (±{ON_JUDGE}%p)", ""]
    head = (f"{'사건':44} {'개수':>8} {'실패%':>5} | {'하룻밤':>6} {'t':>5} | {'5일':>6} | {'20일':>6} {'t':>5} {'중앙':>6} {'이긴%':>4} "
            f"{'빠짐':>6} {'26빼':>6} | {'60일':>6} {'t':>5} | 판정 / 밤 판정")
    short = {"매수 검토 후보": "매수 후보", "조심 후보": "조심 후보", "알림용": "-", "표본 적음": "적음", None: "-"}

    def group(k):
        for i, p in enumerate(("모든 날", "1년", "전고점", "박스권", "52주 고점", "A ", "B ", "C ", "F ", "기준봉", "추세", "행동")):
            if k.startswith(p):
                return i
        return 10

    prev = previous(o["name"], o.get("id") or 10 ** 9)
    changed = []
    cur_g = None
    for k in sorted(rows, key=lambda k: (group(k), k)):
        r = rows[k]
        g = group(k)
        if g != cur_g:
            L += ["", head]
            cur_g = g
        a, b, c, on = r.get("5"), r.get("20"), r.get("60"), r.get("on")
        if not b:
            continue
        L.append(f"{k[:44]:44} {b['n']:8,} {('' if r['hold_fail'] is None else r['hold_fail']):>5} | "
                 f"{_f(on and on['ex'])} {_f(on and on['t'], 5, 1)} | {_f(a and a['ex'])} | {_f(b['ex'])} {_f(b['t'], 5, 1)} {_f(b.get('med'))} "
                 f"{b['win']:4d} {_f(r['mdd20'])} {_f(r['ex_no2026'])} | {_f(c and c['ex'])} {_f(c and c['t'], 5, 1)} | "
                 f"{r['verdict']} / {short.get(r.get('verdict_on'), r.get('verdict_on'))}")
        if prev and k in prev["summary"]:
            ps = prev["summary"][k]
            for f_, nm in (("verdict", "20일"), ("verdict_on", "하룻밤")):
                if ps.get(f_) and r.get(f_) and ps[f_] != r[f_]:
                    changed.append(f"  {k} ({nm}): {ps[f_]} → {r[f_]}")
    if prev:
        L += ["", f"지난 실행 #{prev['id']}({prev['made']}) 대비 판정 바뀜: {len(changed)}개"] + changed
    # 통과한 것(또는 전부·keys)은 나눔별로
    good = ("매수 검토 후보", "조심 후보")
    show = [k for k in rows if split_all or rows[k]["verdict"] in good or rows[k].get("verdict_on") in good
            or (keys and any(x in k for x in keys))]
    for k in sorted(show, key=lambda k: (group(k), k)):
        r = rows[k]
        L += ["", f"■ {k} — 20일 {r['verdict']} · 밤 {r.get('verdict_on') or '-'}"]
        L.append("  해마다 20일: " + " ".join(f"{y} {v['ex']:+.1f}({v['n']})" for y, v in r["years"].items()))
        if r.get("years_on"):
            L.append("  해마다 밤  : " + " ".join(f"{y} {v['ex']:+.2f}" for y, v in r["years_on"].items()))
        for dim, vals in r["split"].items():
            cells = []
            for v, hs in sorted(vals.items()):
                s20, son = hs.get("20"), hs.get("on")
                if s20:
                    cells.append(f"{v} {s20['ex']:+.2f}(t {_f(s20['t'], 1, 1).strip()}, {s20['n']:,}{'·적음' if s20['n'] < JUDGE['min_n'] else ''}"
                                 + (f", 밤 {son['ex']:+.2f}" if son else "") + ")")
            L.append(f"  {dim:6}: " + " · ".join(cells))
    L += ["", f"저장: DB backtest_runs #{o.get('id')} · {o.get('path')}"]
    return "\n".join(L)
