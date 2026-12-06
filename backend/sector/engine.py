"""주도섹터 엔진: DB 를 읽어 판단 층을 하루씩 순서대로 돌리고 결과를 저장한다 (명세서 0.3 [3]~[4]).

매번 전체 구간을 처음부터 다시 계산한다(결정적). 과거 구간은 '지금 확정된 구성'을 소급한 것이라
구성 확정일 이전 날짜는 ref=True ("참고용, 미래 정보 포함", 3.9) 로 표시한다.
t 일 판단에는 t 일 종가까지만 쓴다 (앞 날짜부터 하루씩 진행, 뒤 날짜 값을 읽지 않음).
"""
import json
from datetime import datetime, timezone

from .. import db
from . import load_config
from . import data as sdata
from .indicators import (atr, corr_beta, ema, lag, ratio, returns, rolling_max,
                         rolling_sum, sma, streak)
from .regime import RegimeState, conditions as d_conditions, step as regime_step
from .scoring import gated, percentiles, raw_score, rank_ok
from .state_machine import (CANDIDATE, LEADING, NEUTRAL, DayInput, ThemeState,
                            exits, rotation, step as state_step, warnings)
from .theme_index import build_index

META_KEY = "sector_engine"
COMPONENTS = ("M", "RSR", "RSM", "TVS", "dTVS", "BR50", "NH60", "FLOW", "LH")


def _rrg(rsr, rsm):
    if rsr is None or rsm is None:
        return None
    if rsr >= 100:
        return "Leading" if rsm >= 100 else "Weakening"
    return "Improving" if rsm >= 100 else "Lagging"


def load_members(conn) -> tuple:
    """확정 테마와 구성(core/related). 반환 (themes{id:row}, members{id:[(code,cls,pinned,eff)]})."""
    themes = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM sector_themes ORDER BY id")}
    members = {tid: [] for tid in themes}
    for r in conn.execute("SELECT theme_id, code, cls, pinned, effective_from FROM sector_members "
                          "WHERE cls IN ('core','related')"):
        if r["theme_id"] in members:
            members[r["theme_id"]].append((r["code"], r["cls"], r["pinned"], r["effective_from"]))
    return themes, members


def _ew_returns(codes, closes, dates):
    """동일가중 일간 수익률 (구성종목 배정·상관 계산용)."""
    out = [None]
    for i in range(1, len(dates)):
        rs = []
        for c in codes:
            a, b = closes[c][i - 1], closes[c][i]
            if a and b:
                rs.append(b / a - 1)
        out.append(sum(rs) / len(rs) if rs else None)
    return out


def assign_exclusive(members: dict, closes: dict, dates: list, window: int = 120) -> dict:
    """한 종목이 여러 테마에 걸리면 하나에만 배정 (3.7). pin 우선, 그다음
    '겹치는 종목을 모두 뺀' 테마 동일가중 수익률과의 120일 상관이 높은 쪽 (E3 는 아직 없음)."""
    where = {}
    for tid, ms in members.items():
        for code, cls, pinned, _ in ms:
            where.setdefault(code, []).append((tid, pinned))
    overlap = {c for c, ts in where.items() if len(ts) > 1}
    w0 = max(1, len(dates) - window)
    sub = dates[w0:]
    assign = {}
    ew_cache = {}
    for code, ts in where.items():
        if len(ts) == 1:
            assign[code] = ts[0][0]
            continue
        pins = [t for t, p in ts if p]
        if pins:
            assign[code] = min(pins)
            continue
        best, best_c = None, None
        r_code = returns([closes.get(code, [None] * len(dates))[i] for i in range(w0, len(dates))])
        for tid, _ in ts:
            if tid not in ew_cache:
                pure = [c for c, *_ in members[tid] if c not in overlap and c in closes]
                cl = {c: closes[c][w0:] for c in pure}
                ew_cache[tid] = _ew_returns(pure, cl, sub) if pure else [None] * len(sub)
            cor, _ = corr_beta(r_code, ew_cache[tid])
            if cor is not None and (best_c is None or cor > best_c):
                best, best_c = tid, cor
        assign[code] = best if best is not None else min(t for t, _ in ts)
    return assign


