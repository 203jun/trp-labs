"""스터디 = 장부 생성 (형식 3, 2026-12). 종목 하나 = 장부 하나.

흐름: 종목상세 [스터디] → claude.ai 새 대화 → MCP study_start (프롬프트 '시작' + 카드·카드 이후 변동·장부)
      → 자유 문답 → 사용자가 "장부 마감" → MCP study_finish (프롬프트 '끝' + 최신 장부)
      → AI 가 장부 전체를 다시 써서 보여 줌 → 사용자가 "저장" → MCP save_ledger.

저장 = 장부 전체를 통째 교체 (질문 단위 합치기는 AI 가 정리할 때 한다).
- ledgers 행을 그대로 쓴다: kind='종목', target=종목명, raw=장부 마크다운 전체, fmt='3'.
  카드(ledger_cards, card.py)·HTML 자료(ledger_html)·연결 종목(ledger_stocks)이 장부 id 로 붙어 있어서다.
- 이전 본문은 ledger_versions 에 판으로 남는다(저장한 사람·시각).
- 이슈 수('## 이슈' 머리)가 줄면 force 없이는 저장하지 않고 경고를 돌려준다(AI 가 내용을 빠뜨리는 것 방지).
"""
import json
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException

from .. import db

router = APIRouter()

FMT = "3"
KST = timezone(timedelta(hours=9))
MAX_TEXT = 1_000_000
_RE_ISSUE = re.compile(r"^#{2,3}\s*이슈\s*\d*", re.M)


def today() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def _d(s: str | None) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 and s.isdigit() else (s or "")


def count_issues(text: str | None) -> int:
    return len(_RE_ISSUE.findall(text or ""))


# ==================== 읽기 ====================

def stock_ledger(conn, code: str):
    """이 종목의 장부 (없으면 None)."""
    return conn.execute(
        "SELECT l.* FROM ledger_stocks ls JOIN ledgers l ON l.id=ls.ledger_id "
        "WHERE ls.code=? AND l.kind='종목' ORDER BY l.id LIMIT 1", (code,)).fetchone()


def ledger_text(conn, lg) -> str:
    """장부 본문 마크다운."""
    return (lg["raw"] or "") if lg is not None else ""


def latest_card(conn, ledger_id: int):
    return conn.execute("SELECT raw, data, as_of, saved_by, saved_at FROM ledger_cards WHERE ledger_id=? "
                        "ORDER BY id DESC LIMIT 1", (ledger_id,)).fetchone()


def card_changes(conn, code: str, since: str) -> str:
    """since(YYYYMMDD) 이후 주가·수급·리포트·공시 변동 (서버 계산, 카드 점검 재료).
    나중에 '매일 카드 점검'도 이 함수를 쓴다."""
    out = [f"기준: {_d(since)} 이후 ~ 최근 수집분 (TRP DB, 매일 저녁 수집)"]
    base = conn.execute("SELECT date, close FROM daily_bars WHERE code=? AND date<=? "
                        "ORDER BY date DESC LIMIT 1", (code, since)).fetchone()
    last = conn.execute("SELECT date, close, is_final FROM daily_bars WHERE code=? "
                        "ORDER BY date DESC LIMIT 1", (code,)).fetchone()
    if base and last and last["date"] > base["date"] and base["close"]:
        pct = (last["close"] / base["close"] - 1) * 100
        hl = conn.execute("SELECT MAX(high) h, MIN(low) l FROM daily_bars WHERE code=? AND date>?",
                          (code, base["date"])).fetchone()
        out.append(f"- 주가: {base['close']:,} ({_d(base['date'])}) → {last['close']:,} ({_d(last['date'])}"
                   f"{'' if last['is_final'] else ' 잠정'}) {pct:+.1f}%, 기간 고가 {hl['h']:,} / 저가 {hl['l']:,}")
    else:
        out.append("- 주가: 기간 중 새 일봉 없음")
    f = conn.execute("SELECT COUNT(*) n, SUM(foreign_) fo, SUM(institution) ins, SUM(individual) ind "
                     "FROM investor_flows WHERE code=? AND date>?", (code, since)).fetchone()
    if f and f["n"]:
        out.append(f"- 수급 순매수({f['n']}일, 금액 백만원): 외국인 {f['fo'] or 0:+,} / 기관 {f['ins'] or 0:+,}"
                   f" / 개인 {f['ind'] or 0:+,}")
    else:
        out.append("- 수급: 기간 중 수집분 없음")
    reps = conn.execute("SELECT date, broker, opinion, target_price, title FROM reports "
                        "WHERE code=? AND date>? ORDER BY date DESC LIMIT 10", (code, since)).fetchall()
    out.append(f"- 신규 리포트 {len(reps)}건" + ("" if reps else " (리포트 매일 수집이 꺼져 있으면 비어 있음)"))
    for r in reps:
        tp = f" 목표가 {r['target_price']:,}" if r["target_price"] else ""
        out.append(f"  - {_d(r['date'])} {r['broker']} {r['opinion'] or ''}{tp} — {r['title']}")
    discs = conn.execute("SELECT rcept_dt, title FROM disclosures WHERE code=? AND rcept_dt>? "
                         "ORDER BY rcept_dt DESC LIMIT 15", (code, since)).fetchall()
    out.append(f"- 신규 공시 {len(discs)}건")
    for r in discs:
        out.append(f"  - {_d(r['rcept_dt'])} {r['title']}")
    return "\n".join(out)


