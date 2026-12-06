"""주도섹터 API (frontend/sector.html). 인증 게이트는 app.py 미들웨어가 /api 전체에 건다.

- 테마·구성 확정(사용자 결정)은 관리자만. 보유 종목은 아이디별 (본인 것만 수정, 관리자는 전부).
- 키움은 조회 전용 TR(ka90001/ka90002)만 쓴다. 주문 기능 없음.
"""
import json
import re
import threading
from datetime import datetime, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from .. import db
from ..sector import load_config
from ..sector.engine import META_KEY

router = APIRouter()


def _user(request: Request) -> dict:
    from .app import _current_user   # 순환 import 회피
    u = _current_user(request)
    if not u:
        raise HTTPException(401, "login required")
    return u


def _admin(request: Request) -> dict:
    u = _user(request)
    if u.get("role") != "admin":
        raise HTTPException(403, "테마·구성 확정은 관리자만 할 수 있습니다.")
    return u


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _rconn():
    return db.connect(readonly=True)


def _meta(conn) -> dict:
    raw = db.meta_get(conn, META_KEY)
    return json.loads(raw) if raw else {}


def _log(conn, actor, action, target, detail) -> None:
    conn.execute("INSERT INTO sector_change_log(at,actor,action,target,detail) VALUES(?,?,?,?,?)",
                 (_now(), actor, action, target, json.dumps(detail, ensure_ascii=False)))


# ---------------------------------------------------------------- 개요
@router.get("/api/sector/overview")
def overview():
    conn = _rconn()
    try:
        meta = _meta(conn)
        themes = {r["id"]: dict(r) for r in conn.execute("SELECT id, name, description, kw_groups FROM sector_themes")}
        last = meta.get("last_date")
        out = {"meta": {k: meta.get(k) for k in ("computed_at", "last_date", "first_date", "notes")},
               "theme_count": len(themes), "themes": [], "changes": [], "rrg": {}, "tvs": {},
               "candidates": meta.get("candidates", []), "regime": None, "regime_hist": [],
               "overlaps": [], "refresh": dict(_REFRESH)}
        if not last:
            return out
        dates = [r[0] for r in conn.execute(
            "SELECT DISTINCT date FROM sector_daily ORDER BY date DESC LIMIT 120")][::-1]
        rows = {}
        for r in conn.execute(f"SELECT date, theme_id, data FROM sector_daily WHERE date IN "
                              f"({','.join('?' * len(dates))})", dates):
            rows.setdefault(r["theme_id"], {})[r["date"]] = json.loads(r["data"])
        prev = dates[-2] if len(dates) > 1 else None
        tmeta = meta.get("themes", {})
        # 확정 구성 수 (core+related). n 은 엔진이 중복 종목을 한 테마에만 배정한 뒤 실제 계산에 쓴 수
        n_conf = dict(conn.execute("SELECT theme_id, COUNT(*) FROM sector_members WHERE cls!='exclude' "
                                   "GROUP BY theme_id").fetchall())
        for tid, th in themes.items():
            series = rows.get(tid, {})
            cur = series.get(last)
            if not cur:
                out["themes"].append({"id": tid, "name": th["name"], "pending": True,
                                      "n": tmeta.get(str(tid), {}).get("n", 0), "n_conf": n_conf.get(tid, 0)})
                continue
            p = series.get(prev) or {}
            out["themes"].append({
                "id": tid, "name": th["name"], **{k: cur.get(k) for k in (
                    "score", "raw", "rank", "state", "rrg", "tvs", "dtvs", "br50", "flow", "lh", "nh60",
                    "rsr", "rsm", "M", "gate", "entry", "W", "X", "c_to", "ref", "rsr_kq", "N", "bear", "thr")},
                "state_days": cur.get("sd"),
                "prev_rank": p.get("rank"), "prev_state": p.get("state"),
                "n": tmeta.get(str(tid), {}).get("n"), "insufficient": tmeta.get(str(tid), {}).get("insufficient"),
                "n_conf": n_conf.get(tid, 0), "kq_share": tmeta.get(str(tid), {}).get("kq_share")})
            out["rrg"][tid] = [{"d": d, "x": series[d].get("rsr"), "y": series[d].get("rsm")}
                               for d in dates[-10:] if d in series]
            out["tvs"][tid] = [series.get(d, {}).get("tvs") for d in dates]
        out["tvs_dates"] = dates
        out["themes"].sort(key=lambda t: (t.get("rank") is None, t.get("rank") or 0, t["name"]))
        names = {tid: th["name"] for tid, th in themes.items()}
        names.update({k: f"{v} (키움)" for k, v in (meta.get("kw_names") or {}).items()})
        out["universe"] = meta.get("universe")
        recent = set(dates[-5:])
        out["changes"] = [{**t, "name": names.get(t["theme_id"]),
                           "c_to_names": [names.get(x) for x in (t.get("c_to") or [])]}
                          for t in meta.get("transitions", []) if t["date"] in recent][::-1]
        reg = [(r["date"], json.loads(r["data"])) for r in conn.execute(
            "SELECT date, data FROM sector_regime ORDER BY date DESC LIMIT 30")][::-1]
        if reg:
            out["regime"] = {"date": reg[-1][0], **reg[-1][1]}
            out["regime_hist"] = [{"date": d, "on": v.get("on"), "cnt": v.get("cnt")} for d, v in reg]
        out["overlaps"] = [{**o, "a_name": names.get(o["a"]), "b_name": names.get(o["b"])}
                           for o in meta.get("overlaps", [])]
        for c in out["candidates"]:
            c["theme"] = names.get(c["theme_id"])
        return out
    finally:
        conn.close()


