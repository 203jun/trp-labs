"""매일 점검 — 관심 종목의 그날 일을 카드와 맞춰 본다 (2026-12-12).

돌리는 법: claude.ai 예약 작업(평일 저녁 배치가 끝난 새벽)이 TRP 커넥터(MCP)로
  daily_list(오늘 대상·기준일·배치 상태) → 종목마다 daily_start(프롬프트 '매일 점검'에 카드·오늘 데이터·
  가격 위치·최근 점검 기록·장부를 채움) → 웹 검색으로 뉴스 확인 → save_daily(사용자 확인 없이 바로 저장).
대상: 지금은 관심(★) 종목 전부. 나중에 사람이 정한 신호가 난 종목도 넣는다(signal_targets 자리).
기준일(base_date) = 마지막으로 확정 완료한 거래일(meta daily_final_through). 같은 종목·기준일은 한 번만
  (다시 저장하면 덮어씀). 뉴스는 서버가 모으지 않고 AI 가 웹 검색으로 찾는다.
판정: none 특이 없음 · info 참고 · watch 주목 · hit 조건 발생 · review 카드 다시 보기.
매수·매도를 권하지 않는다 — 카드의 깨지는 조건·현실이 되는 조건 기준으로 지금 위치만 체크.
보기: 종목분석 첫 화면 '오늘 점검', 종목상세 '매일 점검'(핵심사항 아래).
"""
import json
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query

from .. import db

router = APIRouter()
KST = timezone(timedelta(hours=9))
MAX_TEXT = 4000

VERDICTS = {"none": "특이 없음", "info": "참고", "watch": "주목", "hit": "조건 발생", "review": "카드 다시 보기"}
_RANK = {"review": 0, "hit": 1, "watch": 2, "info": 3, "none": 4}
EFFECTS = ("강화", "약화", "발생", "무관")
STATUSES = ("닿음", "가까워짐", "변화 없음", "멀어짐")
# 기준일 데이터를 만드는 저녁 배치 단계 (collect_progress.job)
_STEPS = (("daily", "일봉"), ("investor", "투자자동향"), ("short", "공매도"), ("reports", "리포트"),
          ("disclosures", "공시"))


def _d(s: str | None) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 and s.isdigit() else (s or "")


def _ymd(s: str) -> str:
    """'2026-12-11' / '20261211' → '20261211'. 틀리면 ValueError."""
    t = re.sub(r"[^0-9]", "", str(s or ""))
    if len(t) != 8:
        raise ValueError(f"기준일 형식이 아닙니다: {s!r} (YYYY-MM-DD)")
    date(int(t[:4]), int(t[4:6]), int(t[6:8]))
    return t


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def base_date(conn) -> str | None:
    """점검 기준일 = 마지막으로 확정 완료한 거래일."""
    v = db.meta_get(conn, "daily_final_through")
    if v:
        return v
    r = conn.execute("SELECT MAX(date) d FROM trading_days").fetchone()
    return r["d"] if r else None


# ==================== 대상 ====================

def signal_targets(conn, base: str) -> list[dict]:
    """신호가 난 종목 (대기 종목 등). 신호 기준은 사람이 정한 뒤 채운다 — 지금은 비어 있음.
    돌려줄 형식: [{"code": ..., "reason": "신호: 거래대금 20일 평균 3배"}]"""
    return []