def context(conn, code: str) -> dict:
    """프롬프트 변수 재료: 종목·카드·카드 이후 변동·장부."""
    s = conn.execute("SELECT code, name FROM stocks WHERE code=?", (code,)).fetchone()
    if not s:
        raise ValueError(f"종목 없음: {code}")
    lg = stock_ledger(conn, code)
    card = latest_card(conn, lg["id"]) if lg else None
    changes = ""
    if card:
        since = None
        # 주간 갱신(refresh.py)으로 일정·계획만 바뀐 판이면 판단을 내린 판의 저장 시각부터 (카드 이후 변동이 갱신마다 끊기지 않게)
        judged = card["saved_at"]
        try:
            judged = (json.loads(card["data"] or "{}").get("refreshed") or {}).get("judged_at") or judged
        except ValueError:
            pass
        if judged:
            try:
                since = datetime.fromisoformat(judged).astimezone(KST).strftime("%Y%m%d")
            except ValueError:
                since = None
        if since:
            changes = card_changes(conn, code, since)
    text = ledger_text(conn, lg)
    return {
        "code": s["code"], "name": s["name"], "today": today(),
        "ledger_id": lg["id"] if lg else None,
        "ledger": text or "장부 없음 — 첫 분석",
        "has_ledger": bool(text),
        "card": card["raw"] if card else "카드 없음",
        "has_card": bool(card),
        "card_changes": changes or ("(카드 작성 시각을 알 수 없음)" if card else "(카드 없음)"),
        "profile": _profile_text(conn, s["code"]) or "없음",
    }


def _profile_text(conn, code: str) -> str:
    from .profile import profile_text
    return profile_text(conn, code)


def _price_pos(conn, code: str) -> str:
    from .card import price_position
    return price_position(conn, code)


def _levels_text(conn, code: str) -> str:
    from . import levels
    return levels.to_text(levels.compute(conn, code))


def _briefs(ledger_id) -> str:
    if not ledger_id:
        return "장부가 없어 목록 없음"
    from .ledger import ledger_briefs
    return ledger_briefs(ledger_id)["text"]


def _daily(fn: str, conn, ctx: dict) -> str:
    from . import daily
    return getattr(daily, fn)(conn, ctx["code"], ctx.get("base_date"))


def fill_prompt(conn, key: str, ctx: dict, user: str | None) -> str:
    """프롬프트(key) 본문의 {변수}를 채운다. 본문 = backend/prompts/<key>.md, 변수 = backend/prompts VARS (2026-12-19 코드로 옮김)."""
    from .. import prompts
    body = prompts.body(key)
    if not body.strip():
        raise ValueError(f"프롬프트 '{key}' 본문이 없습니다 (backend/prompts/{key}.md).")
    vals = {"login": user or "", "today": ctx["today"], "stock_name": ctx["name"],
            "stock_code": ctx["code"], "ledger": ctx["ledger"], "card": ctx["card"],
            "card_changes": ctx["card_changes"], "profile": ctx.get("profile", "없음")}
    lazy = {"price_pos": lambda: _price_pos(conn, ctx["code"]),     # 쓰는 프롬프트에서만 계산
            "briefs": lambda: _briefs(ctx.get("ledger_id")),
            "daily_data": lambda: _daily("data_text", conn, ctx),          # 매일 점검 (daily.py)
            "daily_history": lambda: _daily("history_text", conn, ctx),
            "levels": lambda: _levels_text(conn, ctx["code"])}             # {가격후보} (levels.py)
    def rep(m):
        source = prompts.VAR_SOURCE.get(m.group(1))
        if not source:
            return m.group(0)
        if source in lazy:
            vals[source] = x = vals[source] if source in vals else lazy[source]()
        else:
            x = vals.get(source)
        return x if x else m.group(0)
    return re.sub(r"\{([^{}\n]{1,20})\}", rep, body)


