"""카드 주간 갱신 (2026-12-19): 관심 종목 카드의 '일정'·'계획' 칸만 다시 맞춘다. 판단(한 줄·투자포인트·리스크·섹터)은 그대로.

돌리는 법: claude.ai 예약 작업 'TRP 카드 주간 갱신'(일 08:00)이 TRP 커넥터(MCP)로
  refresh_list(이번 주 대상, 한 번에 최대 BATCH 개 + 남은 수) → 종목마다 refresh_start(프롬프트 '카드 주간 갱신'에
  카드·카드 이후 변동·최근 리포트공시 + 계획 칸 고정 지시·오늘 가격대 후보) → 웹 검색으로 새 일정 확인 →
  save_refresh(일정·계획, 바뀐 것 없으면 unchanged) 를 remaining 이 0 이 될 때까지 반복.
- 대상: 관심(★) 종목 중 칸별 카드(data)가 있는 것. 최근 REFRESH_DAYS 일 안에 카드를 만들었거나 갱신한 종목은 뺀다
  → 예약이 중간에 끊겨도 다시 돌리면 남은 종목만. 많으면 parts·part 로 나눠 돌릴 수 있다(분류와 같은 방식).
- 저장: 바뀐 게 있으면 카드 새 판(다른 칸은 그대로 복사, 기준일 as_of 유지, data.refreshed = {at, by, judged_at, note}).
  judged_at = 판단을 내린 원래 판의 저장 시각 → study 의 {카드이후변동}이 갱신마다 끊기지 않음.
  바뀐 게 없으면(unchanged) 새 판 없이 card_refresh_log 에만 남긴다(다음 주까지 대상에서 빠짐).
"""
import json
from datetime import datetime, timedelta, timezone

from .. import db

KST = timezone(timedelta(hours=9))
REFRESH_DAYS = 6       # 이 안에 만들었거나 갱신한 카드는 이번 주 대상 아님
BATCH = 10             # refresh_list 한 번에 주는 종목 수


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _part_of(code: str, parts: int) -> int:
    return sum(ord(c) for c in code) % max(1, parts)


def _last_touch(conn, code: str, card_saved_at: str | None) -> str | None:
    """마지막으로 카드를 만들었거나 갱신(바뀐 것 없음 포함)한 시각 (ISO UTC)."""
    r = conn.execute("SELECT MAX(at) a FROM card_refresh_log WHERE code=?", (code,)).fetchone()
    return max([x for x in (card_saved_at, r["a"] if r else None) if x], default=None)


def targets(conn, limit: int = BATCH, part: int = 0, parts: int = 1) -> dict:
    from .study import stock_ledger
    cut = (datetime.now(timezone.utc) - timedelta(days=REFRESH_DAYS)).isoformat(timespec="seconds")
    rows = conn.execute("SELECT t.code, s.name FROM stock_tier t JOIN stocks s ON s.code=t.code "
                        "WHERE t.tier='focus' ORDER BY s.name").fetchall()
    todo, done, skip = [], [], []
    for r in rows:
        if parts > 1 and _part_of(r["code"], parts) != part:
            continue
        lg = stock_ledger(conn, r["code"])
        c = conn.execute("SELECT data, as_of, saved_at FROM ledger_cards WHERE ledger_id=? ORDER BY id DESC LIMIT 1",
                         (lg["id"],)).fetchone() if lg else None
        if not c or not c["data"]:
            skip.append(f"{r['name']}({r['code']}) — 칸별 카드 없음")
            continue
        last = _last_touch(conn, r["code"], c["saved_at"])
        (done if last and last >= cut else todo).append(
            {"stock": f"{r['name']}({r['code']})", "code": r["code"], "card_as_of": c["as_of"], "last_touch": last})
    return {"targets": todo[:limit], "remaining": max(0, len(todo) - limit), "total_todo": len(todo),
            "done_this_week": len(done), "skipped": skip,
            "instruction": "targets 의 종목마다 refresh_start → (웹 검색으로 새 일정 확인) → save_refresh 순서로 하나씩 끝낸다. "
                           "끝나면 refresh_list 를 다시 불러 remaining 이 0 이 될 때까지 반복한다. 사용자 확인 없이 진행한다. "
                           "마지막에 종목별 한 줄(바뀐 일정·계획 · 판단 대조 / 바뀐 것 없음)로 요약한다."}