def targets(conn) -> dict:
    base = base_date(conn)
    rows = [{"code": r["code"], "reason": "관심"} for r in conn.execute(
        "SELECT t.code FROM stock_tier t JOIN stocks s ON s.code=t.code WHERE t.tier='focus' ORDER BY s.name")]
    have = {r["code"] for r in rows}
    rows += [x for x in signal_targets(conn, base) if x["code"] not in have]
    out = []
    for x in rows:
        s = conn.execute("SELECT code, name FROM stocks WHERE code=?", (x["code"],)).fetchone()
        if not s:
            continue
        last = conn.execute("SELECT date FROM daily_bars WHERE code=? AND is_final=1 ORDER BY date DESC LIMIT 1",
                            (s["code"],)).fetchone()
        done = conn.execute("SELECT verdict FROM daily_checks WHERE code=? AND base_date=?",
                            (s["code"], base)).fetchone() if base else None
        out.append({"stock": f"{s['name']}({s['code']})", "code": s["code"], "name": s["name"],
                    "reason": x["reason"], "has_card": _card(conn, s["code"]) is not None,
                    "last_bar": _d(last["date"]) if last else None,
                    "checked": VERDICTS.get(done["verdict"]) if done else None})
    prog = {r["job"]: r for r in conn.execute(
        "SELECT job, phase, message, updated_at FROM collect_progress")}
    batch, warn = [], []
    for job, label in _STEPS:
        p = prog.get(job)
        st = p["phase"] if p else "기록 없음"
        batch.append({"step": label, "phase": st, "updated_at": p["updated_at"] if p else None,
                      "message": (p["message"] or "")[:200] if p else ""})
        if st in ("error", "running"):
            warn.append(f"{label} 단계가 '{st}' 상태 — 기준일 {_d(base)} 데이터가 빠졌을 수 있음")
    stale = [x["stock"] for x in out if x["last_bar"] and base and x["last_bar"] != _d(base)]
    if stale:
        warn.append(f"기준일 일봉이 없는 종목: {', '.join(stale)} (거래정지 또는 수집 누락)")
    return {"base_date": _d(base), "batch": batch, "warnings": warn, "targets": out,
            "todo": sum(1 for x in out if not x["checked"])}


def _card(conn, code: str):
    from .study import stock_ledger
    lg = stock_ledger(conn, code)
    if not lg:
        return None
    return conn.execute("SELECT id, raw, data, as_of, checks FROM ledger_cards WHERE ledger_id=? "
                        "ORDER BY id DESC LIMIT 1", (lg["id"],)).fetchone()


# ==================== 오늘 데이터 ({오늘데이터}) ====================

def _eok(v) -> str:
    x = (v or 0) / 1e8
    return f"{x:,.0f}억" if abs(x) >= 10 else f"{x:,.1f}억"