# ==================== 저장 ====================

_RE_FENCE_LINE = re.compile(r"^\s*```")


def _strip_fences(lines: list[str]) -> list[str]:
    """코드 블록(```)째 보낸 경우: 장부가 든 블록이 있으면 블록 안의 줄만, 아니면 ``` 줄만 뺀다."""
    if not any(_RE_FENCE_LINE.match(ln) for ln in lines):
        return lines
    inside, keep, has_ledger = False, [], False
    for ln in lines:
        if _RE_FENCE_LINE.match(ln):
            inside = not inside
            continue
        if inside:
            keep.append(ln)
            has_ledger = has_ledger or ln.strip().startswith("## 장부")
    return keep if has_ledger else [ln for ln in lines if not _RE_FENCE_LINE.match(ln)]


def _clean(text: str) -> str:
    lines = _strip_fences((text or "").replace("\r\n", "\n").split("\n"))
    t = "\n".join(lines).strip()
    i = t.find("## 장부")
    return t[i:] if i > 0 else t


def save(code: str, body: str, user: str | None, force: bool = False) -> dict:
    """장부 전체 저장(통째 교체, 이전 본문은 판으로 보관)."""
    text = _clean(body)
    if not text.startswith("## 장부"):
        raise ValueError("장부는 '## 장부' 로 시작해야 합니다 (프롬프트 '끝'의 출력 형식).")
    if len(text) > MAX_TEXT:
        raise ValueError("장부가 너무 깁니다.")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = db.connect()
    try:
        s = conn.execute("SELECT code, name FROM stocks WHERE code=?", (code,)).fetchone()
        if not s:
            raise ValueError(f"종목 없음: {code}")
        lg = stock_ledger(conn, code)
        if lg is None:   # 이름이 같은 종목 장부가 연결 없이 있으면 그것을 쓴다 (UNIQUE kind·target)
            lg = conn.execute("SELECT * FROM ledgers WHERE kind='종목' AND target=?", (s["name"],)).fetchone()
        old = ledger_text(conn, lg)
        n_old, n_new = count_issues(old), count_issues(text)
        if n_new < n_old and not force:
            return {"saved": False, "issues": n_new, "prev_issues": n_old,
                    "warning": f"이슈가 {n_old}개 → {n_new}개로 줄었습니다. 빠진 이슈가 없는지 사용자에게 확인받고, "
                               "의도한 것이면 force=true 로 다시 저장하세요."}
        if lg is None:
            cur = conn.execute(
                "INSERT INTO ledgers(kind,target,authors,organized_at,raw,updated_by,updated_at,fmt) "
                "VALUES('종목',?,?,?,?,?,?,?)", (s["name"], user, today(), text, user, now, FMT))
            lid = cur.lastrowid
        else:
            lid = lg["id"]
            if old.strip():
                conn.execute("INSERT INTO ledger_versions(ledger_id,raw,saved_by,saved_at) VALUES(?,?,?,?)",
                             (lid, old, lg["updated_by"], lg["updated_at"]))
            conn.execute("UPDATE ledgers SET raw=?, fmt=?, organized_at=?, updated_by=?, updated_at=? WHERE id=?",
                         (text, FMT, today(), user, now, lid))
        conn.execute("INSERT OR IGNORE INTO ledger_stocks(ledger_id, code) VALUES(?,?)", (lid, code))
        ver = conn.execute("SELECT COUNT(*) FROM ledger_versions WHERE ledger_id=?", (lid,)).fetchone()[0] + 1
        conn.commit()
        return {"saved": True, "ledger_id": lid, "version": ver, "issues": n_new, "prev_issues": n_old,
                "url": f"/ledger?id={lid}"}
    finally:
        conn.close()


# ==================== 화면 API ====================

@router.get("/api/stocks/{code}/study")
def study_context(code: str):
    """프롬프트 메뉴에서 '장부 생성' 프롬프트를 종목으로 채워 복사할 때 쓰는 값."""
    conn = db.connect(readonly=True)
    try:
        return context(conn, code)
    except ValueError as e:
        raise HTTPException(404, str(e))
    finally:
        conn.close()
