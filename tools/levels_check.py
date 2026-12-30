"""가격선 재료 점검 — 읽기 전용, 저장 안 함 (2026-12-30).

카드 계획 선(위 2·위 1·아래 1·아래 2)을 AI 가 고르게 바꾸기 전에, 선이 올바른 재료 위에 있는지 본다.
  1) 수정주가(DB)   — 전 종목 일봉에서 하루 종가가 ±31% 넘게 뛴 곳(가격제한폭 30% 밖) = 액면분할·무상증자 뒤
                       예전 봉이 수정되지 않았을 가능성. DB 만 읽음.
  2) 수정주가(키움) — 등급 종목 + 1)에서 걸린 종목(최대 --max-kiwoom)을 ka10081(일봉, 수정주가, 읽기 전용)로
                       새로 받아 DB 종가와 날짜별 비교. 저장 안 함. --no-kiwoom 이면 건너뜀. 키움 배치 잠금을 잡음.
  3) 가격선(DB)     — 등급 종목마다 카드 계획 선·서버 자동 선의 거리·폭·겹침, 구간 폭, 밸류·리포트 후보 거리.
  4) 밸류 재료(DB)  — 연도별 EPS·BPS 출처(컨센서스/네이버), 결산월, 연말 이력 연수, 예상 EPS, 적자.
매매·주문 TR 은 부르지 않는다. 결과는 화면 + DB 폴더 levels_check.txt.
서버: /opt/trp-labs/deploy/cli.sh levels-check [--code A,B] [--no-kiwoom] [--days 750] [--max-kiwoom 40]
"""
import json
import statistics as st
import time
from datetime import datetime, timedelta

from backend import db, settings

JUMP = 0.31          # 하루 종가 변화가 이것보다 크면 (가격제한폭 30% 밖) 의심
MISMATCH = 0.005     # DB·키움 종가 차이가 0.5% 넘으면 '다름'
WIDE = 5.0           # 구간 폭(%)이 이 이상이면 '넓음'
TIERS = ("focus", "wait", "check")
TIER_NAME = {"focus": "★초관심", "wait": "☆관심", "check": "○체크"}


class Out:
    def __init__(self):
        self.lines = []

    def __call__(self, s=""):
        print(s, flush=True)
        self.lines.append(s)


def _pct(a, b):
    return (a / b - 1) * 100 if b else 0.0


def _w(lo, hi):
    return _pct(hi, lo) if lo else 0.0


def _rng(lo, hi):
    return f"{lo:,}" if lo == hi else f"{lo:,}~{hi:,}"


