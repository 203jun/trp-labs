"""수정주가 감지가 읽는 키움 ka10095 '기준가' 칸 확인 — 읽기 전용, 저장 안 함 (2026-12-30).

일봉 배치는 확정할 때 ka10095 의 오늘 기준가(base_pric, 없으면 현재가 − 전일대비)를 DB 어제 종가와 비교해
다르면 그 종목을 처음부터 다시 받는다(daily._base_of). 이 점검은 응답 칸 이름과 값을 그대로 보여 주고,
기준가와 DB 어제 종가가 같은지(평소엔 같아야 함) 종목마다 본다. 매매·주문 TR 은 부르지 않는다.
서버: /opt/trp-labs/deploy/cli.sh probe-base [005930,000660,…]  (없으면 등급 종목 최대 100개)
"""
import sys


def main(argv=None):
    from backend import db
    from backend.collector.daily import ADJ_BASE_TOL as ADJ_TOL, _base_of, _prev_close
    from backend.kiwoom import tr
    from backend.kiwoom.client import KiwoomClient
    argv = sys.argv[1:] if argv is None else argv
    conn = db.connect(readonly=True)
    try:
        if argv and argv[0]:
            codes = [c.strip() for c in argv[0].split(",") if c.strip()]
        else:
            codes = [r["code"] for r in conn.execute(
                "SELECT code FROM stock_tier WHERE tier IN ('focus','wait','check') ORDER BY code")][:tr.MULTI_QUOTE_MAX]
            codes = codes or ["005930", "000660"]
        c = KiwoomClient()
        try:
            p, _, _ = c.request(tr.PATH_STKINFO, tr.TR_MULTI_QUOTE, {"stk_cd": "|".join(codes[:tr.MULTI_QUOTE_MAX])})
        finally:
            c.close()
        rows = p.get(tr.MULTI_QUOTE_KEY) or []
        if not rows:
            print(f"응답 줄 없음 — return_code={p.get('return_code')} {p.get('return_msg')}")
            return
        print("===== 응답 첫 줄 (칸 이름 = 값) =====")
        for k, v in rows[0].items():
            print(f"  {k} = {v}")
        print(f"\n===== 기준가 vs DB 어제 종가 ({len(rows)}종목) =====")
        same = diff = none = 0
        keys = set()
        for r in rows:
            code = (r.get("stk_cd") or "").strip()
            day = str(r.get("dt") or "")[:8]
            b, k = _base_of(r)
            keys.add(k or "없음")
            prev = _prev_close(conn, code, day) if len(day) == 8 else 0
            if not b or not prev:
                none += 1
                continue
            if abs(b / prev - 1) > ADJ_TOL:
                diff += 1
                print(f"  다름 {code} {day}: 기준가 {b:,} ({k}) · DB 어제 종가 {prev:,} → {b / prev:.3f}배")
            else:
                same += 1
        print(f"  같음 {same} · 다름 {diff} · 비교 못 함 {none} · 쓴 칸 {', '.join(sorted(keys))}")
        print("  뜻: 기준가(정규장 종가)는 DB 종가(시간외 포함)와 평소 1% 안쪽으로 달라서 ±10.5% 넘게 다른 것만 '다름'(병합·분할·큰 무상증자 → 배치가 다시 받음). 작은 조정은 배치가 ka10081 로 5거래일에 한 바퀴 대조.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