# 주체별 수급 표 (점수에는 안 씀 — 표시 전용). 기관 세부는 '기관 합계'에 포함된 항목.
FLOW_SUBJ = [("foreign_", "외국인", 0), ("individual", "개인", 0), ("institution", "기관 합계", 0),
             ("fin_invest", "금융투자", 1), ("trust", "투신", 1), ("private_fund", "사모펀드", 1),
             ("pension", "연기금", 1), ("insurance", "보험", 1), ("bank", "은행", 1),
             ("etc_fin", "기타금융", 1), ("nation", "국가", 1), ("etc_corp", "기타법인", 0)]


def theme_flows(conn, codes: list, days_n: int = 20, recent_n: int = 5) -> dict:
    """codes 합계 기준 최근 days_n 거래일 주체별 순매수·매수·매도 (금액 원 단위로 변환)."""
    days = [r[0] for r in conn.execute(
        "SELECT date FROM sector_bench WHERE code='KOSPI' ORDER BY date DESC LIMIT ?", (days_n,))]
    if not codes or not days:
        return {"days": [], "rows": []}
    recent = set(days[:recent_n])
    qc, qd = ",".join("?" * len(codes)), ",".join("?" * len(days))
    keys = [k for k, _, _ in FLOW_SUBJ]
    net20 = dict.fromkeys(keys, 0)
    net5 = dict.fromkeys(keys, 0)
    buy = dict.fromkeys(keys, 0)
    sell = dict.fromkeys(keys, 0)
    gnet5 = dict.fromkeys(keys, 0)
    g5_days = set()
    net_days, gross_days, net5_days = set(), set(), set()
    for r in conn.execute(f"SELECT date, {', '.join(f'SUM({k})' for k in keys)}, COUNT(*) FROM investor_flows "
                          f"WHERE code IN ({qc}) AND date IN ({qd}) GROUP BY date", [*codes, *days]):
        if r[-1] < len(codes) * 0.5:      # 그날 종목 절반도 안 들어왔으면 빠진 날로 본다
            continue
        net_days.add(r[0])
        for i, k in enumerate(keys):
            v = (r[1 + i] or 0) * 1e6     # 백만원 → 원
            net20[k] += v
            if r[0] in recent:
                net5[k] += v
                net5_days.add(r[0])
    cols = [f"SUM(b_{k}), SUM(s_{k})" for k in keys]
    for r in conn.execute(f"SELECT date, {', '.join(cols)}, COUNT(*) FROM investor_gross "
                          f"WHERE code IN ({qc}) AND date IN ({qd}) GROUP BY date", [*codes, *days]):
        if r[-1] < len(codes) * 0.5:
            continue
        gross_days.add(r[0])
        for i, k in enumerate(keys):
            b, sl = (r[1 + 2 * i] or 0) * 1e6, (r[2 + 2 * i] or 0) * 1e6
            buy[k] += b
            sell[k] += sl
            if r[0] in recent:
                gnet5[k] += b - sl
                g5_days.add(r[0])
    tv = conn.execute(f"SELECT SUM(trade_value) FROM daily_bars WHERE code IN ({qc}) AND date IN ({qd})",
                      [*codes, *sorted(gross_days or days)]).fetchone()[0] or 0
    mcap = 0
    for c in codes:
        r = conn.execute("SELECT b.close * s.listed_shares FROM daily_bars b JOIN stocks s ON s.code=b.code "
                         "WHERE b.code=? ORDER BY b.date DESC LIMIT 1", (c,)).fetchone()
        mcap += (r[0] or 0) if r else 0
    has_g = bool(gross_days)
    # 순매수 이력이 매수·매도 금액보다 짧으면 (수집이 밀린 경우) 순매수 = 매수 − 매도 로 대신 계산
    net_src = "flows"
    if len(gross_days) > len(net_days):
        net_src = "gross"
        net20 = {k: buy[k] - sell[k] for k in keys}
        net5 = gnet5
        net_days, net5_days = gross_days, g5_days
    # 매수·매도 금액이 있는 종목 수 (새로 넣은 구성종목은 다음 저녁 수집부터 채워짐)
    g_have = conn.execute(f"SELECT COUNT(DISTINCT code) FROM investor_gross WHERE code IN ({qc}) AND date IN ({qd})",
                          [*codes, *days]).fetchone()[0]
    rows = [{"key": k, "label": lb, "sub": sub, "net20": net20[k] if net_days else None,
             "net5": net5[k] if net5_days else None,
             "net_mcap": net20[k] / mcap if net_days and mcap else None,
             "buy": buy[k] if has_g else None, "sell": sell[k] if has_g else None,
             "buy_share": buy[k] / tv if has_g and tv else None} for k, lb, sub in FLOW_SUBJ]
    return {"days": [days[-1], days[0]], "n_codes": len(codes), "net_days": len(net_days),
            "net_last": max(net_days) if net_days else None, "gross_days": len(gross_days),
            "gross_last": max(gross_days) if gross_days else None, "gross_codes": g_have,
            "net5_days": len(net5_days), "net_src": net_src, "mcap": mcap, "tv": tv, "rows": rows}


