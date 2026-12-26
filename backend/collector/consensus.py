"""컨센서스 수집 — WiseReport 컨센서스 화면이 부르는 JSON (키 불필요).

jstocks(stocks/management/commands/save_consensus.py) 방식을 옮겨 왔다.
- 주소: comp.wisereport.co.kr/company/ajax/c1050001_data.aspx?flag=2&cmp_cd=&frq=0|1
  frq=0 연간(실적 4년 + 추정 3년), frq=1 분기(실적 4분기 + 추정 3분기). 종목당 2요청.
- YYMM '2026.12(E)' — (A)=실적, (E)=추정. 우선주처럼 컨센서스가 없으면 빈 배열(오류 아님).
- 빈 값은 기존 값을 덮어쓰지 않는다(분기 추정은 매출·영업이익만 오는 경우가 흔함).
- 수집 대상은 초관심·관심·체크 종목(stock_tier)만 (2026-12-26 토글 → 등급).
"""
import time
from datetime import datetime, timedelta, timezone

import httpx

from .. import db

URL = "https://comp.wisereport.co.kr/company/ajax/c1050001_data.aspx"
REFERER = "https://comp.wisereport.co.kr/company/c1050001.aspx?cmp_cd={code}&cn="
HEADERS = {"User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")}
BATCH_SLEEP = 0.3
BATCH_REFRESH_HOURS = 20
# 응답 키 → (컬럼, 형) — 화면 표와 1:1
FIELDS = {"SALES": ("revenue", float), "YOY": ("yoy", float), "OP": ("op", float),
          "NP": ("np", float), "EPS": ("eps", int), "BPS": ("bps", int),
          "PER": ("per", float), "PBR": ("pbr", float), "ROE": ("roe", float),
          "EV": ("ev_ebitda", float)}
COLS = [c for c, _ in FIELDS.values()]


class ConsensusSourceError(RuntimeError):
    pass


def source_url(code: str) -> str:
    return REFERER.format(code=code)


def _num(raw, kind):
    t = str(raw or "").strip().replace(",", "")
    if not t:
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return int(v) if kind is int else v


def parse(rows: list, freq: str) -> list[dict]:
    out = []
    for r in rows:
        p = str(r.get("YYMM") or "").strip()  # '2026.12(E)'
        if len(p) < 10 or p[4] != "." or p[-1] != ")" or p[-2] not in "AE":
            continue
        rec = {"freq": freq, "period": p[:4] + p[5:7], "is_est": 1 if p[-2] == "E" else 0}
        for key, (col, kind) in FIELDS.items():
            rec[col] = _num(r.get(key), kind)
        out.append(rec)
    return out


def fetch(code: str, client: httpx.Client | None = None) -> list[dict]:
    own = client is None
    client = client or httpx.Client(headers=HEADERS, timeout=15)
    try:
        out = []
        for frq, freq in ((0, "A"), (1, "Q")):
            r = client.get(URL, params={"flag": "2", "cmp_cd": code, "frq": frq,
                                        "chartType": "svg"},
                           headers={"Referer": REFERER.format(code=code)})
            if r.status_code != 200:
                raise ConsensusSourceError(f"컨센서스 HTTP {r.status_code}")
            try:
                data = r.json()
            except ValueError:
                raise ConsensusSourceError("컨센서스 응답이 JSON 이 아닙니다 — 출처 구조 변경 의심")
            out += parse(data.get("JsonData") or [], freq)
        return out
    finally:
        if own:
            client.close()


def save(conn, code: str, rows: list[dict]) -> int:
    now = datetime.now(timezone.utc).isoformat()
    sets = ", ".join(f"{c}=COALESCE(excluded.{c}, consensus.{c})" for c in COLS)
    for x in rows:
        conn.execute(
            f"INSERT INTO consensus(code,freq,period,is_est,{','.join(COLS)},updated_at) "
            f"VALUES(?,?,?,?,{','.join('?' for _ in COLS)},?) "
            f"ON CONFLICT(code,freq,period) DO UPDATE SET is_est=excluded.is_est, {sets}, "
            "updated_at=excluded.updated_at",
            (code, x["freq"], x["period"], x["is_est"], *[x[c] for c in COLS], now))
    conn.execute("INSERT INTO consensus_fetched(code,fetched_at) VALUES(?,?) "
                 "ON CONFLICT(code) DO UPDATE SET fetched_at=excluded.fetched_at", (code, now))
    conn.commit()
    return len(rows)


def fetched_within(conn, code: str, hours: float) -> bool:
    row = conn.execute("SELECT fetched_at FROM consensus_fetched WHERE code=?", (code,)).fetchone()
    if not row:
        return False
    try:
        at = datetime.fromisoformat(row[0])
    except (TypeError, ValueError):
        return False
    return datetime.now(timezone.utc) - at < timedelta(hours=hours)


def collect_consensus_one(conn, code: str, client: httpx.Client | None = None) -> int:
    return save(conn, code, fetch(code, client))


def watched_codes(conn) -> list[str]:
    """수집 대상 = 초관심·관심·체크 종목 (2026-12-26 — 토글 대신 등급, consensus_watch 는 등급과 맞춰 두는 거울)."""
    return [r[0] for r in conn.execute("SELECT code FROM stock_tier WHERE tier IN ('focus','wait','check') ORDER BY code")]


def set_watch(conn, code: str, on: bool, user: str | None = None) -> None:
    if on:
        conn.execute("INSERT INTO consensus_watch(code,enabled_by,enabled_at) VALUES(?,?,?) "
                     "ON CONFLICT(code) DO NOTHING",
                     (code, user, datetime.now(timezone.utc).isoformat()))
    else:
        conn.execute("DELETE FROM consensus_watch WHERE code=?", (code,))
    conn.commit()


def collect_consensus_batch(codes: list[str] | None = None, force: bool = False,
                            limit: int | None = None) -> dict:
    """기본 대상 = 토글 on 종목. codes 를 주면 토글 무관. 20시간 안에 받은 종목은 스킵."""
    http = httpx.Client(headers=HEADERS, timeout=15)
    conn = db.connect()
    try:
        targets = codes or watched_codes(conn)
        if limit:
            targets = targets[:limit]
        total = len(targets)
        print(f"[consensus] {total}종목" + (" (토글 on 종목)" if not codes else "")
              + (" [force]" if force else ""))
        db.progress_set(conn, "consensus", phase="running", done=0, total=total, message="수집 중")
        fetched = skipped = failed = 0
        for i, code in enumerate(targets, 1):
            if not force and fetched_within(conn, code, BATCH_REFRESH_HOURS):
                skipped += 1
            else:
                try:
                    n = collect_consensus_one(conn, code, http)
                    fetched += 1
                    print(f"[consensus] ({i}/{total}) {code}: {n}기간")
                except Exception as e:
                    failed += 1
                    print(f"[consensus] ({i}/{total}) {code} 실패: {e}")
                time.sleep(BATCH_SLEEP)
            if i % 50 == 0 or i == total:
                db.progress_set(conn, "consensus", done=i, total=total)
        msg = f"수집 {fetched}, 건너뜀 {skipped}, 실패 {failed}"
        db.progress_set(conn, "consensus", phase="done", done=total, total=total, message=msg)
        print(f"[consensus] 완료 — {msg}")
        return {"total": total, "fetched": fetched, "skipped": skipped, "failed": failed}
    finally:
        conn.close()
        http.close()