PREVIEW_KEY = "sector_kw_preview"
KW = "kw:"   # 키움 테마그룹 키 접두어 (후보 테마 id 는 정수)


def is_kw(t) -> bool:
    return isinstance(t, str) and t.startswith(KW)


def _kw_source(conn) -> tuple:
    """기준 집단 = 최신 키움 테마그룹 스냅숏. 그룹 하나를 테마 하나로 본다.
    구성 = 그 그룹 종목 중 시장 범위 안(코스피·코스닥 보통주), 시총 하한 없음, 동일 순수도.
    과거 구간도 오늘 구성 (키움 스냅숏 이력이 없음). 반환 (snapshot, themes, members)."""
    snap = conn.execute("SELECT MAX(date) FROM sector_kw_groups").fetchone()[0]
    if not snap:
        return None, {}, {}
    themes = {KW + r["grp_cd"]: {"id": KW + r["grp_cd"], "name": r["name"]} for r in conn.execute(
        "SELECT grp_cd, name FROM sector_kw_groups WHERE date=?", (snap,))}
    ok = {r[0] for r in conn.execute("SELECT code FROM stocks WHERE type IN ('거래소','코스닥') "
                                     "AND substr(code,6,1)='0'")}
    members = {g: [] for g in themes}
    for r in conn.execute("SELECT grp_cd, code FROM sector_kw_members WHERE date=?", (snap,)):
        k = KW + r["grp_cd"]
        if k in members and r["code"] in ok:
            members[k].append((r["code"], "related", 0, None))
    return snap, themes, members


def run(conn=None, log=print) -> dict:
    cfg = load_config()
    own = conn is None
    if own:
        conn = db.connect()
    try:
        return _run(conn, cfg, log)
    finally:
        if own:
            conn.close()