@router.get("/api/sector/theme/{tid}")
def theme_detail(tid: int):
    conn = _rconn()
    try:
        th = conn.execute("SELECT * FROM sector_themes WHERE id=?", (tid,)).fetchone()
        if not th:
            raise HTTPException(404, "테마 없음")
        meta = _meta(conn)
        ser = [(r["date"], json.loads(r["data"])) for r in conn.execute(
            "SELECT date, data FROM sector_daily WHERE theme_id=? ORDER BY date", (tid,))]
        bench = {r["date"]: r["close"] for r in conn.execute(
            "SELECT date, close FROM sector_bench WHERE code='KOSPI' AND date>=?",
            (ser[0][0] if ser else "99999999",))}
        assign = meta.get("assign", {})
        e4 = meta.get("e4", {}).get(str(tid), {})
        mem = []
        for r in conn.execute(
                "SELECT m.code, m.cls, m.pinned, m.effective_from, s.name, s.market, s.listed_shares "
                "FROM sector_members m JOIN stocks s ON s.code=m.code WHERE m.theme_id=? AND m.cls!='exclude' "
                "ORDER BY m.cls, s.name", (tid,)):
            last = conn.execute("SELECT close FROM daily_bars WHERE code=? ORDER BY date DESC LIMIT 1",
                                (r["code"],)).fetchone()
            mem.append({**dict(r), "mcap": (last[0] * (r["listed_shares"] or 0)) if last else None,
                        "assigned_here": assign.get(r["code"]) == tid,
                        "assigned_to": assign.get(r["code"]), "e4": e4.get(r["code"])})
        return {"theme": dict(th), "series": [{"d": d, "I": v.get("I"), "Ieq": v.get("Ieq"),
                                              "ma50": v.get("ma50"), "kospi": bench.get(d),
                                              "state": v.get("state"), "score": v.get("score"),
                                              "ref": v.get("ref")} for d, v in ser],
                "last": ser[-1][1] if ser else None, "members": mem,
                "flows": theme_flows(conn, [m["code"] for m in mem])}
    finally:
        conn.close()


# ---------------------------------------------------------------- 키움 테마 후보
def _latest_snapshot(conn):
    r = conn.execute("SELECT MAX(date) FROM sector_kw_groups").fetchone()
    return r[0] if r else None