def data_text(conn, code: str, base: str | None) -> str:
    """기준일까지 최근 10거래일 주가·거래대금·수급·공매도 + 지난 점검 이후 리포트·공시 + 카드 일정."""
    base = base or base_date(conn)
    if not base:
        return "기준일 없음 (일봉 확정 기록 없음)"
    out = [f"기준일: {_d(base)} (마지막 확정 거래일) — TRP DB, 매일 저녁 수집. 금액 단위는 줄마다 표시"]
    bars = conn.execute("SELECT date, close, trade_value, is_final FROM daily_bars WHERE code=? AND date<=? "
                        "ORDER BY date DESC LIMIT 31", (code, base)).fetchall()
    if not bars:
        out.append("\n## 주가: 일봉 없음 (수집 전)")
    else:
        if bars[0]["date"] != base:
            out.append(f"\n※ 이 종목은 기준일 일봉이 없음 — 마지막 {_d(bars[0]['date'])} (거래정지 또는 수집 누락)")
        tv20 = [b["trade_value"] or 0 for b in bars[1:21]]
        avg20 = sum(tv20) / len(tv20) if tv20 else 0
        out += ["\n## 주가·거래대금 (최근 10거래일, 새 날짜가 위)",
                f"20일 평균 거래대금(기준일 전 20일) {_eok(avg20)}",
                "날짜 | 종가 | 등락 | 거래대금 | 20일 평균 대비"]
        for i, b in enumerate(bars[:10]):
            prev = bars[i + 1]["close"] if i + 1 < len(bars) else None
            pct = f"{(b['close'] / prev - 1) * 100:+.1f}%" if prev else "-"
            ratio = f"{(b['trade_value'] or 0) / avg20:.1f}배" if avg20 else "-"
            out.append(f"{_d(b['date'])} | {b['close']:,} | {pct} | {_eok(b['trade_value'])} | {ratio}"
                       + ("" if b["is_final"] else " (잠정)"))
    fl = conn.execute("SELECT date, foreign_, institution, individual, pension, etc_corp FROM investor_flows "
                      "WHERE code=? AND date<=? ORDER BY date DESC LIMIT 10", (code, base)).fetchall()
    if fl:
        out += ["\n## 투자자별 순매수 (최근 10거래일, 백만원)", "날짜 | 외국인 | 기관 | 개인 | 연기금 | 기타법인"]
        out += [f"{_d(r['date'])} | {r['foreign_'] or 0:+,} | {r['institution'] or 0:+,} | {r['individual'] or 0:+,}"
                f" | {r['pension'] or 0:+,} | {r['etc_corp'] or 0:+,}" for r in fl]
        for key, label in (("institution", "기관"), ("foreign_", "외국인")):
            n, sign = 0, 0
            for r in fl:
                v = r[key] or 0
                s = (v > 0) - (v < 0)
                if s == 0 or (sign and s != sign):
                    break
                sign, n = s, n + 1
            if n >= 3:
                out.append(f"- {label} {n}거래일 연속 순{'매수' if sign > 0 else '매도'}")
    else:
        out.append("\n## 투자자별 순매수: 수집분 없음")
    sh = conn.execute("SELECT date, short_weight, short_value FROM short_selling WHERE code=? AND date<=? "
                      "ORDER BY date DESC LIMIT 20", (code, base)).fetchall()
    if sh:
        w = [r["short_weight"] for r in sh if r["short_weight"] is not None]
        avg = f" · 20일 평균 비중 {sum(w) / len(w):.1f}%" if w else ""
        out += [f"\n## 공매도 (최근 5거래일{avg})", "날짜 | 거래 대비 비중 | 공매도 거래대금"]
        out += [f"{_d(r['date'])} | " + (f"{r['short_weight']:.1f}%" if r['short_weight'] is not None else "-")
                + f" | {_eok(r['short_value'])}" for r in sh[:5]]
    else:
        out.append("\n## 공매도: 수집분 없음")
    prev = conn.execute("SELECT MAX(base_date) d FROM daily_checks WHERE code=? AND base_date<?",
                        (code, base)).fetchone()["d"]
    since = prev or (datetime.strptime(base, "%Y%m%d") - timedelta(days=7)).strftime("%Y%m%d")
    label = f"지난 점검({_d(prev)}) 이후" if prev else f"최근 7일({_d(since)} 이후)"
    reps = conn.execute("SELECT date, broker, opinion, target_price, title, summary FROM reports "
                        "WHERE code=? AND date>? ORDER BY date DESC LIMIT 10", (code, since)).fetchall()
    out.append(f"\n## 새 리포트 — {label} {len(reps)}건")
    for r in reps:
        tp = f" 목표가 {r['target_price']:,}원" if r["target_price"] else ""
        before = conn.execute("SELECT target_price, opinion FROM reports WHERE code=? AND broker=? AND date<? "
                              "AND target_price IS NOT NULL ORDER BY date DESC LIMIT 1",
                              (code, r["broker"], r["date"])).fetchone()
        chg = ""
        if before and r["target_price"] and before["target_price"] != r["target_price"]:
            chg = f" (직전 {before['target_price']:,}원에서 변경)"
        out.append(f"- {_d(r['date'])} {r['broker']} {r['opinion'] or ''}{tp}{chg} — {r['title']}")
        for line in (r["summary"] or "").splitlines()[:3]:
            if line.strip():
                out.append(f"  - {line.strip()}")
    discs = conn.execute("SELECT rcept_no, rcept_dt, title, submitter FROM disclosures WHERE code=? AND rcept_dt>? "
                         "ORDER BY rcept_dt DESC LIMIT 15", (code, since)).fetchall()
    out.append(f"\n## 새 공시 — {label} {len(discs)}건")
    out += [f"- {_d(r['rcept_dt'])} {r['title']} ({r['submitter'] or ''}) "
            f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r['rcept_no']}" for r in discs]
    card = _card(conn, code)
    if card and card["checks"]:
        try:
            evs = json.loads(card["checks"])
        except ValueError:
            evs = []
        lo = (datetime.strptime(base, "%Y%m%d") - timedelta(days=7)).strftime("%Y-%m-%d")
        hi = (datetime.strptime(base, "%Y%m%d") + timedelta(days=14)).strftime("%Y-%m-%d")
        near = [e for e in evs if e.get("key") and lo <= e["key"] <= hi]
        out.append(f"\n## 카드 일정 중 기준일 앞뒤(-7일 ~ +14일) {len(near)}건")
        out += [f"- {e['date']} {e['what']}" for e in near]
    return "\n".join(out)


