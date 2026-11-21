"""수집 데이터 정확성 검증 (읽기 전용 조회 TR만 사용).

DB 값을 API 확정값과 대조해 불일치를 보고한다. 검증 대상:
  - 일봉         ← ka10081
  - 투자자동향   ← ka10059
장중 잠정 행(is_final=0)은 확정 대상이 아니므로 기본적으로 제외한다.

실행:
  python -m tools.verify_daily                 # 30종목 × 최근 5거래일 (일봉)
  python -m tools.verify_daily 60 10           # 60종목 × 최근 10거래일
  python -m tools.verify_daily 30 5 --all      # 잠정 행도 포함해 대조
  python -m tools.verify_daily 30 5 --investor # 투자자동향도 함께 검증
"""
import sys

from backend import db
from backend.kiwoom import tr
from backend.kiwoom.client import KiwoomClient
from backend.collector.daily import _ohlc


def main() -> int:
    n_codes = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    n_days = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    include_provisional = "--all" in sys.argv

    conn = db.connect(readonly=True)
    days = [r[0] for r in conn.execute(
        "SELECT date FROM trading_days ORDER BY date DESC LIMIT ?", (n_days,))]
    if not days:
        days = [r[0] for r in conn.execute(
            "SELECT DISTINCT date FROM daily_bars ORDER BY date DESC LIMIT ?",
            (n_days,))]
    if not days:
        print("검증할 일봉이 없습니다")
        return 1
    since = min(days)
    # 코드 공간에 고르게 퍼지도록 등간격 추출 (난수 없이 재현 가능)
    all_codes = [r[0] for r in conn.execute(
        "SELECT code FROM stocks WHERE COALESCE(is_suspended,0)=0 ORDER BY code")]
    step = max(1, len(all_codes) // n_codes)
    codes = all_codes[::step][:n_codes]
    print(f"검증: {len(codes)}종목 × {len(days)}거래일 ({since}~{max(days)}), "
          f"잠정봉 {'포함' if include_provisional else '제외'}")

    client = KiwoomClient()
    checked = mismatch = skipped = 0
    try:
        for code in codes:
            rows = {r["date"]: r for r in conn.execute(
                "SELECT date,open,high,low,close,volume,is_final FROM daily_bars "
                "WHERE code=? AND date>=? ORDER BY date", (code, since))}
            if not rows:
                continue
            payload, _, _ = client.request(
                tr.PATH_CHART, tr.TR_DAILY_CHART,
                {"stk_cd": code, "base_dt": max(days), "upd_stkpc_tp": "1"})
            api = {}
            for r in tr.pick_list(payload, tr.DAILY_LIST_KEYS):
                d = str(tr.pick(r, tr.BAR_FIELDS["date"]) or "")[:8]
                if d < since:
                    continue
                vol = tr.to_int(r.get("trde_qty"))
                api[d] = _ohlc(r.get("open_pric"), r.get("high_pric"),
                               r.get("low_pric"), r.get("cur_prc"), vol) + (vol,)
            for d in days:
                row = rows.get(d)
                if row is None or d not in api:
                    continue
                if not row["is_final"] and not include_provisional:
                    skipped += 1
                    continue
                checked += 1
                dbv = (row["open"], row["high"], row["low"], row["close"],
                       row["volume"])
                if dbv != api[d]:
                    mismatch += 1
                    print(f"  불일치 {code} {d} DB={dbv} API={api[d]}")
    finally:
        client.close()
        conn.close()

    print(f"\n[일봉] 대조 {checked}건, 불일치 {mismatch}건"
          + (f", 잠정 스킵 {skipped}건" if skipped else ""))

    if "--investor" in sys.argv:
        mismatch += _verify_investor(codes, days, since, include_provisional)
    return 1 if mismatch else 0


def _verify_investor(codes, days, since, include_provisional) -> int:
    """투자자동향(ka10059) 대조. 불일치 건수 반환."""
    conn = db.connect(readonly=True)
    client = KiwoomClient()
    checked = mismatch = skipped = 0
    try:
        for code in codes:
            rows = {r["date"]: r for r in conn.execute(
                "SELECT date,volume,individual,foreign_,institution,is_final "
                "FROM investor_flows WHERE code=? AND date>=?", (code, since))}
            if not rows:
                continue
            payload, _, _ = client.request(
                tr.PATH_STKINFO, tr.TR_INVESTOR,
                {"dt": max(days), "stk_cd": code, "amt_qty_tp": "1",
                 "trde_tp": "0", "unit_tp": "1000"})
            api = {}
            for r in tr.pick_list(payload, tr.INVESTOR_LIST_KEYS):
                d = str(tr.pick(r, ("dt",)) or "")[:8]
                if d >= since:
                    api[d] = (tr.to_int(r.get("acc_trde_qty")),
                              tr.to_int(r.get("ind_invsr")),
                              tr.to_int(r.get("frgnr_invsr")),
                              tr.to_int(r.get("orgn")))
            for d in days:
                row = rows.get(d)
                if row is None or d not in api:
                    continue
                if not row["is_final"] and not include_provisional:
                    skipped += 1
                    continue
                checked += 1
                dbv = (row["volume"], row["individual"], row["foreign_"],
                       row["institution"])
                if dbv != api[d]:
                    mismatch += 1
                    print(f"  불일치 {code} {d} DB={dbv} API={api[d]}")
    finally:
        client.close()
        conn.close()
    print(f"[투자자동향] 대조 {checked}건, 불일치 {mismatch}건"
          + (f", 잠정 스킵 {skipped}건" if skipped else ""))
    return mismatch


if __name__ == "__main__":
    sys.exit(main())