@router.get("/api/sector/kw-groups")
def kw_groups():
    """테마 후보 (3.1 ③ 키움 테마그룹 중 최근 20일 거래대금 상위) + 새 테마 후보 (3.8)."""
    cfg = load_config()
    conn = _rconn()
    try:
        snap = _latest_snapshot(conn)
        if not snap:
            return {"snapshot": None, "groups": [], "new_candidates": []}
        groups = {r["grp_cd"]: {"grp_cd": r["grp_cd"], "name": r["name"], "codes": []}
                  for r in conn.execute("SELECT grp_cd, name FROM sector_kw_groups WHERE date=?", (snap,))}
        for r in conn.execute("SELECT grp_cd, code FROM sector_kw_members WHERE date=?", (snap,)):
            if r["grp_cd"] in groups:
                groups[r["grp_cd"]]["codes"].append(r["code"])
        days = [r[0] for r in conn.execute(
            "SELECT date FROM sector_bench WHERE code='KOSPI' AND date<=? ORDER BY date DESC LIMIT 40", (snap,))]
        tv = {}
        if days:
            for r in conn.execute("SELECT code, date, trade_value FROM daily_bars WHERE date>=? AND date<=?",
                                  (days[-1], days[0])):
                tv.setdefault(r["code"], {})[r["date"]] = r["trade_value"] or 0
        now20, prev20 = set(days[:20]), set(days[20:40])
        mapped = set()
        confirmed = set()
        names = {}
        for r in conn.execute("SELECT id, name, kw_groups FROM sector_themes"):
            names[r["id"]] = r["name"]
            for g in json.loads(r["kw_groups"] or "[]"):
                mapped.add(str(g))
        for r in conn.execute("SELECT code FROM sector_members WHERE cls IN ('core','related')"):
            confirmed.add(r["code"])
        snames = dict(conn.execute("SELECT code, name FROM stocks").fetchall())
        # 종목별 초과수익 = 그룹 '초과수익'과 같은 식: 20·60·120거래일 수익률 − 코스피 (가중 0.4·0.3·0.3)
        mo = cfg["indicators"]["momentum"]
        last_bar = conn.execute("SELECT MAX(date) FROM daily_bars WHERE code='005930'").fetchone()[0] or snap
        mdays = [r[0] for r in conn.execute(
            "SELECT date FROM sector_bench WHERE code='KOSPI' AND date<=? ORDER BY date DESC LIMIT ?",
            (last_bar, max(mo["windows"]) + 1))]
        mom_s = {}
        if len(mdays) > max(mo["windows"]):
            pts = [mdays[0]] + [mdays[n] for n in mo["windows"]]
            kp = dict(conn.execute(f"SELECT date, close FROM sector_bench WHERE code='KOSPI' AND date IN "
                                   f"({','.join('?' * len(pts))})", pts).fetchall())
            px = {}
            for r in conn.execute(f"SELECT code, date, close FROM daily_bars WHERE date IN ({','.join('?' * len(pts))}) "
                                  "AND code IN (SELECT code FROM sector_kw_members WHERE date=?)", [*pts, snap]):
                px.setdefault(r[0], {})[r[1]] = r[2]
            for c, cp in px.items():
                rets = [cp[mdays[0]] / cp[mdays[n]] - 1 if cp.get(mdays[0]) and cp.get(mdays[n]) else None
                        for n in mo["windows"]]
                ex = [None if x is None or not kp.get(mdays[n]) else x - (kp[mdays[0]] / kp[mdays[n]] - 1)
                      for x, n in zip(rets, mo["windows"])]
                mom_s[c] = {"M": sum(w * x for w, x in zip(mo["weights"], ex)) if None not in ex else None,
                            "r": rets}
        pv_raw = conn.execute("SELECT value FROM meta WHERE key='sector_kw_preview'").fetchone()
        pv = json.loads(pv_raw[0]) if pv_raw else {}
        pvt = pv.get("themes", {}) if pv.get("snapshot") == snap else {}
        out = []
        for g in groups.values():
            cs = g["codes"]
            tv_c = {c: sum(v for d, v in tv.get(c, {}).items() if d in now20) for c in cs}
            tvp_c = {c: sum(v for d, v in tv.get(c, {}).items() if d in prev20) for c in cs}
            stocks = sorted(({"code": c, "name": snames.get(c) or c, "tv20": tv_c[c], "in": c in confirmed,
                              "M": mom_s.get(c, {}).get("M"), "r": mom_s.get(c, {}).get("r"),
                              "growth": (tv_c[c] / tvp_c[c] - 1) if tvp_c[c] else None}
                             for c in cs), key=lambda x: -x["tv20"])
            t_now = sum(v for c in cs for d, v in tv.get(c, {}).items() if d in now20)
            t_prev = sum(v for c in cs for d, v in tv.get(c, {}).items() if d in prev20)
            overlap = (sum(c in confirmed for c in cs) / len(cs)) if cs else 0
            out.append({"grp_cd": g["grp_cd"], "name": g["name"], "n": len(cs), "tv20": t_now,
                        "growth": (t_now / t_prev - 1) if t_prev else None, "overlap": overlap,
                        "mapped": g["grp_cd"] in mapped, "stocks": stocks,
                        "pv": {k: pvt[g["grp_cd"]].get(k) for k in
                               ("score", "rank", "N", "state", "M", "dtvs", "insufficient", "n", "gate",
                                "state_days")} if g["grp_cd"] in pvt else None})
        out.sort(key=lambda x: -x["tv20"])
        nt = cfg["themes"]["new_theme"]
        growth = sorted([g for g in out if g["growth"] is not None and g["n"] >= 3],
                        key=lambda x: -x["growth"])[:nt["top_n"]]
        new_c = [g for g in growth if g["overlap"] < nt["max_overlap"] and not g["mapped"]]
        return {"snapshot": snap, "pv_date": pv.get("date") if pvt else None, "mom_windows": mo["windows"],
                "groups": out[:cfg["themes"]["candidate_top_n"]], "all_groups": out,
                "new_candidates": new_c}
    finally:
        conn.close()


