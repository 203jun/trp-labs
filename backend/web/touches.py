"""◆ 알림 선 기록·채점 (2026-12-31).

매일 점검 저장(daily._store) 때 카드 알림 선에 닿은 것을 line_touches 에 한 줄씩 남기고,
채점은 저장하지 않고 읽을 때 그 뒤 확정 일봉으로 계산한다 — 'AI 가 고른 선이 쓸모 있었나'를 쌓아 보는 실전 기록.

채점 (거래일 5·20일 뒤):
- 아래 선(아래 1·2) = 받칠 자리 → 그 사이 종가가 구간 하단 −HOLD_PCT% 아래로 한 번도 안 갔으면 '지킴', 갔으면 '깨짐'
- 위 선(위 1·2)   = 막힐 자리 → 그 사이 종가가 구간 상단 +HOLD_PCT% 위로 한 번도 안 갔으면 '막음', 갔으면 '돌파'
- 등락 = N일 뒤 종가 ÷ 닿은 날 종가, 시장 대비 = 같은 기간 그 종목 시장(코스피·코스닥) 지수 등락을 뺀 값
아직 N일이 안 지났으면 '진행 중'. 아무 선과 비교하는 백테스트가 아니므로 숫자가 적을 땐 경향만 본다.
"""
from __future__ import annotations

from datetime import datetime, timezone

HOLD_PCT = 2.0
DAYS = (5, 20)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def record(conn, code: str, base: str, touches: list[dict], answer: str, card_id) -> None:
    """같은 종목·날·선이면 덮어씀 (점검을 다시 저장해도 한 줄)."""
    for t in touches or []:
        conn.execute(
            "INSERT INTO line_touches(code, base_date, role, lo, hi, src, dir, close, reason, watch, answer, card_id, saved_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(code, base_date, role) DO UPDATE SET lo=excluded.lo, hi=excluded.hi, "
            "src=excluded.src, dir=excluded.dir, close=excluded.close, reason=excluded.reason, watch=excluded.watch, "
            "answer=excluded.answer, card_id=excluded.card_id, saved_at=excluded.saved_at",
            (code, base, t["role"], t["lo"], t["hi"], t.get("src") or "", t.get("dir") or "", t.get("close"),
             t.get("reason") or "", t.get("watch") or "", answer or "", card_id, _now()))


def _side(role: str) -> str:
    return "down" if str(role).startswith("아래") else "up"


def _bench(conn, market: str, d0: str, d1: str) -> float | None:
    a = conn.execute("SELECT close FROM sector_bench WHERE code=? AND date<=? ORDER BY date DESC LIMIT 1", (market, d0)).fetchone()
    b = conn.execute("SELECT close FROM sector_bench WHERE code=? AND date<=? ORDER BY date DESC LIMIT 1", (market, d1)).fetchone()
    if not a or not b or not a[0] or b[0] is None or d1 <= d0:
        return None
    return (b[0] / a[0] - 1) * 100


def score(conn, r: dict) -> dict:
    """한 기록의 5·20일 채점. {n: {done, days, result, held, ret, excess}}"""
    bars = conn.execute("SELECT date, close FROM daily_bars WHERE code=? AND date>? AND is_final=1 ORDER BY date LIMIT ?",
                        (r["code"], r["base_date"], max(DAYS))).fetchall()
    c0 = r.get("close")
    side = _side(r["role"])
    out = {}
    for n in DAYS:
        w = bars[:n]
        done = len(w) >= n
        if side == "down":
            broke = any(b["close"] < r["lo"] * (1 - HOLD_PCT / 100) for b in w)
            res = "깨짐" if broke else ("지킴" if done else "진행 중")
        else:
            broke = any(b["close"] > r["hi"] * (1 + HOLD_PCT / 100) for b in w)
            res = "돌파" if broke else ("막음" if done else "진행 중")
        last = w[-1] if w else None
        ret = (last["close"] / c0 - 1) * 100 if last and c0 else None
        mk = _bench(conn, r.get("market") or "", r["base_date"], last["date"]) if last else None
        out[n] = {"done": done or broke, "days": len(w), "result": res,
                  "held": None if res == "진행 중" else res in ("지킴", "막음"),
                  "ret": None if ret is None else round(ret, 1),
                  "excess": None if ret is None or mk is None else round(ret - mk, 1)}
    return out


def _sum(items: list[dict], n: int) -> dict:
    done = [x for x in items if x["score"][n]["held"] is not None]
    ex = [x["score"][n]["excess"] for x in items if x["score"][n]["done"] and x["score"][n]["excess"] is not None]
    return {"n": len(items), "done": len(done), "held": sum(1 for x in done if x["score"][n]["held"]),
            "held_pct": round(100 * sum(1 for x in done if x["score"][n]["held"]) / len(done)) if done else None,
            "excess_avg": round(sum(ex) / len(ex), 1) if ex else None}


def summary(items: list[dict]) -> dict:
    """전체 · 아래 선/위 선 · 누가 골랐나(AI·직접)별, 5·20일."""
    groups = {"전체": items,
              "아래 선 (받칠 자리)": [x for x in items if _side(x["role"]) == "down"],
              "위 선 (막힐 자리)": [x for x in items if _side(x["role"]) == "up"],
              "AI 가 고른 선": [x for x in items if x.get("src") == "ai"],
              "직접 고른 선": [x for x in items if x.get("src") == "manual"]}
    return [{"name": k, **{f"d{n}": _sum(v, n) for n in DAYS}} for k, v in groups.items() if v or k == "전체"]


def listing(conn, code: str | None = None, limit: int = 300) -> dict:
    q = ("SELECT t.*, s.name, s.market FROM line_touches t JOIN stocks s ON s.code=t.code "
         + ("WHERE t.code=? " if code else "") + "ORDER BY t.base_date DESC, s.name LIMIT ?")
    rows = [dict(r) for r in conn.execute(q, ((code,) if code else ()) + (limit,))]
    for r in rows:
        r["score"] = score(conn, r)
    return {"items": rows, "summary": summary(rows), "hold_pct": HOLD_PCT, "days": list(DAYS)}


def text_line(conn, since: str | None = None) -> str:
    """텔레그램 주간용 한 줄: '◆ 알림 선 이번 주 3번 · 20일 채점 12건 중 지킴·막음 7 (58%)'."""
    d = listing(conn)
    if not d["items"]:
        return ""
    wk = sum(1 for x in d["items"] if since and x["base_date"] >= since)
    s20 = d["summary"][0]["d20"]
    tail = f" · 20일 채점 {s20['done']}건 중 지킴·막음 {s20['held']} ({s20['held_pct']}%)" if s20["done"] else " · 20일 채점은 아직"
    return f"◆ 알림 선 {'이번 주 ' + str(wk) + '번' if since else '모두 ' + str(len(d['items'])) + '번'}{tail}"


# ---------- API ----------
from fastapi import APIRouter, Query  # noqa: E402

from .. import db  # noqa: E402

router = APIRouter()


@router.get("/api/line-touches")
def api_touches(code: str | None = Query(None)):
    """설정 '알림 선 기록' 탭 · 종목상세: 닿은 기록 + 5·20일 채점 + 묶음별 요약."""
    conn = db.connect(readonly=True)
    try:
        return listing(conn, code)
    finally:
        conn.close()