def _run(conn, cfg, log) -> dict:
    """후보 테마와 키움 테마그룹을 한 기준 집단으로 같이 계산한다.
    점수(백분위)·순위·국면 D1 은 이 집단 전체 기준 → 후보 테마를 몇 개 만들든 잣대가 흔들리지 않고,
    키움 그룹 하나를 그대로 후보 테마로 올리면 같은 점수가 나온다.
    저장: 후보 테마 → sector_daily, 키움 그룹 → meta(PREVIEW_KEY, 마지막 날 요약)."""
    ind, scfg = cfg["indicators"], cfg["states"]
    hist = cfg["engine"]["history_days"]
    dates = [r[0] for r in conn.execute(
        "SELECT date FROM sector_bench WHERE code='KOSPI' ORDER BY date DESC LIMIT ?", (hist,))][::-1]
    if len(dates) < 260:
        raise RuntimeError("KOSPI 일봉이 부족합니다 (sector_bench). 먼저 데이터 갱신을 실행하세요.")
    last_bar = conn.execute("SELECT MAX(date) FROM daily_bars WHERE code='005930'").fetchone()[0]
    dates = [d for d in dates if d <= (last_bar or dates[-1])]
    sdata.update_market(conn, dates)
    mkt = {r["date"]: dict(r) for r in conn.execute(
        "SELECT * FROM sector_market WHERE date>=?", (dates[0],))}
    bench = {}
    for r in conn.execute("SELECT code, date, close FROM sector_bench WHERE date>=?", (dates[0],)):
        bench.setdefault(r["code"], {})[r["date"]] = r["close"]
    kospi = [bench.get("KOSPI", {}).get(d) for d in dates]
    kosdaq = [bench.get("KOSDAQ", {}).get(d) for d in dates]
    k_ma50 = sma(kospi, cfg["regime"]["d2_kospi_ma"])
    k_ma200 = sma(kospi, cfg["score"]["bear"]["kospi_ma"])
    mkt_tv = [mkt.get(d, {}).get("tv_total") for d in dates]
    mkt_tv20 = rolling_sum(mkt_tv, ind["tvs"]["window"])

    themes, members = load_members(conn)
    kw_snap, kw_themes, kw_members = _kw_source(conn)
    codes = sorted({c for ms in (*members.values(), *kw_members.values()) for c, *_ in ms})
    stock = {r["code"]: dict(r) for r in conn.execute(
        f"SELECT code, name, market, listed_shares FROM stocks WHERE code IN ({','.join('?' * len(codes))})",
        codes)} if codes else {}
    raw = {c: {} for c in codes}
    for r in conn.execute(
            f"SELECT code, date, high, low, close, trade_value FROM daily_bars "
            f"WHERE date>=? AND code IN ({','.join('?' * len(codes))})", [dates[0], *codes]) if codes else []:
        raw[r["code"]][r["date"]] = (r["high"], r["low"], r["close"], r["trade_value"])
    flows = {c: {} for c in codes}
    for r in conn.execute(
            f"SELECT code, date, foreign_, institution FROM investor_flows "
            f"WHERE date>=? AND code IN ({','.join('?' * len(codes))})", [dates[0], *codes]) if codes else []:
        flows[r["code"]][r["date"]] = (r["foreign_"] or 0) + (r["institution"] or 0)
    closes = {c: [raw[c].get(d, (None,) * 4)[2] for d in dates] for c in codes}

    assign = assign_exclusive(members, closes, dates)   # 겹침 배정은 후보 테마끼리만
    purity = cfg["classification"]["purity"]
    final = {tid: [] for tid in themes}
    for tid, ms in members.items():
        for code, cls, pinned, eff in ms:
            if assign.get(code) == tid and code in stock:
                final[tid].append((code, purity[cls], cls, eff))
    for k, ms in kw_members.items():
        final[k] = [(code, purity[cls], cls, eff) for code, cls, pinned, eff in ms if code in stock]

    n_dates = len(dates)
    T = {}   # 테마별 시계열
    for tid, ms in final.items():
        mc = [m[0] for m in ms]
        cl = {c: {d: raw[c][d][2] for d in raw[c]} for c in mc}
        hi = {c: {d: raw[c][d][0] for d in raw[c]} for c in mc}
        lo = {c: {d: raw[c][d][1] for d in raw[c]} for c in mc}
        shares = {c: stock[c]["listed_shares"] or 0 for c in mc}
        pur = {c: p for c, p, *_ in ms}
        wb = {c: {d: v * shares[c] * pur[c] for d, v in cl[c].items()} for c in mc}
        idx = build_index(dates, cl, hi, lo, wb, cfg["index"]["cap"], cfg["index"]["base"])
        idx_eq = build_index(dates, cl, hi, lo, wb, cfg["index"]["cap"], cfg["index"]["base"], equal=True)
        I = [x[1] for x in idx]
        H = [x[2] for x in idx]
        L = [x[3] for x in idx]
        tv, mcap, fl = [], [], []
        for d in dates:
            tv.append(sum(raw[c][d][3] or 0 for c in mc if d in raw[c]))
            mcap.append(sum(raw[c][d][2] * shares[c] for c in mc if d in raw[c]))
            fs = [flows[c][d] for c in mc if d in flows[c]]
            fl.append(sum(fs) * 1e6 if fs else None)     # investor_flows 금액 = 백만원
        # 종목별 MA50 · 60일 신고가
        ma50_m = {c: sma(closes[c], 50) for c in mc}
        nh_m = {}
        for c in mc:
            mx = rolling_max(closes[c], ind["nh"]["window"])
            nh_m[c] = [closes[c][i] is not None and mx[i] is not None and closes[c][i] >= mx[i]
                       for i in range(n_dates)]
        br50, nh60, lh = [], [], []
        for i in range(n_dates):
            have = [c for c in mc if closes[c][i] is not None and ma50_m[c][i] is not None]
            br50.append(sum(closes[c][i] > ma50_m[c][i] for c in have) / len(have) if have else None)
            have60 = [c for c in mc if closes[c][i] is not None]
            rec = ind["nh"]["recent_days"]
            nh60.append(sum(any(nh_m[c][max(0, i - rec + 1): i + 1]) for c in have60) / len(have60)
                        if have60 else None)
            top = sorted([c for c in have], key=lambda c: -(closes[c][i] * shares[c]))[:ind["leaders_top_n"]]
            lh.append(sum(closes[c][i] > ma50_m[c][i] for c in top) / len(top) if top else None)
        ma20, ma50, ma200 = (sma(I, n) for n in ind["ma"])
        slope = [ratio(a, b) - 1 if ratio(a, b) is not None else None
                 for a, b in zip(ma50, lag(ma50, ind["ma50_slope_lookback"]))]
        rs = [ratio(a, b) for a, b in zip(I, kospi)]
        rs_e = ema(rs, ind["rs_ema"])
        rsr = [100 * a / b if a is not None and b else None for a, b in zip(rs, rs_e)]
        rsr_l = lag(rsr, ind["rsm_lookback"])
        rsm = [100 + (a - b) if a is not None and b is not None else None for a, b in zip(rsr, rsr_l)]
        rs_kq = [ratio(a, b) for a, b in zip(I, kosdaq)]
        rsr_kq = [100 * a / b if a is not None and b else None for a, b in zip(rs_kq, ema(rs_kq, ind["rs_ema"]))]
        mom = []
        wins, wts = ind["momentum"]["windows"], ind["momentum"]["weights"]
        for i in range(n_dates):
            xs = []
            for n in wins:
                if i - n < 0 or None in (I[i], I[i - n], kospi[i], kospi[i - n]):
                    xs = None
                    break
                xs.append(I[i] / I[i - n] - kospi[i] / kospi[i - n])
            mom.append(sum(w * x for w, x in zip(wts, xs)) if xs else None)
        tv20 = rolling_sum(tv, ind["tvs"]["window"])
        tvs = [ratio(a, b) for a, b in zip(tv20, mkt_tv20)]
        tvs_20 = lag(tvs, ind["tvs"]["window"])
        dtvs = [ratio(a, b) - 1 if ratio(a, b) is not None else None for a, b in zip(tvs, tvs_20)]
        tvs_max = rolling_max(tvs, ind["tvs"]["high_window"])
        tvs_hi = [ratio(a, b) for a, b in zip(tvs, tvs_max)]
        fl20 = rolling_sum(fl, ind["flow_window"])
        flow = [ratio(a, b) for a, b in zip(fl20, mcap)]
        atr20 = atr(H, L, I, ind["atr"])
        cmax = rolling_max(I, cfg["states"]["X"]["x4_window"])
        x4 = [None not in (cmax[i], atr20[i]) and (cmax[i] - I[i]) >= cfg["states"]["X"]["x4_atr"] * atr20[i]
              for i in range(n_dates)]
        rs_hi20 = [rs[i] is not None and i >= 19 and all(v is not None for v in rs[i - 19:i + 1])
                   and rs[i] >= max(rs[i - 19:i + 1]) for i in range(n_dates)]
        kq_cap = sum((raw[c].get(dates[-1], (0, 0, 0, 0))[2] or 0) * shares[c]
                     for c in mc if stock[c]["market"] == "KOSDAQ")
        effs = [m[3] for m in ms if m[3]]
        T[tid] = dict(
            I=I, Ieq=[x[1] for x in idx_eq], n_mem=[x[4] for x in idx], ma20=ma20, ma50=ma50, ma200=ma200,
            slope=slope, rs=rs, rsr=rsr, rsm=rsm, rsr_kq=rsr_kq, M=mom, tvs=tvs, tvs_20=tvs_20, dtvs=dtvs,
            tvs_hi=tvs_hi, br50=br50, nh60=nh60, flow=flow, lh=lh, atr=atr20, x4=x4, rs_hi20=rs_hi20,
            below_ma20=streak([None not in (I[i], ma20[i]) and I[i] < ma20[i] for i in range(n_dates)]),
            rsm_lt=streak([v is not None and v < 100 for v in rsm]),
            x1=streak([None not in (I[i], ma50[i], rsr[i]) and I[i] < ma50[i] and rsr[i] < 100
                        for i in range(n_dates)]),
            lag_s=streak([None not in (rsr[i], rsm[i]) and rsr[i] < 100 and rsm[i] < 100 for i in range(n_dates)]),
            x5=streak([None not in (I[i], ma50[i], slope[i]) and slope[i] < 0 and I[i] < ma50[i]
                        for i in range(n_dates)]),
            insufficient=len(mc) < cfg["themes"]["min_members"],
            kq_share=kq_cap / mcap[-1] if mcap[-1] else None,
            eff=min(effs) if effs else None, n=len(mc))

    # ---- 하루씩 진행: 점수 → 순위 → D → W/X/C → 신호등 ----
    weights = cfg["score"]["weights"]
    sm_n = cfg["score"]["smooth_ema"]
    alpha = 2.0 / (sm_n + 1)
    ema_seed = {t: [] for t in T}
    score = {t: [None] * n_dates for t in T}
    rawsc = {t: [None] * n_dates for t in T}
    pct_store = {t: [None] * n_dates for t in T}
    rank = {t: [None] * n_dates for t in T}
    state = {t: ThemeState() for t in T}
    st_hist = {t: [None] * n_dates for t in T}
    trans = []
    lt45 = {t: 0 for t in T}
    win = {}
    reg = RegimeState()
    reg_hist = [None] * n_dates
    day_out = {t: [None] * n_dates for t in T}
    g20 = cfg["score"].get("gate_ret20_min")
    for i, d in enumerate(dates):
        elig = [t for t in T if not T[t]["insufficient"]
                and None not in (T[t]["M"][i], T[t]["rsr"][i], T[t]["rsm"][i])]
        comp_vals = {
            "M": {t: T[t]["M"][i] for t in elig}, "RSR": {t: T[t]["rsr"][i] for t in elig},
            "RSM": {t: T[t]["rsm"][i] for t in elig}, "TVS": {t: T[t]["tvs"][i] for t in elig},
            "dTVS": {t: T[t]["dtvs"][i] for t in elig}, "BR50": {t: T[t]["br50"][i] for t in elig},
            "NH60": {t: T[t]["nh60"][i] for t in elig}, "FLOW": {t: T[t]["flow"][i] for t in elig},
            "LH": {t: T[t]["lh"][i] for t in elig}}
        pcts = {k: percentiles(v) for k, v in comp_vals.items()}
        if len(elig) >= 2:
            for t in elig:
                p = {k: pcts[k].get(t) for k in COMPONENTS}
                pct_store[t][i] = p
                r = raw_score(p, weights)
                rawsc[t][i] = r
                prev = score[t][i - 1] if i else None
                if prev is None:
                    ema_seed[t].append(r)
                    score[t][i] = sum(ema_seed[t]) / len(ema_seed[t]) if len(ema_seed[t]) >= sm_n else None
                else:
                    score[t][i] = alpha * r + (1 - alpha) * prev
        scored = sorted([t for t in elig if score[t][i] is not None], key=lambda t: -score[t][i])
        N = len(scored)
        for k, t in enumerate(scored):   # 동점은 같은 순위 (1 + 나보다 점수가 높은 테마 수)
            rank[t][i] = k + 1 if k == 0 or score[t][i] < score[scored[k - 1]][i] else rank[scored[k - 1]][i]
        # 시장 국면 D (모든 판단보다 먼저)
        below = [t for t in elig if T[t]["ma20"][i] is not None]
        d1r = (sum(T[t]["I"][i] < T[t]["ma20"][i] for t in below) / len(below)) if below else None
        dc = d_conditions(d1r, kospi[i], k_ma50[i], mkt.get(d, {}).get("above50"), cfg["regime"])
        reg = regime_step(reg, dc["cnt"], cfg["regime"], d)
        reg_hist[i] = {**dc, "d1_ratio": d1r, "kospi": kospi[i], "kospi_ma50": k_ma50[i],
                       "above50": mkt.get(d, {}).get("above50"), "on": reg.on, "since": reg.since,
                       "on_streak": reg.on_streak, "off_streak": reg.off_streak}
        bear = None not in (kospi[i], k_ma200[i]) and kospi[i] < k_ma200[i]
        reg_hist[i]["bear"] = bear
        reg_hist[i]["kospi_ma200"] = k_ma200[i]
        thr = cfg["score"]["bear"]["entry_score"] if bear else scfg["candidate"]["score"]
        # 주도 교체용: j 점수 > me 점수 연속일
        for a in scored:
            for b in scored:
                if a != b:
                    win[(a, b)] = win.get((a, b), 0) + 1 if score[a][i] > score[b][i] else 0
        prev_state = {t: state[t].state for t in T}
        tv_now = {t: T[t]["tvs"][i] for t in scored}
        tv_20 = {t: T[t]["tvs_20"][i] for t in scored}
        tv_hi = {t: T[t]["tvs_hi"][i] for t in scored}
        for t in T:
            sc = score[t][i]
            if sc is None or t not in scored:
                st_hist[t][i] = state[t].state
                continue
            lt45[t] = lt45[t] + 1 if sc < scfg["X"]["x3"] else 0
            I_t = T[t]["I"]
            r20 = I_t[i] / I_t[i - 20] - 1 if i >= 20 and I_t[i] and I_t[i - 20] else None
            gate_ok = None not in (T[t]["ma50"][i], T[t]["slope"][i]) and \
                I_t[i] > T[t]["ma50"][i] and T[t]["slope"][i] > 0 and \
                (g20 is None or (r20 is not None and r20 > g20))
            entry = gated(sc, gate_ok, cfg["score"]["trend_gate_cap"])
            v = {"score": sc, "br50": T[t]["br50"][i], "tvs_hi": T[t]["tvs_hi"][i], "lh": T[t]["lh"][i],
                 "rsm_lt100_streak": T[t]["rsm_lt"][i], "below_ma20_streak": T[t]["below_ma20"][i],
                 "x1_streak": T[t]["x1"][i], "lagging_streak": T[t]["lag_s"][i],
                 "score_lt45_streak": lt45[t], "x4": T[t]["x4"][i], "x5_streak": T[t]["x5"][i]}
            W = warnings(v, scfg)
            X = exits(v, scfg)
            c_to = rotation(t, tv_now, tv_20, tv_hi, prev_state, win, cfg["rotation"])
            if c_to:
                X.append("X6")
            di = DayInput(score=sc, entry_score=entry, gate_ok=gate_ok,
                          cand_rank_ok=rank_ok(rank[t][i], N, scfg, "candidate"),
                          lead_rank_ok=rank_ok(rank[t][i], N, scfg, "leading"),
                          entry_threshold=thr, W=W, X=X, rs_high20=T[t]["rs_hi20"][i])
            before = state[t].state
            state[t], why = state_step(state[t], di, scfg, d)
            st_hist[t][i] = state[t].state
            if state[t].state != before:
                trans.append({"date": d, "theme_id": t, "from": before, "to": state[t].state,
                              "why": why, "c_to": c_to})
            day_out[t][i] = {"W": W, "X": X, "c_to": c_to, "gate": gate_ok, "entry": entry,
                             "thr": thr, "bear": bear, "N": N}

    # 상태 연속 일수 (그 상태로 며칠째인가)
    sd = {}
    for t in T:
        run_ = []
        for i in range(n_dates):
            run_.append(run_[-1] + 1 if i and st_hist[t][i] == st_hist[t][i - 1] else 1)
        sd[t] = run_
    CAND = [t for t in T if not is_kw(t)]
    L = n_dates - 1
    kw_out = {}
    for t in T:
        if not is_kw(t):
            continue
        dd = day_out[t][L] or {}
        kw_out[t[len(KW):]] = {
            "n": T[t]["n"], "insufficient": T[t]["insufficient"], "score": score[t][L], "raw": rawsc[t][L],
            "rank": rank[t][L], "N": dd.get("N"), "state": st_hist[t][L], "state_days": sd[t][L],
            "pct": pct_store[t][L], "gate": dd.get("gate"), "W": dd.get("W"), "X": dd.get("X"),
            "M": T[t]["M"][L], "tvs": T[t]["tvs"][L], "dtvs": T[t]["dtvs"][L], "br50": T[t]["br50"][L],
            "flow": T[t]["flow"][L]}
    kw_names = {t: kw_themes[t]["name"] for t in kw_themes}

    # ---- 저장 ----
    keep = cfg["engine"]["store_days"]
    s0 = max(0, n_dates - keep)
    now = datetime.now(timezone.utc).isoformat()
    rows = []
    for t in CAND:
        S = T[t]
        for i in range(s0, n_dates):
            dd = day_out[t][i] or {}
            rows.append((dates[i], t, json.dumps({
                "I": S["I"][i], "Ieq": S["Ieq"][i], "ma20": S["ma20"][i], "ma50": S["ma50"][i],
                "ma200": S["ma200"][i], "slope": S["slope"][i], "rsr": S["rsr"][i], "rsm": S["rsm"][i],
                "rsr_kq": S["rsr_kq"][i], "M": S["M"][i], "tvs": S["tvs"][i], "dtvs": S["dtvs"][i],
                "tvs_hi": S["tvs_hi"][i], "br50": S["br50"][i], "nh60": S["nh60"][i], "flow": S["flow"][i],
                "lh": S["lh"][i], "atr": S["atr"][i], "raw": rawsc[t][i], "score": score[t][i],
                "pct": pct_store[t][i], "rank": rank[t][i], "state": st_hist[t][i], "sd": sd[t][i],
                "rrg": _rrg(S["rsr"][i], S["rsm"][i]), "n_mem": S["n_mem"][i],
                "ref": bool(S["eff"] is None or dates[i] < S["eff"]), **dd}, ensure_ascii=False)))

    # 겹침 점검 (3.1): 테마 지수 120일 상관 > 0.8 쌍
    w = cfg["classification"]["e4_review"]["window"]
    rets = {t: returns(T[t]["I"][-w - 1:]) for t in CAND}
    overlaps = []
    tl = list(CAND)
    for a in range(len(tl)):
        for b in range(a + 1, len(tl)):
            c, _ = corr_beta(rets[tl[a]], rets[tl[b]])
            if c is not None and c > cfg["themes"]["merge_corr"]:
                overlaps.append({"a": tl[a], "b": tl[b], "corr": round(c, 3)})
    # E4 (3.5): 그 종목을 뺀 테마 지수와의 120일 상관·베타 → 검토 목록
    e4 = {}
    rv = cfg["classification"]["e4_review"]
    sub = dates[-w - 1:]
    for tid, ms in final.items():
        if is_kw(tid):
            continue
        mc = [m[0] for m in ms]
        cl = {c: {d: raw[c][d][2] for d in raw[c] if d >= sub[0]} for c in mc}
        shares = {c: stock[c]["listed_shares"] or 0 for c in mc}
        pur = {c: p for c, p, *_ in ms}
        for c in mc:
            others = [o for o in mc if o != c]
            if not others:
                continue
            ex = build_index(sub, {o: cl[o] for o in others}, {o: cl[o] for o in others},
                             {o: cl[o] for o in others},
                             {o: {d: v * shares[o] * pur[o] for d, v in cl[o].items()} for o in others},
                             cfg["index"]["cap"])
            cor, beta = corr_beta(returns([cl[c].get(d) for d in sub]), returns([x[1] for x in ex]))
            e4.setdefault(str(tid), {})[c] = {
                "corr": None if cor is None else round(cor, 3), "beta": None if beta is None else round(beta, 3),
                "review": cor is not None and beta is not None and cor < rv["corr_max"] and beta < rv["beta_max"]}
    cands = _buy_candidates(cfg, T, {t: final[t] for t in CAND}, raw, closes, dates, st_hist, reg_hist[-1], stock)
    notes = []
    n_ok = sum(1 for t in CAND if not T[t]["insufficient"])
    # 수급(FLOW) 데이터 신선도: 투자자별 매매동향이 마지막 거래일까지 없으면 FLOW 는 50(중립)으로 계산된다
    fl_last = conn.execute(
        "SELECT MAX(date) FROM (SELECT date FROM investor_flows GROUP BY date HAVING COUNT(*) >= 100)").fetchone()[0]
    if not fl_last or fl_last < dates[-1]:
        notes.append(f"투자자별 매매동향(수급)이 {fl_last or '없음'}까지만 있어 FLOW 점수를 빼고(50 처리) 계산했습니다. "
                     "수급 수집 배치를 돌리면 다음 재계산부터 반영됩니다.")
    meta = {"computed_at": now, "last_date": dates[-1], "first_date": dates[s0],
            "assign": assign, "overlaps": overlaps, "e4": e4,
            "transitions": [x for x in trans if not is_kw(x["theme_id"])][-300:],
            "candidates": cands, "notes": notes, "kw_names": kw_names,
            "universe": sum(1 for t in T if not T[t]["insufficient"]),
            "themes": {str(t): {"n": T[t]["n"], "insufficient": T[t]["insufficient"],
                                "kq_share": T[t]["kq_share"], "eff": T[t]["eff"]} for t in CAND}}
    # 쓰기는 여기서 한꺼번에 (계산 중에는 잠금을 쥐지 않음 → 같은 시각 수집 배치가 막히지 않게)
    conn.execute("DELETE FROM sector_daily")
    conn.execute("DELETE FROM sector_regime")
    conn.executemany("INSERT INTO sector_daily(date,theme_id,data) VALUES(?,?,?)", rows)
    conn.executemany("INSERT INTO sector_regime(date,data) VALUES(?,?)",
                     [(dates[i], json.dumps(reg_hist[i])) for i in range(s0, n_dates) if reg_hist[i]])
    db.meta_set(conn, PREVIEW_KEY, json.dumps({"date": dates[-1], "snapshot": kw_snap, "themes": kw_out},
                                              ensure_ascii=False))
    db.meta_set(conn, META_KEY, json.dumps(meta, ensure_ascii=False))
    conn.commit()
    n_tr = sum(1 for x in trans if not is_kw(x["theme_id"]))
    log(f"[sector] 계산 완료: 후보 테마 {len(CAND)}개 (계산 가능 {n_ok}), 키움 그룹 {len(T) - len(CAND)}개, "
        f"{dates[s0]}~{dates[-1]}, 상태 변화 {n_tr}건")
    return {"themes": len(CAND), "ok": n_ok, "kw_groups": len(T) - len(CAND), "last_date": dates[-1],
            "transitions": n_tr}