# ---------------------------------------------------------------- 테마 확정 (관리자)
def _clean_theme(body: dict) -> dict:
    name = str(body.get("name") or "").strip()
    if not name or len(name) > 40:
        raise HTTPException(400, "테마 이름(1~40자)을 넣으세요.")
    groups = [str(g).strip() for g in (body.get("kw_groups") or []) if str(g).strip()]
    etfs = [str(e).strip() for e in (body.get("etfs") or []) if re.fullmatch(r"[0-9A-Z]{6}", str(e).strip())]
    return {"name": name, "description": str(body.get("description") or "").strip()[:300],
            "keywords": str(body.get("keywords") or "").strip()[:300],
            "kw_groups": json.dumps(groups), "etfs": json.dumps(etfs)}


@router.post("/api/sector/themes")
def theme_create(request: Request, body: dict = Body(...)):
    u = _admin(request)
    t = _clean_theme(body)
    conn = db.connect()
    try:
        if conn.execute("SELECT 1 FROM sector_themes WHERE name=?", (t["name"],)).fetchone():
            raise HTTPException(400, "같은 이름의 테마가 있습니다.")
        tid = conn.execute("INSERT INTO sector_themes(name,description,keywords,kw_groups,etfs,created_by,created_at) "
                           "VALUES(?,?,?,?,?,?,?)", (t["name"], t["description"], t["keywords"], t["kw_groups"],
                                                     t["etfs"], u["username"], _now())).lastrowid
        _log(conn, u["username"], "theme_create", t["name"], t)
        conn.commit()
        return {"ok": True, "id": tid}
    finally:
        conn.close()