def start_prompt(conn, code: str, user: str | None) -> dict:
    from . import plan as plan_mod, study
    ctx = study.context(conn, code)
    if not ctx["has_card"]:
        raise ValueError("카드가 없습니다 — 주간 갱신은 카드가 있는 종목만.")
    # 가격선은 저장 때 서버가 자동으로 다시 맞춤(2026-12-25) — 참고로 지금 고르면 어떻게 되는지만 보여 줌
    p = plan_mod.normalize(conn, code, {})
    guide = ("# 계획 가격선 (TRP 고정 지시)\n가격선은 save_refresh 때 서버가 오늘 가격으로 자동으로 다시 맞춘다(자동 선은 다시 고르고, "
             "사람이 직접 고른 선은 가격이 넘었을 때만). plan 에는 waiting·note 만 넣는다.\n[오늘 자동으로 고르면]\n"
             + plan_mod.lines_text(p))
    return {"prompt": study.fill_prompt(conn, "card_refresh", ctx, user) + "\n\n" + guide}


# 판단 칸 대조 (2026-12-26): 주간 갱신이 카드의 투자포인트·리스크·섹터·한 줄을 하나씩 보고 바뀐 것만 적는다 → '카드 다시 볼 종목'
JUDGE_PARTS = ("투자포인트", "리스크", "섹터", "한 줄")
JUDGE_CHANGES = {"투자포인트": ("흔들림", "현실화", "새로"), "리스크": ("커짐", "줄어듦", "새로"),
                 "섹터": ("나빠짐", "좋아짐"), "한 줄": ("낡음",)}
JUDGE_TONE = {"흔들림": "bad", "커짐": "bad", "나빠짐": "bad", "낡음": "mid", "현실화": "good", "줄어듦": "good", "좋아짐": "good"}
JUDGE_MAX = 6
JUDGE_SINCE = "2026-12-26"   # 판단 대조를 시작한 날 — 이 뒤 주간 갱신 기록이 없으면 '아직 대조 전'


def judge_tone(j: dict) -> str:
    if j.get("change") == "새로":
        return "good" if j.get("part") == "투자포인트" else "bad"
    return JUDGE_TONE.get(j.get("change"), "mid")


def _judge(judge, card: dict) -> list[dict]:
    """AI 가 보낸 판단 대조를 검사 — 칸 이름·바뀜 종류 고정, '새로'가 아니면 카드에 있는 이름이어야 (비슷하면 카드 이름으로)."""
    if judge is None:
        return []
    if isinstance(judge, str):
        judge = json.loads(judge) if judge.strip() else []
    names = {"투자포인트": [x.get("what") or "" for x in card.get("drivers") or []],
             "리스크": [x.get("what") or "" for x in card.get("risks") or []],
             "섹터": [(card.get("sector") or {}).get("name") or "섹터"], "한 줄": ["한 줄"]}
    out = []
    for j in judge[:JUDGE_MAX]:
        part, ch = (j.get("part") or "").strip(), (j.get("change") or "").strip()
        if part not in JUDGE_CHANGES:
            raise ValueError(f"judge.part 는 {'·'.join(JUDGE_PARTS)} 중 하나 (받은 값: {part})")
        if ch not in JUDGE_CHANGES[part]:
            raise ValueError(f"{part} 의 change 는 {'·'.join(JUDGE_CHANGES[part])} 중 하나 (받은 값: {ch})")
        nm = (j.get("name") or "").strip()
        if part in ("섹터", "한 줄"):
            nm = names[part][0]
        elif ch != "새로":
            hit = [n for n in names[part] if n and (n == nm or nm in n or n in nm)]
            if not hit:
                raise ValueError(f"카드에 없는 {part} 이름: '{nm}' — 카드의 이름 그대로 쓰거나(" + " · ".join(n for n in names[part] if n)
                                 + "), 카드에 없던 것이면 change='새로'")
            nm = hit[0]
        why = (j.get("why") or "").strip()
        if not why:
            raise ValueError(f"{part} '{nm}' 의 why(무슨 일이 있었나 한 문장)를 넣으세요")
        out.append({"part": part, "name": nm[:30], "change": ch, "why": why[:160],
                    "date": (j.get("date") or "").strip()[:10], "source": (j.get("source") or "").strip()[:80]})
    return out


