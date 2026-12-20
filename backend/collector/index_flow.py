"""코스피·코스닥 시장 수급 — 시장분석 지수 차트 아래 표·누적 선용 (저녁 배치 '시장 수급' 단계, 2026-12-20).

키움 ka10051 업종별투자자순매수(/api/dostk/sect, 읽기 전용)를 날짜마다 한 번씩 불러 '종합(KOSPI)' 001 ·
'종합(KOSDAQ)' 101 줄을 index_flows 에 넣는다(단위 억원, 금액 기준, KRX).
- 응답에 날짜가 없고 휴일을 물으면 직전 거래일 값이 온다 → 지수 일봉(sector_bench, '지수' 단계가 받음)에 있는
  거래일만 묻고, 응답의 지수(cur_prc/100)가 그날 종가와 맞는지 확인한 뒤 저장(안 맞으면 건너뛰고 셈).
- 처음엔 FLOW_DAYS 거래일(약 10년, 시장마다 하루 1회 → 약 5,000회 ≈ 20~30분), 그 뒤 빠진 날만 + 마지막 날 다시.
- 외국인 = frgnr_netprps + native_trmt_frgnr_netprps (네이버 '외국인'과 같음, 2026-12-18 대조).
"""
from .. import db
from ..kiwoom.client import KiwoomClient

FLOW_DAYS = 2500
PATH_SECT = "/api/dostk/sect"
TR = "ka10051"
MARKETS = {"KOSPI": ("0", "001"), "KOSDAQ": ("1", "101")}
COLS = {  # index_flows 칸 → ka10051 필드
    "ind": "ind_netprps", "orgn": "orgn_netprps", "sc": "sc_netprps", "insrnc": "insrnc_netprps",
    "invtrt": "invtrt_netprps", "bank": "bank_netprps", "etc_fin": "jnsinkm_netprps",
    "pension": "endw_netprps", "samo": "samo_fund_netprps", "natn": "natn_netprps",
    "etc_corp": "etc_corp_netprps",
}


def _num(v) -> float:
    try:
        return float(str(v).replace(",", "").replace("+", "") or 0)
    except ValueError:
        return 0.0


def fetch_day(client: KiwoomClient, market: str, date: str) -> dict | None:
    """그날 시장 '종합' 줄 (없으면 None)."""
    mk, inds = MARKETS[market]
    p, _, _ = client.request(PATH_SECT, TR, {"mrkt_tp": mk, "amt_qty_tp": "0", "base_dt": date, "stex_tp": "1"})
    rows = p.get("inds_netprps") or []
    return next((r for r in rows if str(r.get("inds_cd")) == inds), None)


def to_row(r: dict) -> dict:
    out = {k: _num(r.get(f)) for k, f in COLS.items()}
    out["frgn"] = _num(r.get("frgnr_netprps")) + _num(r.get("native_trmt_frgnr_netprps"))
    out["index"] = abs(_num(r.get("cur_prc"))) / 100
    return out


def run_index_flow_batch(client: KiwoomClient, days: int = FLOW_DAYS, force: bool = False) -> dict:
    conn = db.connect()
    try:
        todo = []   # (market, date, close)
        for m in MARKETS:
            bench = conn.execute("SELECT date, close FROM sector_bench WHERE code=? ORDER BY date DESC LIMIT ?",
                                 (m, days)).fetchall()
            have = {r[0] for r in conn.execute("SELECT date FROM index_flows WHERE code=?", (m,))}
            last = max(have) if have else None
            for d, close in bench:
                if force or d not in have or d == last:
                    todo.append((m, d, close))
        todo.sort(key=lambda x: (x[1], x[0]))
        if not todo:
            msg = "새로 받을 날 없음 (지수 일봉이 없으면 '지수' 단계를 먼저)"
            db.progress_set(conn, "index_flow", phase="done", done=0, total=0, message=msg)
            print(f"[index-flow-batch] {msg}")
            return {"saved": 0, "failed": 0}
        db.progress_set(conn, "index_flow", phase="running", done=0, total=len(todo),
                        message=f"시장 수급 받는 중 ({len(todo)}회, 키움 ka10051)")
        saved = mismatch = failed = 0
        err = None
        for i, (m, d, close) in enumerate(todo, 1):
            try:
                r = fetch_day(client, m, d)
            except Exception as e:      # 한 날 실패는 건너뛰고 계속 (다음 배치가 빠진 날로 다시 받음)
                failed += 1
                err = str(e)[:150]
                if failed >= 20 and saved == 0:
                    raise
                continue
            if not r:
                failed += 1
                continue
            row = to_row(r)
            if close and abs(row["index"] / close - 1) > 0.003:   # 다른 날 값(휴일 등) → 저장 안 함
                mismatch += 1
                continue
            conn.execute(
                "INSERT OR REPLACE INTO index_flows(code,date,ind,frgn,orgn,sc,insrnc,invtrt,bank,etc_fin,pension,samo,natn,etc_corp) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (m, d, row["ind"], row["frgn"], row["orgn"], row["sc"], row["insrnc"], row["invtrt"], row["bank"],
                 row["etc_fin"], row["pension"], row["samo"], row["natn"], row["etc_corp"]))
            saved += 1
            if i % 50 == 0:
                conn.commit()
                db.progress_set(conn, "index_flow", done=i, message=f"시장 수급 {i}/{len(todo)} ({d})")
                print(f"[index-flow-batch] {i}/{len(todo)} {d}", flush=True)
        conn.commit()
        last = conn.execute("SELECT MAX(date) FROM index_flows").fetchone()[0]
        msg = f"시장 수급 {saved}건 저장 (마지막 {last})" + (f", 지수 안 맞아 건너뜀 {mismatch}" if mismatch else "") \
            + (f", 실패 {failed}" if failed else "") + (f" — {err}" if err else "")
        db.progress_set(conn, "index_flow", phase="error" if failed and not saved else "done",
                        done=len(todo), total=len(todo), message=msg)
        print(f"[index-flow-batch] {msg}")
        return {"saved": saved, "failed": failed}
    except Exception as e:
        db.progress_set(conn, "index_flow", phase="error", message=str(e)[:200])
        raise
    finally:
        conn.close()