@router.put("/api/sector/themes/{tid}")
def theme_update(tid: int, request: Request, body: dict = Body(...)):
    u = _admin(request)
    t = _clean_theme(body)
    conn = db.connect()
    try:
        old = conn.execute("SELECT * FROM sector_themes WHERE id=?", (tid,)).fetchone()
        if not old:
            raise HTTPException(404, "테마 없음")
        conn.execute("UPDATE sector_themes SET name=?, description=?, keywords=?, kw_groups=?, etfs=?, "
                     "updated_by=?, updated_at=? WHERE id=?", (t["name"], t["description"], t["keywords"],
                                                              t["kw_groups"], t["etfs"], u["username"], _now(), tid))
        _log(conn, u["username"], "theme_update", t["name"], {"before": dict(old), "after": t})
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.delete("/api/sector/themes/{tid}")
def theme_delete(tid: int, request: Request):
    u = _admin(request)
    conn = db.connect()
    try:
        old = conn.execute("SELECT * FROM sector_themes WHERE id=?", (tid,)).fetchone()
        if not old:
            raise HTTPException(404, "테마 없음")
        mem = [dict(r) for r in conn.execute("SELECT * FROM sector_members WHERE theme_id=?", (tid,))]
        conn.execute("DELETE FROM sector_members WHERE theme_id=?", (tid,))
        conn.execute("DELETE FROM sector_themes WHERE id=?", (tid,))
        conn.execute("DELETE FROM sector_daily WHERE theme_id=?", (tid,))
        _log(conn, u["username"], "theme_delete", old["name"], {"theme": dict(old), "members": mem})
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.get("/api/sector/themes/{tid}/member-candidates")
def member_candidates(tid: int):
    """구성종목 확정 팝업: E1(ETF, 소스 미확정) · E2(키움 테마) · E3(없음) · E4(상관·베타) 증거표."""
    cfg = load_config()
    conn = _rconn()
    try:
        th = conn.execute("SELECT * FROM sector_themes WHERE id=?", (tid,)).fetchone()
        if not th:
            raise HTTPException(404, "테마 없음")
        snap = _latest_snapshot(conn)
        groups = json.loads(th["kw_groups"] or "[]")
        e2 = {}
        if snap and groups:
            for r in conn.execute(f"SELECT m.code, g.name FROM sector_kw_members m JOIN sector_kw_groups g "
                                  f"ON g.date=m.date AND g.grp_cd=m.grp_cd WHERE m.date=? AND m.grp_cd IN "
                                  f"({','.join('?' * len(groups))})", [snap, *groups]):
                e2.setdefault(r["code"], []).append(r["name"])
        cur = {r["code"]: dict(r) for r in conn.execute("SELECT * FROM sector_members WHERE theme_id=?", (tid,))}
        others = {}
        for r in conn.execute("SELECT m.code, t.name FROM sector_members m JOIN sector_themes t ON t.id=m.theme_id "
                              "WHERE m.theme_id!=? AND m.cls IN ('core','related')", (tid,)):
            others.setdefault(r["code"], []).append(r["name"])
        meta = _meta(conn)
        e4 = meta.get("e4", {}).get(str(tid), {})
        codes = sorted(set(e2) | set(cur))
        days = [r[0] for r in conn.execute(
            "SELECT date FROM sector_bench WHERE code='KOSPI' ORDER BY date DESC LIMIT 20")]
        out = []
        for c in codes:
            s = conn.execute("SELECT name, market, type, listed_shares FROM stocks WHERE code=?", (c,)).fetchone()
            if not s:
                continue
            bars = conn.execute("SELECT date, close, trade_value FROM daily_bars WHERE code=? ORDER BY date DESC "
                                "LIMIT 20", (c,)).fetchall()
            close = bars[0]["close"] if bars else None
            mcap = close * (s["listed_shares"] or 0) if close else None
            tv20 = sum(b["trade_value"] or 0 for b in bars) / len(bars) if bars else None
            common = s["type"] in ("거래소", "코스닥") and c[5] == "0"
            small = mcap is not None and mcap < cfg["themes"]["mcap_min"]
            tvmin = cfg["themes"]["trading_value_min_20d"]
            low_tv = tvmin is not None and tv20 is not None and tv20 < tvmin
            suggest = (cur[c]["cls"] if c in cur else
                       ("related" if c in e2 and common and not small and not low_tv else "exclude"))
            out.append({"code": c, "name": s["name"], "market": s["market"], "E1": None,
                        "E2": 1 if c in e2 else 0, "E2_groups": e2.get(c, []), "E3": None,
                        "E4": e4.get(c), "mcap": mcap, "tv20": tv20, "small": small, "low_tv": low_tv,
                        "not_common": not common, "other_themes": others.get(c, []),
                        "cls": cur[c]["cls"] if c in cur else None, "pinned": bool(cur.get(c, {}).get("pinned")),
                        "suggest": suggest})
        out.sort(key=lambda x: (x["cls"] is None, -(x["mcap"] or 0)))
        return {"theme": dict(th), "snapshot": snap, "members": out, "last_days": days[:1],
                "rule_note": "E3(사업보고서 관련 매출 비중)가 아직 없어 명세서 3.6 자동 분류 대신 "
                             "사용자가 core/related/제외를 정합니다 (E3 연결 후 자동 분류로 전환)."}
    finally:
        conn.close()