def save(code: str, events, plan, note: str, user: str | None, unchanged: bool = False, alert: bool = False,
         judge=None) -> dict:
    from . import card as card_mod, plan as plan_mod
    from .study import stock_ledger
    conn = db.connect()
    try:
        lg = stock_ledger(conn, code)
        last = conn.execute("SELECT data, as_of, saved_at FROM ledger_cards WHERE ledger_id=? ORDER BY id DESC LIMIT 1",
                            (lg["id"],)).fetchone() if lg else None
        if not last or not last["data"]:
            raise ValueError("칸별 카드가 없습니다.")
        d = json.loads(last["data"])
        jd = _judge(judge, d)
        jtxt = json.dumps(jd, ensure_ascii=False) if jd else None
        alert = bool(alert) or bool(jd)
        note = (note or "").strip()[:300]
        cur = d.get("plan") or {}
        if isinstance(plan, dict):            # AI 는 기다리는 것·한 줄만 (가격선은 무시)
            cur = {**cur, **{k: plan[k] for k in ("waiting", "note") if k in plan}}
            cur["waiting"] = plan_mod._waiting(cur.get("waiting"))
            cur["note"] = plan_mod._txt(cur.get("note"), 200)
        new_plan, moved, why = plan_mod.realign(conn, code, cur)
        if unchanged and not moved:
            conn.execute("INSERT INTO card_refresh_log(code, at, by, changed, alert, note, judge) VALUES(?,?,?,0,?,?,?)",
                         (code, _now(), user, int(bool(alert)), note or "바뀐 것 없음", jtxt))
            conn.commit()
            return {"changed": False, "message": "바뀐 것 없음 — 새 판 없이 기록만 남김(이번 주 대상에서 빠짐)"}
        if moved:
            note = (note + " · " if note and not unchanged else "") + f"가격선: {why}"
        judged = (d.get("refreshed") or {}).get("judged_at") or last["saved_at"]
        if events is not None and not unchanged:
            d["events"] = events
        d["plan"] = new_plan
        lid = lg["id"]
    finally:
        conn.close()
    refreshed = {"at": _now(), "by": user, "judged_at": judged, "note": note}
    out = card_mod.save(lid, d, user, code=code, plan_ready=True,
                        as_of=last["as_of"], refreshed=refreshed)
    conn = db.connect()
    try:
        conn.execute("INSERT INTO card_refresh_log(code, at, by, changed, alert, note, judge) VALUES(?,?,?,1,?,?,?)",
                     (code, refreshed["at"], user, int(bool(alert)), note, jtxt))
        conn.commit()
    finally:
        conn.close()
    return {"changed": True, "versions": out["versions"], "as_of": out["as_of"],
            "events": len(d.get("events") or []), "plan_levels": len((d.get("plan") or {}).get("levels") or []),
            "ignored": out["ignored"]}


# ==================== 카드 다시 볼 종목 (2026-12-26) ====================