def _buy_candidates(cfg, T, final, raw, closes, dates, st_hist, reg_last, stock) -> list:
    """매수 후보 (8.8): 주도 테마만, D 켜짐이면 중단 (+ block_in_bear: 코스피 < 200일선이어도 중단). core 우선, 종가 > MA50 > MA200,
    테마 지수 대비 20일 상대강도 상위 50%. 변동성 표시: 2.5×ATR20/종가 > 10%."""
    if reg_last and (reg_last.get("on") or (cfg["candidates"].get("block_in_bear") and reg_last.get("bear"))):
        return []
    cc = cfg["candidates"]
    out = []
    i = len(dates) - 1
    for t, ms in final.items():
        if st_hist[t][i] != LEADING:
            continue
        I = T[t]["I"]
        rows = []
        for code, p, cls, _ in ms:
            cl = closes[code]
            if cl[i] is None:
                continue
            m50, m200 = sma(cl, 50)[i], sma(cl, 200)[i]
            if None in (m50, m200) or not (cl[i] > m50 > m200):
                continue
            if i < 20 or cl[i - 20] is None:
                continue
            rel = (cl[i] / cl[i - 20]) / (I[i] / I[i - 20])
            hi = [raw[code].get(d, (None,) * 4)[0] for d in dates]
            lo = [raw[code].get(d, (None,) * 4)[1] for d in dates]
            a = atr(hi, lo, cl, cfg["indicators"]["atr"])[i]
            vol = a is not None and cc["vol_flag_atr_mult"] * a / cl[i] > cc["vol_flag_pct"]
            rows.append({"theme_id": t, "code": code, "name": stock[code]["name"], "cls": cls,
                         "close": cl[i], "rel20": round(rel, 4), "atr": a, "vol_flag": vol})
        rows.sort(key=lambda r: -r["rel20"])
        keep = rows[:max(1, int(len(rows) * cc["rs_top_pct"] + 0.999))] if rows else []
        keep.sort(key=lambda r: (r["cls"] != "core", -r["rel20"]))
        out.extend(keep)
    return out