@router.put("/api/sector/themes/{tid}/members")
def members_save(tid: int, request: Request, body: dict = Body(...)):
    u = _admin(request)
    items = body.get("members") or []
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM sector_themes WHERE id=?", (tid,)).fetchone():
            raise HTTPException(404, "테마 없음")
        # 승인 다음 거래일부터 적용 (3.9) — 다음 거래일을 아직 모르면 '오늘 이후 첫 거래일'로 둔다
        today = datetime.now().strftime("%Y%m%d")
        nxt = conn.execute("SELECT MIN(date) FROM sector_bench WHERE code='KOSPI' AND date>?", (today,)).fetchone()[0]
        eff = nxt or f"{today}+1"
        before = {r["code"]: dict(r) for r in conn.execute("SELECT * FROM sector_members WHERE theme_id=?", (tid,))}
        changes = []
        for it in items:
            code = str(it.get("code") or "").strip()
            cls = it.get("cls")
            if not re.fullmatch(r"[0-9A-Z]{6}", code) or cls not in ("core", "related", "exclude"):
                continue
            pinned = 1 if it.get("pinned") else 0
            old = before.get(code)
            if old and old["cls"] == cls and old["pinned"] == pinned:
                continue
            ev = json.dumps(it.get("evidence") or {}, ensure_ascii=False)
            conn.execute("INSERT INTO sector_members(theme_id,code,cls,pinned,evidence,effective_from,approved_by,approved_at) "
                         "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(theme_id,code) DO UPDATE SET cls=excluded.cls, "
                         "pinned=excluded.pinned, evidence=excluded.evidence, effective_from=excluded.effective_from, "
                         "approved_by=excluded.approved_by, approved_at=excluded.approved_at",
                         (tid, code, cls, pinned, ev, eff, u["username"], _now()))
            nm = conn.execute("SELECT name FROM stocks WHERE code=?", (code,)).fetchone()
            changes.append({"code": code, "name": nm[0] if nm else None,
                            "from": old["cls"] if old else None, "to": cls, "pinned": pinned})
        if changes:
            _log(conn, u["username"], "members_update", str(tid), changes)
        conn.commit()
        return {"ok": True, "changed": len(changes), "effective_from": eff}
    finally:
        conn.close()


@router.get("/api/sector/change-log")
def change_log(limit: int = 100):
    conn = _rconn()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM sector_change_log ORDER BY id DESC LIMIT ?", (min(limit, 500),))]
    finally:
        conn.close()


# ---------------------------------------------------------------- 데이터 갱신·재계산 (관리자)
_REFRESH = {"running": False, "started_at": None, "finished_at": None, "result": None, "error": None}
_REFRESH_LOCK = threading.Lock()


def run_refresh(snapshot: bool = True, log=print) -> dict:
    """키움 테마 스냅숏(조회 전용) → 지수 일봉 → 시장 합계·엔진 계산. 배치와 버튼이 같이 쓴다."""
    from ..collector import session
    from ..sector import data as sdata, engine
    conn = db.connect()
    res = {}
    try:
        if snapshot:
            from ..kiwoom.client import KiwoomClient
            client = KiwoomClient()
            try:
                res["kiwoom"] = sdata.snapshot_kiwoom_themes(client, conn, session.today_kst())
            finally:
                client.close()
        res["bench"] = sdata.update_bench(conn)
        res["engine"] = engine.run(conn, log=log)
        return res
    finally:
        conn.close()


@router.post("/api/sector/refresh")
def refresh(request: Request, body: dict = Body(default={})):
    _admin(request)
    with _REFRESH_LOCK:
        if _REFRESH["running"]:
            return {"ok": False, "detail": "이미 실행 중입니다.", **_REFRESH}
        _REFRESH.update(running=True, started_at=_now(), finished_at=None, result=None, error=None)

    def work():
        try:
            _REFRESH["result"] = run_refresh(snapshot=bool(body.get("snapshot", True)))
        except Exception as e:  # 화면에 그대로 보여 준다
            _REFRESH["error"] = f"{type(e).__name__}: {e}"
        finally:
            _REFRESH.update(running=False, finished_at=_now())

    threading.Thread(target=work, daemon=True, name="sector-refresh").start()
    return {"ok": True, **_REFRESH}


@router.get("/api/sector/refresh")
def refresh_status():
    return dict(_REFRESH)


# ---------------------------------------------------------------- 보유 종목 (아이디별)
def _holding_row(conn, hid):
    r = conn.execute("SELECT * FROM sector_holdings WHERE id=? AND deleted=0", (hid,)).fetchone()
    if not r:
        raise HTTPException(404, "보유 종목 없음")
    return dict(r)


def _clean_holding(conn, body: dict) -> dict:
    code = str(body.get("code") or "").strip()
    if not conn.execute("SELECT 1 FROM stocks WHERE code=?", (code,)).fetchone():
        raise HTTPException(400, "종목을 검색해서 고르세요.")
    try:
        price = float(str(body.get("buy_price")).replace(",", ""))
    except (TypeError, ValueError):
        raise HTTPException(400, "매수가격을 숫자로 넣으세요.")
    if not (0 < price < 1e9):
        raise HTTPException(400, "매수가격이 올바르지 않습니다.")
    d = str(body.get("buy_date") or "").replace("-", "").strip()
    try:
        dt = datetime.strptime(d, "%Y%m%d")
    except ValueError:
        raise HTTPException(400, "매수 날짜를 YYYY-MM-DD 로 넣으세요.")
    if dt > datetime.now() or d < "19900101":
        raise HTTPException(400, "매수 날짜가 올바르지 않습니다.")
    return {"code": code, "buy_price": price, "buy_date": d}