def history_text(conn, code: str, base: str | None, n: int = 7) -> str:
    rows = conn.execute("SELECT base_date, verdict, summary, data FROM daily_checks WHERE code=? AND base_date<? "
                        "ORDER BY base_date DESC LIMIT ?", (code, base or "99999999", n)).fetchall()
    if not rows:
        return "점검 기록 없음 (첫 점검)"
    out = []
    for r in rows:
        nxt = ""
        try:
            nxt = json.loads(r["data"]).get("next") or ""
        except ValueError:
            pass
        out.append(f"- {_d(r['base_date'])} [{VERDICTS.get(r['verdict'], r['verdict'])}] {r['summary'] or ''}"
                   + (f" / 다음에 볼 것: {nxt}" if nxt else ""))
    return "\n".join(out)


# ==================== 저장 (MCP save_daily) ====================

def _obj(props: dict, required: list[str], enums: dict | None = None) -> dict:
    p = {k: {"type": "string", "description": v} for k, v in props.items()}
    for k, e in (enums or {}).items():
        p[k]["enum"] = list(e)
    return {"type": "object", "properties": p, "required": required}


_NEWS = {"title": "기사 제목", "source": "매체", "date": "날짜 YYYY-MM-DD", "url": "주소",
         "note": "무엇이 중요한지 한 줄 (확인 안 된 내용이면 '확인 안 됨')"}
_LINK = {"part": "카드의 어느 칸 (예: '핵심 동인 2', '리스크 1', '섹터 악재', '일정', '카드 밖')",
         "effect": "강화 / 약화 / 발생 / 무관", "note": "어떻게 닿는지 한두 문장"}
_COND = {"cond": "카드의 깨지는 조건 또는 현실이 되는 조건 (카드 문구 그대로 짧게)",
         "status": "닿음 / 가까워짐 / 변화 없음 / 멀어짐", "note": "근거 한 줄"}

CHECK_SCHEMA = {
    "type": "object",
    "description": "매일 점검 결과 (프롬프트 '매일 점검'의 단계대로)",
    "properties": {
        "verdict": {"type": "string", "enum": list(VERDICTS),
                    "description": "판정: none 특이 없음 / info 참고 / watch 주목 / hit 조건 발생 / review 카드 다시 보기"},
        "summary": {"type": "string", "description": "한 줄 — 오늘 이 종목에 무슨 일이 있었고 카드에 어떤 뜻인가"},
        "happened": {"type": "string", "description": "무슨 일이 있었나 — 사실만 2~5문장 (조용한 날은 '평소 범위 안')"},
        "news": {"type": "array", "description": "실제로 쓴 뉴스 (웹 검색)", "items": _obj(_NEWS, ["title"])},
        "card_links": {"type": "array", "description": "카드와 대조 — 오늘 일이 닿은 칸",
                       "items": _obj(_LINK, ["part", "effect"], {"effect": EFFECTS})},
        "conditions": {"type": "array", "description": "매매 체크 — 카드의 깨지는 조건·현실이 되는 조건마다 지금 상태",
                       "items": _obj(_COND, ["cond", "status"], {"status": STATUSES})},
        "position": {"type": "string", "description": "가격·수급 자리 한두 문장 (250일 구간 위치, 수급 흐름, 거래대금)"},
        "next": {"type": "string", "description": "다음에 볼 것 한 줄"},
    },
    "required": ["verdict", "summary", "happened"],
}


def _s(v) -> str:
    s = re.sub(r"[ \t]+", " ", str(v if v is not None else "")).strip()
    if len(s) > MAX_TEXT:
        raise ValueError(f"칸 내용이 너무 깁니다 ({MAX_TEXT}자 이하): {s[:30]}…")
    return s