def _q(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


# ---------- 1) 수정주가 의심 (DB) ----------

def jumps(conn, out, codes=None):
    out("===== 1) 수정주가 의심 — 하루 종가 ±31% 넘게 변한 날 (DB, 확정 봉) =====")
    where = ""
    args = []
    if codes:
        where = f"AND code IN ({','.join('?' * len(codes))})"
        args = list(codes)
    t = time.time()
    rows = conn.execute(f"""
        SELECT code, date, prev, close FROM (
          SELECT code, date, close, LAG(close) OVER (PARTITION BY code ORDER BY date) AS prev
          FROM daily_bars WHERE is_final=1 {where})
        WHERE prev > 0 AND (close > prev * {1 + JUMP} OR close < prev * {1 - JUMP})
        ORDER BY code, date""", args).fetchall()
    names = {r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM stocks")}
    tiers = {r["code"]: r["tier"] for r in conn.execute("SELECT code, tier FROM stock_tier")}
    by = {}
    for r in rows:
        by.setdefault(r["code"], []).append(r)
    out(f"  걸린 종목 {len(by)}개 · 날 {len(rows)}건 ({time.time() - t:.0f}초)")
    out("  뜻: 분할·무상증자 뒤 예전 봉이 수정 안 됐거나, 거래정지 뒤 재상장·정리매매 같은 예외. 2)에서 키움과 비교해 가림.")
    for code, rs in sorted(by.items(), key=lambda kv: (kv[0] not in tiers, -len(kv[1]), kv[0])):
        tag = TIER_NAME.get(tiers.get(code), "")
        days = ", ".join(f"{r['date'][2:]} {r['close'] / r['prev']:.2f}배" for r in rs[-4:])
        out(f"  {code} {names.get(code, '?')[:12]:12} {tag:5} {len(rs)}번 — {days}" + (" …" if len(rs) > 4 else ""))
    return list(by)


# ---------- 2) 수정주가 비교 (키움, 읽기 전용) ----------

def kiwoom_compare(conn, out, codes, days):
    from backend.collector import session
    from backend.kiwoom import tr
    from backend.kiwoom.client import KiwoomClient
    out()
    out(f"===== 2) 수정주가 비교 — 키움 ka10081(수정주가) 새로 받아 DB 종가와 비교, {len(codes)}종목 (저장 안 함) =====")
    names = {r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM stocks")}
    cutoff = (datetime.now() - timedelta(days=int(days * 1.5))).strftime("%Y%m%d")
    bad, ok, err = [], 0, 0
    client = KiwoomClient()
    try:
        for i, code in enumerate(codes, 1):
            db_rows = {r["date"]: r["close"] for r in conn.execute(
                "SELECT date, close FROM daily_bars WHERE code=? AND is_final=1 AND date>=?", (code, cutoff))}
            if not db_rows:
                continue

            def stop_fn(page):
                d = tr.pick(page[-1], tr.BAR_FIELDS["date"])
                return bool(d) and str(d)[:8] < cutoff
            try:
                rows = client.request_all(tr.PATH_CHART, tr.TR_DAILY_CHART,
                                          {"stk_cd": code, "base_dt": session.today_kst(), "upd_stkpc_tp": "1"},
                                          tr.DAILY_LIST_KEYS, stop_fn=stop_fn)
            except Exception as e:
                err += 1
                out(f"  {code} {names.get(code, '?')[:12]:12} 오류: {str(e)[:120]}")
                continue
            kw = {}
            for r in rows:
                d = tr.pick(r, tr.BAR_FIELDS["date"])
                c = abs(tr.to_int(tr.pick(r, tr.BAR_FIELDS["close"])) or 0)
                if d and c:
                    kw[str(d)[:8]] = c
            both = [d for d in db_rows if d in kw]
            diff = [d for d in both if abs(kw[d] / db_rows[d] - 1) > MISMATCH]
            if diff:
                ratios = [kw[d] / db_rows[d] for d in diff]
                bad.append(code)
                out(f"  ✗ {code} {names.get(code, '?')[:12]:12} 다름 {len(diff)}/{len(both)}일 "
                    f"({min(diff)}~{max(diff)}, 키움÷DB 중앙 {st.median(ratios):.3f}배)")
            else:
                ok += 1
            if i % 20 == 0:
                out(f"  … {i}/{len(codes)}")
    finally:
        client.close()
    out(f"  같음 {ok} · 다름 {len(bad)} · 오류 {err}")
    if bad:
        out(f"  다른 종목(다시 받을 대상): {','.join(bad)}")
    return bad


# ---------- 3) 가격선 · 4) 밸류 재료 ----------

def lines_and_value(conn, out, codes):
    from backend.web import levels, plan
    from backend.web.study import stock_ledger
    names = {r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM stocks")}
    tiers = {r["code"]: r["tier"] for r in conn.execute("SELECT code, tier FROM stock_tier")}
    today = datetime.now().strftime("%Y%m%d")
    S = {"card_d": [], "card_w": [], "auto_d": [], "auto_w": [], "zone_w": [], "no_card": [], "short": [],
         "no_val": [], "no_rep": [], "val_d": [], "rep_d": [], "wide_card": 0, "card_lines": 0,
         "src": {}, "month": {}, "hist": [], "no_fwd": [], "loss": []}
    out()
    out(f"===== 3) 가격선 — 등급 종목 {len(codes)}개 (카드 선 · 서버 자동 선 · 구간 폭 · 밸류·리포트 후보) =====")
    out("  선: 이름 가격(현재가 대비 %, 폭 %, 겹침) · 폭 = 구간 위÷아래 −1")
    for code in codes:
        nm = f"{code} {names.get(code, '?')[:12]} {TIER_NAME.get(tiers.get(code), '')}"
        try:
            lv = levels.compute(conn, code)
        except Exception as e:
            out(f"\n  {nm} — 가격대 계산 오류: {str(e)[:120]}")
            continue
        close = lv.get("close")
        if not close:
            out(f"\n  {nm} — 후보 없음: {' / '.join(lv.get('notes') or [])}")
            continue
        out(f"\n  {nm} — {lv['base_date']} 종가 {close:,}원 · 구간 {len(lv['zones'])}개(먼저 볼 {sum(1 for z in lv['zones'] if z.get('key'))})")
        # 카드 계획 선
        card_lv = None
        lg = stock_ledger(conn, code)
        if lg:
            r = conn.execute("SELECT data FROM ledger_cards WHERE ledger_id=? ORDER BY id DESC LIMIT 1", (lg["id"],)).fetchone()
            if r and r["data"]:
                try:
                    p = (json.loads(r["data"]) or {}).get("plan") or {}
                    card_lv = p.get("levels")
                    mode = p.get("mode") or "auto"
                except ValueError:
                    card_lv = None
        if card_lv:
            parts = []
            for x in card_lv:
                d, w = _pct((x["lo"] + x["hi"]) / 2, close), _w(x["lo"], x["hi"])
                S["card_d"].append(abs(d))
                S["card_w"].append(w)
                S["card_lines"] += 1
                S["wide_card"] += w >= WIDE
                parts.append(f"{x['role']} {_rng(x['lo'], x['hi'])}({d:+.1f}%, 폭 {w:.1f}%, {x.get('score', '?')})")
            out(f"    카드({mode}): " + " · ".join(parts))
            if len(card_lv) < 4:
                S["short"].append(code)
        else:
            S["no_card"].append(code)
            out("    카드: 계획 선 없음 (장부·카드 없음 또는 예전 카드)")
        # 서버 자동 선 (지금 데이터로)
        auto = plan.auto_pick(lv)
        parts = []
        for x in auto:
            d, w = _pct((x["lo"] + x["hi"]) / 2, close), _w(x["lo"], x["hi"])
            S["auto_d"].append(abs(d))
            S["auto_w"].append(w)
            parts.append(f"{x['role']} {_rng(x['lo'], x['hi'])}({d:+.1f}%, 폭 {w:.1f}%, {x['score']})")
        out("    자동(오늘): " + (" · ".join(parts) or "없음"))
        # 구간 폭
        zw = [(_w(z["lo"], z["hi"]), z) for z in lv["zones"] if not z.get("ref_only")]
        S["zone_w"] += [w for w, _ in zw]
        wide = [f"{_rng(z['lo'], z['hi'])}({w:.1f}%)" for w, z in sorted(zw, key=lambda t: -t[0]) if w >= WIDE]
        if wide:
            out(f"    넓은 구간(≥{WIDE:.0f}%): " + ", ".join(wide[:4]))
        # 밸류·리포트 후보
        for fam, key, lst in (("밸류", "val_d", "no_val"), ("리포트", "rep_d", "no_rep")):
            cs = [c for c in lv["candidates"] if c["family"] == fam]
            if not cs:
                S[lst].append(code)
                continue
            S[key].append(min(abs(_pct(c["price"], close)) for c in cs))
            out(f"    {fam}: " + " · ".join(f"{c['label']} {c['price']:,}({_pct(c['price'], close):+.0f}%)"
                                          for c in sorted(cs, key=lambda c: -c["price"])[:6]))
        vn = [n for n in lv.get("notes") or [] if n.startswith("밸류")]
        if vn:
            out("    " + " / ".join(vn))
        # 4) 밸류 재료
        yrs = levels._annual(conn, code)
        acts = {y: v for y, v in yrs.items() if not v["est"]}
        ests = {y: v for y, v in yrs.items() if v["est"]}
        srcs = sorted({v.get("src", "?") for v in yrs.values()})
        months = sorted({v.get("month") for v in yrs.values() if v.get("month")})
        for s in srcs:
            S["src"][s] = S["src"].get(s, 0) + 1
        for m in months:
            S["month"][m] = S["month"].get(m, 0) + 1
        S["hist"].append(len(acts))
        last = acts[max(acts)] if acts else None
        if not any(v.get("eps") and v["eps"] > 0 for v in ests.values()):
            S["no_fwd"].append(code)
        if last and last.get("eps") is not None and last["eps"] <= 0:
            S["loss"].append(code)
        eps_txt = " ".join(f"{y}{'E' if v['est'] else ''}:{v['eps']:,.0f}" if v.get("eps") is not None else f"{y}:-"
                           for y, v in sorted(yrs.items())[-6:])
        out(f"    재무: 출처 {'+'.join(srcs) or '없음'} · 결산 {','.join(months) or '-'}월 · 실적 {len(acts)}년 · 예상 {len(ests)}년 · EPS {eps_txt or '-'}")

    def dist(xs, unit="%"):
        if not xs:
            return "-"
        return f"중앙 {st.median(xs):.1f}{unit} · 25% {_q(xs, .25):.1f} · 75% {_q(xs, .75):.1f} · 최대 {max(xs):.1f}"

    n = len(codes)
    out()
    out("===== 요약 =====")
    out(f"  [가격선] 카드 선 {S['card_lines']}개 — 현재가와 거리 {dist(S['card_d'])}")
    out(f"           카드 선 폭 {dist(S['card_w'])} · 폭 {WIDE:.0f}% 이상 {S['wide_card']}개")
    out(f"           오늘 자동 선 거리 {dist(S['auto_d'])} · 폭 {dist(S['auto_w'])}")
    out(f"           전체 구간 폭 {dist(S['zone_w'])} · {WIDE:.0f}% 이상 {sum(1 for w in S['zone_w'] if w >= WIDE)}/{len(S['zone_w'])}")
    out(f"           카드 계획 선 없음 {len(S['no_card'])}/{n} · 선 4개 안 됨 {len(S['short'])}")
    out(f"  [후보]   밸류 후보 없음 {len(S['no_val'])}/{n} · 있으면 가장 가까운 거리 {dist(S['val_d'])}")
    out(f"           리포트 후보 없음 {len(S['no_rep'])}/{n} · 있으면 가장 가까운 거리 {dist(S['rep_d'])}")
    out(f"  [재무]   출처 {S['src']} · 결산월 {S['month']}")
    out(f"           실적 연수 {dist(S['hist'], '년')} · 3년 미만 {sum(1 for h in S['hist'] if h < 3)}/{n}")
    out(f"           예상 EPS 없음 {len(S['no_fwd'])}/{n} · 최근 실적 적자 {len(S['loss'])}/{n}")
    if S["no_val"]:
        out(f"           밸류 후보 없는 종목: {','.join(S['no_val'][:30])}")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="levels-check")
    ap.add_argument("--code", help="종목 코드 A,B (없으면 등급 종목 전부, 1)은 전 종목)")
    ap.add_argument("--no-kiwoom", action="store_true", help="2) 키움 비교 건너뜀")
    ap.add_argument("--days", type=int, default=750, help="2) 비교할 거래일 수 (가격대 계산과 같은 750)")
    ap.add_argument("--max-kiwoom", type=int, default=40, help="2) 등급 종목 외에 1)에서 걸린 종목을 몇 개까지 더 볼지")
    a = ap.parse_args(argv)
    out = Out()
    out(f"가격선 재료 점검 — {datetime.now():%Y-%m-%d %H:%M} (읽기 전용)")
    conn = db.connect(readonly=True)
    try:
        if a.code:
            codes = [c.strip() for c in a.code.split(",") if c.strip()]
        else:
            codes = [r["code"] for r in conn.execute(
                "SELECT code FROM stock_tier WHERE tier IN ('focus','wait','check') "
                "ORDER BY CASE tier WHEN 'focus' THEN 0 WHEN 'wait' THEN 1 ELSE 2 END, pos, code")]
        flagged = jumps(conn, out, codes if a.code else None)
        if not a.no_kiwoom:
            extra = [c for c in flagged if c not in codes][:a.max_kiwoom]
            from backend.collector.batchlock import BatchLocked, batch_lock
            try:
                with batch_lock("kiwoom_batch"):
                    kiwoom_compare(conn, out, codes + extra, a.days)
            except BatchLocked as e:
                out(f"\n2) 건너뜀 — {e} (저녁 배치가 끝난 뒤 다시)")
        else:
            out("\n2) 키움 비교 건너뜀 (--no-kiwoom)")
        lines_and_value(conn, out, codes)
    finally:
        conn.close()
    path = settings.DB_PATH.parent / "levels_check.txt"
    try:
        path.write_text("\n".join(out.lines) + "\n", encoding="utf-8")
        print(f"\n결과 파일: {path}")
    except OSError as e:
        print(f"\n결과 파일 저장 실패: {e}")


if __name__ == "__main__":
    main()
