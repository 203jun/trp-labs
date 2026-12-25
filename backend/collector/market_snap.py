"""마감 뒤 시장 저장 (마감 점검 재료, 2026-12-20) — `cli market-snap`, 평일 15:50 `trp-snap.timer`.

마감 점검(claude.ai 예약 작업 'TRP 마감 점검', 15:57)이 MCP 로 읽을 오늘 장 숫자(마감 뒤 = 종가, 수급은 잠정)를 한 번 저장한다.
AI 는 키움을 직접 못 부르므로(MCP 는 DB 만) 서버가 먼저 받아 둔다. **일봉(daily_bars)은 건드리지 않는다** — 따로 market_snaps 에만.
- 지수 지금: 네이버 m.stock.naver.com/api/index/{KOSPI|KOSDAQ}/basic (키 불필요)
- 시장 수급 지금까지: 키움 ka10051 업종별투자자순매수(읽기 전용) — 오늘 날짜로 '종합' 줄
- 전 종목 현재가: 키움 ka10095 다종목 시세(읽기 전용, 100종목씩 약 39회 ≈ 1분) — 응답 날짜가 오늘이 아니면(휴장) 저장 안 함
  → 오른·내린 종목 수, 1년 최고가·최저가 종목 수, 업종·테마별 평균 등락(분류 stock_class), 관심·대기 종목 시세
결과 = market_snaps(date, kind='close', at, data JSON) 한 줄(같은 날 다시 돌리면 덮어씀).
"""
import json
from datetime import datetime, timedelta, timezone

import httpx

from .. import db
from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient
from . import session
from .index_flow import MARKETS as FLOW_MARKETS, fetch_day, to_row

KST = timezone(timedelta(hours=9))
NAVER_UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}


def _num(v):
    try:
        return float(str(v).replace(",", "").replace("+", ""))
    except (TypeError, ValueError):
        return None


def _index_now() -> dict:
    out = {}
    with httpx.Client(timeout=10, headers=NAVER_UA) as h:
        for code in ("KOSPI", "KOSDAQ"):
            try:
                r = h.get(f"https://m.stock.naver.com/api/index/{code}/basic")
                d = r.json() if r.status_code == 200 and r.text.strip() else {}
                if _num(d.get("closePrice")) is not None:
                    out[code] = {"price": _num(d.get("closePrice")), "chg": _num(d.get("fluctuationsRatio")),
                                 "at": d.get("localTradedAt")}
            except Exception as e:
                print(f"[snap] 네이버 지수 {code} 실패: {e}")
    return out


def _quotes(client: KiwoomClient, codes: list[str], today: str) -> dict | None:
    """전 종목 현재가 {code: (open, high, low, price, 거래대금 원)}. 응답 날짜가 오늘이 아니면 None (휴장·장 전)."""
    out = {}
    for i in range(0, len(codes), tr.MULTI_QUOTE_MAX):
        batch = codes[i:i + tr.MULTI_QUOTE_MAX]
        payload, _, _ = client.request(tr.PATH_STKINFO, tr.TR_MULTI_QUOTE, {"stk_cd": "|".join(batch)})
        for r in payload.get(tr.MULTI_QUOTE_KEY, []):
            code = (r.get("stk_cd") or "").strip()
            d = str(r.get("dt") or "")[:8]
            if not code or len(d) != 8:
                continue
            if d != today:
                print(f"[snap] ka10095 응답일 {d} != 오늘 {today} → 오늘 장 아님, 저장 안 함")
                return None
            p = abs(tr.to_int(r.get("cur_prc")))
            if not p:
                continue
            o, hi, lo = (abs(tr.to_int(r.get(k))) or p for k in ("open_pric", "high_pric", "low_pric"))
            out[code] = (o, hi, lo, p, tr.to_int(r.get("trde_prica")) * 1_000_000)
    return out