def _rows(v, keys: dict, need: list[str], label: str, enums: dict | None = None) -> list[dict]:
    if v in (None, ""):
        return []
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            raise ValueError(f"{label}: 목록 형식이 아닙니다")
    if not isinstance(v, list):
        raise ValueError(f"{label}: 목록 형식이 아닙니다")
    out = []
    for x in v[:20]:
        if not isinstance(x, dict):
            raise ValueError(f"{label}: 항목마다 칸 이름이 있는 객체여야 합니다")
        r = {k: _s(x.get(k)) for k in keys}
        if not any(r.values()):
            continue
        miss = [k for k in need if not r[k]]
        if miss:
            raise ValueError(f"{label}: {', '.join(miss)} 칸이 비어 있습니다")
        for k, allowed in (enums or {}).items():
            if r[k] and r[k] not in allowed:
                raise ValueError(f"{label}: {k} 는 {' / '.join(allowed)} 중 하나 (지금 '{r[k]}')")
        out.append(r)
    return out


def normalize(check) -> dict:
    if isinstance(check, str):
        try:
            check = json.loads(check)
        except ValueError:
            raise ValueError("check 는 칸별 객체여야 합니다")
    if not isinstance(check, dict):
        raise ValueError("check 는 칸별 객체여야 합니다")
    v = _s(check.get("verdict")).lower()
    if v not in VERDICTS:
        raise ValueError(f"verdict 는 {' / '.join(VERDICTS)} 중 하나 (지금 '{v}')")
    d = {"verdict": v, "summary": _s(check.get("summary")), "happened": _s(check.get("happened")),
         "news": _rows(check.get("news"), _NEWS, ["title"], "news"),
         "card_links": _rows(check.get("card_links"), _LINK, ["part", "effect"], "card_links",
                             {"effect": EFFECTS}),
         "conditions": _rows(check.get("conditions"), _COND, ["cond", "status"], "conditions",
                             {"status": STATUSES}),
         "position": _s(check.get("position")), "next": _s(check.get("next"))}
    if not d["summary"]:
        raise ValueError("summary(한 줄)가 비어 있습니다")
    if not d["happened"]:
        raise ValueError("happened(무슨 일이 있었나)가 비어 있습니다")
    return d


def unknown_keys(check) -> list[str]:
    if isinstance(check, str):
        try:
            check = json.loads(check)
        except ValueError:
            return []
    if not isinstance(check, dict):
        return []
    out = [k for k in check if k not in CHECK_SCHEMA["properties"]]
    for name, keys in (("news", _NEWS), ("card_links", _LINK), ("conditions", _COND)):
        for x in check.get(name) or []:
            if isinstance(x, dict):
                out += [f"{name}.{k}" for k in x if k not in keys]
    return sorted(set(out))


def to_markdown(d: dict, name: str, base: str) -> str:
    L = [f"## 매일 점검 {name} — {_d(base)} [{VERDICTS[d['verdict']]}]", "", f"**한 줄** {d['summary']}", "",
         f"**무슨 일** {d['happened']}"]
    if d["news"]:
        L += ["", "**뉴스**"] + [f"- {x['date']} {x['source']} — {x['title']}"
                                 + (f" ({x['note']})" if x["note"] else "") + (f" {x['url']}" if x["url"] else "")
                                 for x in d["news"]]
    if d["card_links"]:
        L += ["", "**카드와 대조**"] + [f"- {x['part']} · {x['effect']}: {x['note']}" for x in d["card_links"]]
    if d["conditions"]:
        L += ["", "**매매 체크**"] + [f"- {x['cond']} → {x['status']}" + (f" ({x['note']})" if x["note"] else "")
                                    for x in d["conditions"]]
    if d["position"]:
        L += ["", f"**자리** {d['position']}"]
    if d["next"]:
        L += ["", f"**다음에 볼 것** {d['next']}"]
    return "\n".join(L)