def _judged(conn, code: str):
    """지금 카드의 판단 시각(판단 판 저장 시각 — 주간 갱신 판이면 judged_at)과 기준일. 카드 없으면 None."""
    from .study import stock_ledger
    lg = stock_ledger(conn, code)
    c = conn.execute("SELECT data, as_of, saved_at FROM ledger_cards WHERE ledger_id=? ORDER BY id DESC LIMIT 1",
                     (lg["id"],)).fetchone() if lg else None
    if not c or not c["data"]:
        return None
    try:
        d = json.loads(c["data"]) or {}
    except ValueError:
        d = {}
    return {"at": (d.get("refreshed") or {}).get("judged_at") or c["saved_at"], "as_of": c["as_of"]}


def review_items(conn, code: str) -> dict | None:
    """한 종목의 '카드 다시 볼 것': 카드(판단 판)를 만든 뒤 쌓인 ① 주간 갱신 판단 대조(judge) · 예전 '판단 확인' 메모
    ② 매일 점검 재점검(호재·악재·한 줄). 카드를 새로 만들면(판단 판) 저절로 비워짐. 없으면 None."""
    j = _judged(conn, code)
    if not j:
        return None
    judge, notes = [], []
    for r in conn.execute("SELECT at, note, judge, alert FROM card_refresh_log WHERE code=? AND at>? ORDER BY at",
                          (code, j["at"] or "")):
        day = _kst_day(r["at"])
        rows = json.loads(r["judge"]) if r["judge"] else []
        for x in rows:
            judge = [y for y in judge if not (y["part"] == x["part"] and y["name"] == x["name"])]   # 같은 칸은 최근 것만
            judge.append({**x, "tone": judge_tone(x), "seen": day})
        if not rows and r["alert"]:
            notes.append({"date": day, "text": r["note"] or ""})
    asof = (j["as_of"] or "").replace("-", "")
    reviews = []
    for r in conn.execute("SELECT base_date, summary, data FROM daily_checks WHERE code=? AND verdict='review' AND base_date>? "
                          "ORDER BY base_date", (code, asof)):
        try:
            ef = (json.loads(r["data"]) or {}).get("review_effect")
        except ValueError:
            ef = None
        reviews.append({"date": f"{r['base_date'][:4]}-{r['base_date'][4:6]}-{r['base_date'][6:]}", "effect": ef,
                        "text": r["summary"] or ""})
    if not (judge or notes or reviews):
        return None
    return {"card_as_of": j["as_of"], "judged_at": j["at"], "judge": judge, "notes": notes, "reviews": reviews,
            "count": len(judge) + len(notes) + len(reviews)}


def _kst_day(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).astimezone(KST).date().isoformat()
    except ValueError:
        return iso[:10]


def review_list(conn) -> list[dict]:
    """초관심·관심 종목 중 '카드 다시 볼 것'이 있는 종목 — 주간 판 맨 위·아침 판·텔레그램. 판단 대조가 많은 순."""
    rows = conn.execute("SELECT t.code, t.tier, s.name FROM stock_tier t JOIN stocks s ON s.code=t.code "
                        "WHERE t.tier IN ('focus','wait')").fetchall()
    out = []
    for r in rows:
        it = review_items(conn, r["code"])
        if it:
            out.append({"code": r["code"], "name": r["name"], "tier": r["tier"], **it})
    out.sort(key=lambda x: (-len(x["judge"]), -x["count"], x["tier"] != "focus", x["name"]))
    return out


def review_state(conn) -> dict:
    """/api/card-review: {items: review_list, started(판단 대조를 한 번이라도 했나), last(마지막 주간 갱신), cards(최근 7일 갱신한 카드 수)}."""
    r = conn.execute("SELECT MAX(at) a, COUNT(*) n FROM card_refresh_log WHERE at>=?", (JUDGE_SINCE,)).fetchone()
    cut = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    n7 = conn.execute("SELECT COUNT(DISTINCT code) n FROM card_refresh_log WHERE at>=?", (cut,)).fetchone()["n"]
    return {"items": review_list(conn), "started": bool(r["n"]), "last": r["a"], "cards": n7}