def run_market_snap(client: KiwoomClient, kind: str = "close") -> dict:
    today = session.today_kst()
    conn = db.connect()
    try:
        codes = [r[0] for r in conn.execute("SELECT code FROM stocks WHERE COALESCE(is_suspended,0)=0 ORDER BY code")]
        q = _quotes(client, codes, today)
        if q is None:
            return {"saved": False, "reason": "오늘 장 아님(휴장·장 전)", "failed": 0}
        # 전 거래일 확정 종가 · 1년(250거래일) 최고·최저 종가
        prev_day = conn.execute("SELECT MAX(date) FROM trading_days WHERE date<?", (today,)).fetchone()[0]
        days = [r[0] for r in conn.execute("SELECT date FROM trading_days WHERE date<? ORDER BY date DESC LIMIT 250", (today,))]
        prev = {r[0]: r[1] for r in conn.execute("SELECT code, close FROM daily_bars WHERE date=? AND is_final=1", (prev_day,))}
        hl = {}
        if days:
            hl = {r[0]: (r[1], r[2]) for r in conn.execute(
                "SELECT code, MAX(close), MIN(close) FROM daily_bars WHERE date>=? AND date<? AND is_final=1 "
                "GROUP BY code HAVING COUNT(*)>=200", (days[-1], today))}
        mkt = {r[0]: r[1] for r in conn.execute("SELECT code, market FROM stocks")}
        chg = {}
        up = down = flat = nh = nl = 0
        tv = {"KOSPI": 0, "KOSDAQ": 0}
        for code, (o, hi, lo, p, val) in q.items():
            pc = prev.get(code)
            if not pc:
                continue
            c = (p / pc - 1) * 100
            chg[code] = c
            up += c > 0
            down += c < 0
            flat += c == 0
            if code in hl:
                nh += p > hl[code][0]
                nl += p < hl[code][1]
            if mkt.get(code) in tv:
                tv[mkt[code]] += val
        # 업종·테마별 평균 등락 (분류 — 종목 3개 이상만)
        groups = {}
        for r in conn.execute("SELECT code, sector, industry FROM stock_class"):
            if r["code"] in chg and r["industry"]:
                groups.setdefault(("업종", r["industry"]), []).append(chg[r["code"]])
        for r in conn.execute("SELECT code, theme FROM stock_class_themes"):
            if r["code"] in chg:
                groups.setdefault(("테마", r["theme"]), []).append(chg[r["code"]])
        gl = [{"kind": k, "name": n, "n": len(v), "avg": round(sum(v) / len(v), 2),
               "up": sum(1 for x in v if x > 0)} for (k, n), v in groups.items() if len(v) >= 3]
        gl.sort(key=lambda x: -x["avg"])
        # 관심·대기 종목 시세
        mine = {}
        for r in conn.execute("SELECT code FROM stock_tier WHERE tier IN ('focus','wait')"):   # 체크 제외
            code = r[0]
            if code in q:
                o, hi, lo, p, val = q[code]
                mine[code] = {"price": p, "open": o, "high": hi, "low": lo, "tv": val,
                              "chg": round(chg[code], 2) if code in chg else None, "prev": prev.get(code)}
        # 시장 수급 지금까지 (키움 ka10051, 오늘 날짜)
        flows = {}
        for m in FLOW_MARKETS:
            try:
                row = fetch_day(client, m, today)
                if row:
                    x = to_row(row)
                    flows[m] = {"frgn": x["frgn"], "orgn": x["orgn"], "ind": x["ind"], "index": x["index"]}
            except Exception as e:
                print(f"[snap] 시장 수급 {m} 실패: {e}")
        data = {"date": today, "prev_date": prev_day, "index": _index_now(), "flows": flows,
                "breadth": {"up": up, "down": down, "flat": flat, "new_high": nh, "new_low": nl, "n": len(chg)},
                "tv": tv, "groups_top": gl[:8], "groups_bottom": gl[-8:][::-1], "mine": mine}
        at = datetime.now(KST).isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO market_snaps(date, kind, at, data) VALUES(?,?,?,?) "
            "ON CONFLICT(date, kind) DO UPDATE SET at=excluded.at, data=excluded.data",
            (today, kind, at, json.dumps(data, ensure_ascii=False)))
        conn.commit()
        print(f"[snap] {today} {at[11:16]} 저장 — 종목 {len(chg)} (오른 {up} · 내린 {down}), 관심·대기 {len(mine)}, "
              f"수급 {','.join(flows) or '없음'}, 지수 {','.join(data['index']) or '없음'}")
        return {"saved": True, "failed": 0}
    finally:
        conn.close()