def save(code: str, base: str, check, user: str | None, reason: str = "") -> dict:
    d = normalize(check)
    base = _ymd(base)
    conn = db.connect()
    try:
        s = conn.execute("SELECT code, name FROM stocks WHERE code=?", (code,)).fetchone()
        if not s:
            raise ValueError(f"종목 없음: {code}")
        card = _card(conn, code)
        raw = to_markdown(d, s["name"], base)
        conn.execute(
            "INSERT INTO daily_checks(code, base_date, verdict, summary, data, raw, card_id, reason, saved_by, saved_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(code, base_date) DO UPDATE SET verdict=excluded.verdict, "
            "summary=excluded.summary, data=excluded.data, raw=excluded.raw, card_id=excluded.card_id, "
            "reason=excluded.reason, saved_by=excluded.saved_by, saved_at=excluded.saved_at",
            (code, base, d["verdict"], d["summary"], json.dumps(d, ensure_ascii=False), raw,
             card["id"] if card else None, reason, user, _now()))
        conn.commit()
        return {"verdict": VERDICTS[d["verdict"]], "base_date": _d(base),
                "saved_fields": {"뉴스": len(d["news"]), "카드와 대조": len(d["card_links"]),
                                 "매매 체크": len(d["conditions"]), "자리": bool(d["position"]),
                                 "다음에 볼 것": bool(d["next"])},
                "ignored": unknown_keys(check)}
    finally:
        conn.close()


# ==================== 화면 API ====================

def _row(r) -> dict:
    d = dict(r)
    try:
        d["data"] = json.loads(d.get("data") or "{}")
    except ValueError:
        d["data"] = {}
    d["verdict_label"] = VERDICTS.get(d["verdict"], d["verdict"])
    d["base_date"] = _d(d["base_date"])
    return d


@router.get("/api/daily-checks")
def list_checks(date_: str | None = Query(None, alias="date")):
    """오늘 점검(종목분석 첫 화면): 가장 최근 기준일(또는 ?date_=)의 점검, 판정 무거운 순."""
    conn = db.connect(readonly=True)
    try:
        if date_:
            try:
                b = _ymd(date_)
            except ValueError as e:
                raise HTTPException(400, str(e))
        else:
            r = conn.execute("SELECT MAX(base_date) d FROM daily_checks").fetchone()
            b = r["d"] if r else None
        if not b:
            return {"base_date": None, "items": [], "dates": []}
        rows = conn.execute("SELECT c.id, c.code, s.name, c.base_date, c.verdict, c.summary, c.data, c.reason, "
                            "c.saved_at FROM daily_checks c JOIN stocks s ON s.code=c.code WHERE c.base_date=?",
                            (b,)).fetchall()
        items = sorted((_row(r) for r in rows), key=lambda x: (_RANK.get(x["verdict"], 9), x["name"]))
        dates = [_d(r["base_date"]) for r in conn.execute(
            "SELECT DISTINCT base_date FROM daily_checks ORDER BY base_date DESC LIMIT 30")]
        return {"base_date": _d(b), "items": items, "dates": dates}
    finally:
        conn.close()


@router.get("/api/daily-checks/latest")
def latest_checks():
    """종목분석 관심·대기 목록용: 종목마다 가장 최근 점검 한 건 (code → item). base_date = 전체 최신 기준일."""
    conn = db.connect(readonly=True)
    try:
        rows = conn.execute(
            "SELECT c.id, c.code, c.base_date, c.verdict, c.summary, c.data, c.reason, c.saved_at FROM daily_checks c "
            "JOIN (SELECT code, MAX(base_date) b FROM daily_checks GROUP BY code) m ON m.code=c.code AND m.b=c.base_date"
        ).fetchall()
        items = {r["code"]: _row(r) for r in rows}
        b = max((r["base_date"] for r in rows), default=None)
        return {"base_date": _d(b) if b else None, "items": items}
    finally:
        conn.close()


@router.get("/api/stocks/{code}/daily-checks")
def stock_checks(code: str, limit: int = 20):
    conn = db.connect(readonly=True)
    try:
        rows = conn.execute("SELECT id, code, base_date, verdict, summary, data, reason, saved_by, saved_at "
                            "FROM daily_checks WHERE code=? ORDER BY base_date DESC LIMIT ?",
                            (code, max(1, min(limit, 100)))).fetchall()
        return {"items": [_row(r) for r in rows]}
    finally:
        conn.close()


@router.delete("/api/daily-checks/{cid}")
def delete_check(cid: int):
    conn = db.connect()
    try:
        n = conn.execute("DELETE FROM daily_checks WHERE id=?", (cid,)).rowcount
        conn.commit()
        if not n:
            raise HTTPException(404, "점검 기록 없음")
        return {"deleted": True}
    finally:
        conn.close()
