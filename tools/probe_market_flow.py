"""코스피·코스닥 시장 수급(개인·외국인·기관 순매수) 출처 점검 — 읽기 전용, 저장 안 함.

지수 차트 아래 수급 막대를 만들기 전에 어디서 날짜별 값을 받을 수 있는지 확인한다.
  1) 키움 ka10051 업종별투자자순매수 (/api/dostk/sect) — 하루 한 번 호출 = 그날 업종별 순매수.
     '종합(KOSPI)' 001 · '종합(KOSDAQ)' 101 줄이 시장 전체. 과거 날짜(base_dt)가 얼마나 거슬러 가는지 본다.
  2) 네이버 금융 일별 투자자 매매동향(HTML) — 공식 시장 합계, 과거 몇 년.
  3) 네이버 모바일 /api/index/{code}/trend — 오늘 하루(지금 시장분석 위 '투자자 매매종합'이 쓰는 것).
  4) 비교용: 우리 종목별 수급(investor_flows)을 시장별로 더한 값.
매매·주문 TR 은 부르지 않는다. 서버: /opt/trp-labs/deploy/cli.sh probe-market-flow
"""
import json
import re
from datetime import date, timedelta

import httpx

UA = {"User-Agent": "Mozilla/5.0"}


def _cut(s, n=600):
    s = str(s)
    return s if len(s) <= n else s[:n] + " …"


def probe_kiwoom():
    from backend.kiwoom.client import KiwoomClient
    print("\n===== 1) 키움 ka10051 업종별투자자순매수 =====")
    today = date.today()
    days = [("최근(빈 값)", ""), ("7일 전", today - timedelta(days=7)),
            ("1년 전", today - timedelta(days=365)), ("3년 전", today - timedelta(days=365 * 3)),
            ("10년 전", today - timedelta(days=3650))]
    c = KiwoomClient()
    try:
        for mk, mname in (("0", "코스피"), ("1", "코스닥")):
            for label, d in days:
                dt = d if isinstance(d, str) else d.strftime("%Y%m%d")
                body = {"mrkt_tp": mk, "amt_qty_tp": "0", "base_dt": dt, "stex_tp": "1"}
                try:
                    p, cont, nkey = c.request("/api/dostk/sect", "ka10051", body)
                except Exception as e:
                    print(f"  [{mname} {label} {dt}] 실패: {e}")
                    continue
                rows = next((v for v in p.values() if isinstance(v, list)), [])
                print(f"  [{mname} {label} {dt or '-'}] 줄 {len(rows)}개, 키 {list(p.keys())[:6]}, 연속 {cont}")
                tot = [r for r in rows if "종합" in str(r.get("inds_nm", ""))] or rows[:1]
                for r in tot[:1]:
                    print("    ", _cut(json.dumps(r, ensure_ascii=False), 900))
    finally:
        c.close()


def probe_naver():
    print("\n===== 2) 네이버 금융 일별 투자자 매매동향 (HTML) =====")
    with httpx.Client(timeout=10, headers=UA, follow_redirects=True) as h:
        for sosok, name in (("01", "코스피"), ("02", "코스닥")):
            for page in (1, 50):
                url = ("https://finance.naver.com/sise/investorDealTrendDay.naver"
                       f"?bizdate={date.today():%Y%m%d}&sosok={sosok}&page={page}")
                try:
                    r = h.get(url)
                    t = r.content.decode("euc-kr", "replace")
                    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S)
                    cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip() for x in rows]
                    cells = [x for x in cells if re.match(r"\d{2}\.\d{2}\.\d{2}", x)]
                    print(f"  [{name} page {page}] HTTP {r.status_code}, 날짜 줄 {len(cells)}개")
                    for x in cells[:2] + cells[-1:]:
                        print("    ", _cut(x, 200))
                except Exception as e:
                    print(f"  [{name} page {page}] 실패: {e}")

        print("\n===== 3) 네이버 모바일 /api/index/…/trend (오늘 하루) =====")
        for code in ("KOSPI", "KOSDAQ"):
            try:
                r = h.get(f"https://m.stock.naver.com/api/index/{code}/trend",
                          headers={**UA, "Referer": "https://m.stock.naver.com/"})
                print(f"  [{code}] HTTP {r.status_code}", _cut(r.text, 400))
            except Exception as e:
                print(f"  [{code}] 실패: {e}")


def probe_ours():
    print("\n===== 4) 비교: 우리 종목별 수급 합 (investor_flows, 개별종목만) =====")
    from backend.db import connect
    conn = connect(readonly=True)
    try:
        r = conn.execute("SELECT MIN(date), MAX(date), COUNT(DISTINCT date) FROM investor_flows").fetchone()
        print(f"  기간 {r[0]} ~ {r[1]}, 날짜 {r[2]}개")
        for row in conn.execute(
                "SELECT s.market, f.date, SUM(f.individual), SUM(f.foreign_), SUM(f.institution), COUNT(*) "
                "FROM investor_flows f JOIN stocks s ON s.code=f.code "
                "WHERE f.date IN (SELECT DISTINCT date FROM investor_flows ORDER BY date DESC LIMIT 3) "
                "  AND s.market IN ('KOSPI','KOSDAQ') GROUP BY f.date, s.market ORDER BY f.date DESC, s.market LIMIT 6"):
            n = lambda v: f"{v or 0:>14,}"
            print(f"  {row[0]:6} {row[1]}  개인 {n(row[2])}  외국인 {n(row[3])}  기관 {n(row[4])}  ({row[5]}종목)")
        print("  (단위는 ka10059 값 그대로 — 1·2 와 단위가 다를 수 있음)")
    finally:
        conn.close()


def main():
    for f in (probe_kiwoom, probe_naver, probe_ours):
        try:
            f()
        except Exception as e:
            print(f"  {f.__name__} 실패: {e}")


if __name__ == "__main__":
    main()