def _hlog(conn, hid, owner, actor, action, before, after):
    conn.execute("INSERT INTO sector_holdings_log(holding_id,owner,actor,action,before,after,at) VALUES(?,?,?,?,?,?,?)",
                 (hid, owner, actor, action, json.dumps(before, ensure_ascii=False) if before else None,
                  json.dumps(after, ensure_ascii=False) if after else None, _now()))


@router.get("/api/sector/holdings")
def holdings(request: Request):
    from ..sector.portfolio import analyze
    u = _user(request)
    cfg = load_config()
    conn = _rconn()
    try:
        meta = _meta(conn)
        themes = {r["id"]: dict(r) for r in conn.execute("SELECT id, name FROM sector_themes")}
        regime = {r["date"]: json.loads(r["data"]) for r in conn.execute("SELECT date, data FROM sector_regime")}
        assign = {k: int(v) for k, v in meta.get("assign", {}).items() if v is not None}
        out = {}
        for r in conn.execute("SELECT h.*, s.name FROM sector_holdings h JOIN stocks s ON s.code=h.code "
                              "WHERE h.deleted=0 ORDER BY h.username, h.buy_date"):
            h = dict(r)
            try:
                a = analyze(conn, h, assign, themes, regime, cfg)
            except Exception as e:
                a = {**h, "error": f"{type(e).__name__}: {e}"}
            a["can_edit"] = (h["username"] == u["username"] or u.get("role") == "admin")
            a["created_at"], a["updated_at"] = h["created_at"], h["updated_at"]
            out.setdefault(h["username"], []).append(a)
        return {"me": u["username"], "users": [{"username": k, "items": v} for k, v in out.items()],
                "computed_at": meta.get("computed_at")}
    finally:
        conn.close()


@router.post("/api/sector/holdings")
def holding_create(request: Request, body: dict = Body(...)):
    u = _user(request)
    conn = db.connect()
    try:
        h = _clean_holding(conn, body)
        hid = conn.execute("INSERT INTO sector_holdings(username,code,buy_price,buy_date,created_at) VALUES(?,?,?,?,?)",
                           (u["username"], h["code"], h["buy_price"], h["buy_date"], _now())).lastrowid
        _hlog(conn, hid, u["username"], u["username"], "create", None, h)
        conn.commit()
        return {"ok": True, "id": hid}
    finally:
        conn.close()


@router.put("/api/sector/holdings/{hid}")
def holding_update(hid: int, request: Request, body: dict = Body(...)):
    u = _user(request)
    conn = db.connect()
    try:
        old = _holding_row(conn, hid)
        if old["username"] != u["username"] and u.get("role") != "admin":
            raise HTTPException(403, "본인 보유 종목만 수정할 수 있습니다.")
        h = _clean_holding(conn, body)
        conn.execute("UPDATE sector_holdings SET code=?, buy_price=?, buy_date=?, updated_at=? WHERE id=?",
                     (h["code"], h["buy_price"], h["buy_date"], _now(), hid))
        _hlog(conn, hid, old["username"], u["username"], "update",
              {k: old[k] for k in ("code", "buy_price", "buy_date")}, h)
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.delete("/api/sector/holdings/{hid}")
def holding_delete(hid: int, request: Request):
    u = _user(request)
    conn = db.connect()
    try:
        old = _holding_row(conn, hid)
        if old["username"] != u["username"] and u.get("role") != "admin":
            raise HTTPException(403, "본인 보유 종목만 지울 수 있습니다.")
        conn.execute("UPDATE sector_holdings SET deleted=1, updated_at=? WHERE id=?", (_now(), hid))
        _hlog(conn, hid, old["username"], u["username"], "delete",
              {k: old[k] for k in ("code", "buy_price", "buy_date")}, None)
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.get("/api/sector/holdings/log")
def holdings_log(limit: int = 200):
    conn = _rconn()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT l.*, s.name FROM sector_holdings_log l LEFT JOIN sector_holdings h ON h.id=l.holding_id "
            "LEFT JOIN stocks s ON s.code=h.code ORDER BY l.id DESC LIMIT ?", (min(limit, 1000),))]
        for r in rows:
            r["before"] = json.loads(r["before"]) if r["before"] else None
            r["after"] = json.loads(r["after"]) if r["after"] else None
        return rows
    finally:
        conn.close()
