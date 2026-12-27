"""종목 분류 (2026-12-16): 섹터 1 · 세부 업종 1 · 테마 최대 3(핵심·관련) + 한 줄 근거.

흐름: 서버가 재료를 모은다(stock_summaries = 네이버 기업개요, cli overview-batch 매달) →
claude.ai(예약 작업 또는 대화)가 MCP class_list 로 40종목씩 재료를 받아 분류 → save_class 로 저장.
- 이름은 이름 사전(class_terms, status='active') 안에서만. 섹터(27개)는 고정, 세부 업종·테마는 AI 가 분류하면서 스스로 추가하고
  (save_class new_terms — 비슷한 이름이 있으면 서버가 거부), 다 돌면 class_review → class_terms_edit 로 합치기·이름 바꾸기·빼기까지 한다.
  사람 승인 없음, 바뀐 것은 class_terms_log 에 남는다(사용자 결정 2026-12-16: 사람이 매번 확인하기 힘듦).
- 사람이 고친 종목(manual=1)은 자동 분류가 덮어쓰지 않는다. 그 뒤 기업개요가 바뀌면 화면에 '다시 보기'(계산).
- 다시 분류 대상: 분류 없음 · 재료 지문이 바뀜 · 분류한 지 STALE_DAYS 지남.
  재료 지문(src_hash, 'v2' 로 시작) = 기업개요(숫자 뺀 글) + 키움 테마 이름들. 숫자만 바뀐 개요(종속회사 수·기준 연도)는
  다시 분류하지 않고, 키움 테마가 바뀌면 개요가 그대로여도 다시 본다(2026-12-16). 예전 지문(v2 아님 = 기업개요 원문만)은
  그 방식으로 비교해 판 바꿈만으로 전 종목이 다시 분류되지 않게 함 — 다음 저장 때 v2 로 바뀐다.
- 우선주는 따로 분류하지 않고 보통주 분류를 따른다(저장 안 함, 읽을 때 보통주 것을 보여 줌 — 2026-12-16 사용자 결정).
  짝 = 끝자리를 0으로 바꾼 코드가 있고(거래정지 아님) 우선주 이름이 보통주 이름으로 시작(collector/disclosures._common_code 와 같은 기준).
  짝이 없는 우선주(보통주 상장폐지·거래정지)만 따로 분류. 테마 구성 종목 등 목록에는 보통주만 들어간다.
- 여러 작업자가 나눠 돌릴 수 있게 class_list(part, parts) = 종목코드 글자 값 합 % parts == part(영문 섞인 신규 코드 때문, _part_of).
화면용 API: /api/class/terms, /api/class/stats, /api/stocks/{code}/class (GET·PUT = 사람이 고치기).
"""
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from .. import db
from ..class_defaults import MAX_THEMES

router = APIRouter()

STALE_DAYS = 180          # 기업개요가 그대로여도 이만큼 지나면 다시 분류
LIST_MAX = 50             # class_list 한 번에 최대
SUMMARY_CHARS = 700       # 재료로 주는 기업개요 길이
LEVELS = ("core", "related")

INSTRUCTION = (
    "종목마다 재료(name·kiwoom_sector·kiwoom_themes·summary)를 읽고 분류해 save_class 로 저장한다. 사람 확인 없이 바로 저장.\n"
    "- sector: terms.sectors 의 이름 하나(섹터는 고정, 추가 불가). industry: 그 섹터의 industries 중 하나.\n"
    "- themes: terms.themes 이름 중 최대 3개. level = core(이 이야기에 주가가 실제로 움직임, 주력 사업) | related(걸쳐 있음, 매출 일부).\n"
    "  pct = 그 테마 관련 매출 비중(%) 대략값 — summary 에 근거가 있을 때만, 모르면 빼라.\n"
    "  맞는 테마가 정말 없으면 빈 목록이어도 된다. 다만 아래 셋은 빠뜨리지 말고 꼭 따져 보라.\n"
    "  · 키움 테마: kiwoom_themes 중 사전 테마와 뜻이 같고 summary·알고 있는 사업과 맞으면 related 로 붙여라(주력이면 core).\n"
    "    키움 테마 이름이 넓거나 업종 이름일 뿐이면(예: 증권, 보험_손해보험) 붙이지 않는다.\n"
    "  · 지배구조·상법개정: 경영권 분쟁, 지배구조 개편(합병·분할·지주 전환), 자사주를 많이 들고 있어 소각 의무화에 직접 걸리는\n"
    "    종목에만 related 로 붙인다. 지주회사라는 것만으로는 붙이지 않는다(업종 '지주회사'가 이미 그 묶음). 지주가 아니어도 해당되면 붙인다.\n"
    "    지주회사는 대신 핵심 자회사가 움직이는 테마를 붙여라.\n"
    "  · 밸류업: 자사주 소각·배당 확대·밸류업 공시처럼 주주환원을 실제로 발표·실행한 종목에만 related 로 붙인다.\n"
    "    저PBR 이나 금융·지주라는 것만으로는 붙이지 않는다. 발표 사실을 모르면 붙이지 않는다.\n"
    "  테마는 '시장에서 여러 종목이 함께 움직이는 묶음'이다. 돈 버는 방식(기술수출)·한두 종목짜리 좁은 기술은 테마로 만들지 말고 reason 에 쓴다.\n"
    "- 사전에 맞는 세부 업종·테마가 없으면 같은 save_class 의 new_terms 에 {kind: theme|industry, name, parent(industry 면 섹터), why} 로 "
    "추가하고 그 종목에 바로 써도 된다. 먼저 terms 에 비슷한 것이 있는지 보고 있으면 그것을 써라(서버도 비슷한 이름은 거부하고 기존 이름을 알려 준다). "
    "이름은 짧게(최대 15자), 시장에서 쓰는 말로. 앞으로 다른 종목에도 붙을 만한 것만 만든다.\n"
    "- reason: 한 줄(최대 80자). 무엇을 팔아 돈을 버는지 + 테마 근거. 숫자 나열 금지.\n"
    "- 키움 업종은 참고만 (오래되거나 넓다). summary 가 없으면 이름·키움 정보·알고 있는 지식으로 하되 reason 끝에 '(개요 없음)'.\n"
    "- 지주회사는 sector=지주. 스팩·리츠는 오지 않는다.\n"
    "- current 가 있으면 지난 분류다. 사업이 그대로면 같은 이름을 유지해 흔들리지 않게 하라.\n"
    "- 받은 종목을 모두 저장한 뒤 class_list 를 다시 불러 remaining 이 0 이 될 때까지 반복한다. "
    "remaining_all 이 0 이 되면(나눠 돌릴 때는 마지막 작업자) class_review 를 불러 그 instruction 대로 사전을 정리한다."
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


HASH_V = "v2"


def _legacy_hash(summary: str | None) -> str | None:
    """v1 지문 = 기업개요 원문 (2026-12-16 이전 저장분 비교용)."""
    return hashlib.sha256(summary.strip().encode()).hexdigest()[:16] if summary and summary.strip() else None


def src_hash(summary: str | None, kw_themes=None) -> str | None:
    """재료 지문 v2 = 기업개요(숫자·공백 정리) + 키움 테마 이름(정렬). 둘 다 없으면 None."""
    text = re.sub(r"\s+", " ", re.sub(r"\d+", "", summary or "")).strip()
    kws = sorted({str(k).strip() for k in (kw_themes or []) if str(k).strip()})
    if not text and not kws:
        return None
    return HASH_V + hashlib.sha256((text + "\n" + "|".join(kws)).encode()).hexdigest()[:14]


def src_changed(stored: str | None, summary: str | None, kw_themes=None) -> bool:
    """저장된 지문과 지금 재료가 다른가. 예전(v1) 지문이면 v1 방식(기업개요 원문)으로 비교."""
    if stored and stored.startswith(HASH_V):
        return src_hash(summary, kw_themes) != stored
    h = _legacy_hash(summary)
    return bool(h and h != stored)


# ==================== 이름 사전 ====================

def terms(conn, all_status: bool = False) -> dict:
    rows = [dict(r) for r in conn.execute(
        "SELECT kind, name, parent, description, status, sort, sector_theme_id, proposed_by, proposed_note, "
        "updated_by, updated_at FROM class_terms ORDER BY kind, sort, name")]
    act = [r for r in rows if r["status"] == "active"]
    sectors = [{"name": r["name"], "description": r["description"],
                "industries": [i["name"] for i in act if i["kind"] == "industry" and i["parent"] == r["name"]]}
               for r in act if r["kind"] == "sector"]
    themes = [{"name": r["name"], "description": r["description"]} for r in act if r["kind"] == "theme"]
    out = {"sectors": sectors, "themes": themes}
    if all_status:
        out["rows"] = rows
    return out


def _valid(conn) -> tuple[dict, set]:
    t = terms(conn)
    return {s["name"]: set(s["industries"]) for s in t["sectors"]}, {x["name"] for x in t["themes"]}


def _norm(name: str) -> str:
    import re
    return re.sub(r"[\s·\-_/().,'\"]", "", name or "").lower()


def similar(conn, kind: str, name: str) -> str | None:
    """같은 종류에 비슷한 이름(공백·기호 빼고 같거나 한쪽이 다른 쪽을 포함)이 있으면 그 이름."""
    n = _norm(name)
    for r in conn.execute("SELECT name FROM class_terms WHERE kind=? AND status='active'", (kind,)):
        m = _norm(r["name"])
        if n == m or (len(n) >= 2 and len(m) >= 2 and (n in m or m in n)):
            return r["name"]
    return None


def _log_term(conn, actor, action, kind, name, target=None, note=None):
    conn.execute("INSERT INTO class_terms_log(at,actor,action,kind,name,target,note) VALUES(?,?,?,?,?,?,?)",
                 (_now(), actor, action, kind, name, target, (note or "")[:300] or None))


def add_term(conn, t: dict, actor: str) -> tuple[bool, str]:
    """세부 업종·테마 추가 (섹터는 고정). 비슷한 이름이 있으면 거부(force 면 통과)."""
    kind = str(t.get("kind") or "theme").strip()
    name = str(t.get("name") or "").strip()
    why = str(t.get("why") or "").strip()
    if kind not in ("theme", "industry"):
        return False, f"'{name}': 섹터는 추가할 수 없음 (theme·industry 만)"
    if not name or len(name) > 20:
        return False, f"'{name}': 이름은 1~20자"
    row = conn.execute("SELECT status FROM class_terms WHERE kind=? AND name=?", (kind, name)).fetchone()
    if row and row["status"] == "active":
        return True, f"'{name}' 은 이미 있음 — 그대로 씀"
    parent = None
    if kind == "industry":
        parent = str(t.get("parent") or "").strip()
        if not conn.execute("SELECT 1 FROM class_terms WHERE kind='sector' AND name=? AND status='active'", (parent,)).fetchone():
            return False, f"'{name}': parent 섹터 '{parent}' 가 사전에 없음"
    sim = similar(conn, kind, name)
    if sim and not t.get("force"):
        return False, f"'{name}': 비슷한 '{sim}' 이 이미 있음 — 그것을 쓰거나, 정말 다르면 force=true 와 why"
    if row:   # 예전에 뺀(off) 이름 되살리기
        conn.execute("UPDATE class_terms SET status='active', parent=?, proposed_by=?, proposed_note=?, updated_by=?, updated_at=? "
                     "WHERE kind=? AND name=?", (parent, actor, why, actor, _now(), kind, name))
    else:
        sort = conn.execute("SELECT COALESCE(MAX(sort),0)+1 FROM class_terms WHERE kind=?", (kind,)).fetchone()[0]
        conn.execute("INSERT INTO class_terms(kind,name,parent,description,status,sort,proposed_by,proposed_note,updated_by,updated_at) "
                     "VALUES(?,?,?,?,'active',?,?,?,?,?)", (kind, name, parent, why[:100] or None, sort, actor, why, actor, _now()))
    _log_term(conn, actor, "add", kind, name, parent, why)
    return True, f"'{name}' 추가"


def _merge_theme_rows(conn, src: str, dst: str):
    """테마 src 를 dst 로: 이미 dst 가 있는 종목은 높은 level(core) 쪽을 남기고 src 를 지운다."""
    for r in conn.execute("SELECT code, level, pct FROM stock_class_themes WHERE theme=?", (src,)).fetchall():
        d = conn.execute("SELECT level FROM stock_class_themes WHERE code=? AND theme=?", (r["code"], dst)).fetchone()
        if d:
            if r["level"] == "core" and d["level"] != "core":
                conn.execute("UPDATE stock_class_themes SET level='core' WHERE code=? AND theme=?", (r["code"], dst))
            conn.execute("DELETE FROM stock_class_themes WHERE code=? AND theme=?", (r["code"], src))
        else:
            conn.execute("UPDATE stock_class_themes SET theme=? WHERE code=? AND theme=?", (dst, r["code"], src))


def edit_terms(actions: list, user: str | None) -> dict:
    """사전 정리 (AI, 승인 없음): rename(이름 바꿈) · merge(합침, 붙은 종목도 옮김) · remove(테마 빼기, 붙은 종목에서도 뺌).
    섹터는 못 건드린다. 세부 업종 merge 는 다른 섹터 것으로도 되며 그 종목들의 섹터도 따라 바뀐다."""
    if not isinstance(actions, list) or not actions:
        raise ValueError("actions 는 목록")
    actor = f"ai:{user}" if user else "ai"
    conn = db.connect()
    done, errors = [], []
    try:
        for a in actions:
            act = str((a or {}).get("action") or "").strip()
            kind = str(a.get("kind") or "theme").strip()
            name = str(a.get("name") or "").strip()
            to = str(a.get("to") or "").strip()
            why = str(a.get("why") or "").strip()
            if kind not in ("theme", "industry"):
                errors.append(f"{name}: 섹터는 못 바꿈"); continue
            row = conn.execute("SELECT * FROM class_terms WHERE kind=? AND name=? AND status='active'", (kind, name)).fetchone()
            if not row:
                errors.append(f"{name}: 사전에 없음"); continue
            if act in ("rename", "merge"):
                if not to or len(to) > 20:
                    errors.append(f"{name}: to(새 이름) 1~20자"); continue
                dst = conn.execute("SELECT * FROM class_terms WHERE kind=? AND name=? AND status='active'", (kind, to)).fetchone()
                if act == "rename" and dst:
                    act = "merge"
                if act == "merge" and not dst:
                    errors.append(f"{name} → {to}: 합칠 대상이 사전에 없음 (이름만 바꾸려면 rename)"); continue
                if act == "rename":
                    conn.execute("DELETE FROM class_terms WHERE kind=? AND name=? AND status!='active'", (kind, to))
                    conn.execute("UPDATE class_terms SET name=?, updated_by=?, updated_at=? WHERE kind=? AND name=?",
                                 (to, actor, _now(), kind, name))
                    if kind == "theme":
                        conn.execute("UPDATE stock_class_themes SET theme=? WHERE theme=?", (to, name))
                    else:
                        conn.execute("UPDATE stock_class SET industry=? WHERE industry=?", (to, name))
                else:
                    if kind == "theme":
                        _merge_theme_rows(conn, name, to)
                    else:
                        conn.execute("UPDATE stock_class SET industry=?, sector=? WHERE industry=?", (to, dst["parent"], name))
                    conn.execute("UPDATE class_terms SET status='off', updated_by=?, updated_at=? WHERE kind=? AND name=?",
                                 (actor, _now(), kind, name))
                _log_term(conn, actor, act, kind, name, to, why)
                done.append(f"{act} {kind} {name} → {to}")
            elif act == "remove":
                if kind == "industry":
                    n = conn.execute("SELECT COUNT(*) FROM stock_class WHERE industry=?", (name,)).fetchone()[0]
                    if n:
                        errors.append(f"{name}: 붙은 종목 {n}개 — 세부 업종은 merge 로 옮긴 뒤에만 뺄 수 있음"); continue
                else:
                    conn.execute("DELETE FROM stock_class_themes WHERE theme=?", (name,))
                conn.execute("UPDATE class_terms SET status='off', updated_by=?, updated_at=? WHERE kind=? AND name=?",
                             (actor, _now(), kind, name))
                _log_term(conn, actor, "remove", kind, name, None, why)
                done.append(f"remove {kind} {name}")
            else:
                errors.append(f"{name}: action 은 rename·merge·remove")
        conn.commit()
    finally:
        conn.close()
    return {"done": done, "errors": errors}


REVIEW_SMALL = 3      # 이보다 적게 붙은 테마는 합치거나 뺄 후보
REVIEW_LARGE = 150    # 이보다 많이 붙은 테마는 너무 넓은지 볼 후보

REVIEW_INSTRUCTION = (
    "분류가 다 끝난 뒤 사전을 정리한다(사람 확인 없음). 원칙: 이름이 흩어지지 않게, 테마는 시장에서 함께 움직이는 묶음만.\n"
    "1. similar 쌍: 같은 뜻이면 merge(작은 쪽 → 큰 쪽). 다른 뜻이면 둔다.\n"
    "2. small(붙은 종목 3개 미만) 테마: 더 넓은 기존 테마로 merge 하거나, 앞으로도 묶음이 안 될 것이면 remove. "
    "단 대형 이슈라 소수 종목이라도 꼭 필요한 테마(예: 대장주 1~2개가 끄는 테마)는 둔다.\n"
    "3. large(150개 넘게 붙은) 테마: 너무 넓어 쓸모없으면 core 기준을 좁힐 것을 메모만(종목 재분류는 하지 않는다).\n"
    "4. 세부 업종: 붙은 종목이 0 이면 remove, 1~2 이면 가까운 업종으로 merge.\n"
    "class_terms_edit 로 한 번에 보내고, 마지막 요약에 바꾼 것을 적는다."
)


def review(conn) -> dict:
    """사전 정리 재료: 테마·세부 업종별 붙은 종목 수, 작은·큰 것, 비슷한 이름 쌍, 최근 추가."""
    th = {r["name"]: {"name": r["name"], "core": 0, "related": 0, "added_by": r["proposed_by"]}
          for r in conn.execute("SELECT name, proposed_by FROM class_terms WHERE kind='theme' AND status='active'")}
    for r in conn.execute("SELECT theme, SUM(level='core') c, SUM(level='related') rl FROM stock_class_themes GROUP BY theme"):
        if r["theme"] in th:
            th[r["theme"]].update(core=r["c"], related=r["rl"])
    ind = {r["name"]: {"name": r["name"], "sector": r["parent"], "n": 0}
           for r in conn.execute("SELECT name, parent FROM class_terms WHERE kind='industry' AND status='active'")}
    for r in conn.execute("SELECT industry, COUNT(*) n FROM stock_class GROUP BY industry"):
        if r["industry"] in ind:
            ind[r["industry"]]["n"] = r["n"]
    names = list(th)
    pairs = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            x, y = _norm(a), _norm(b)
            if x == y or (len(x) >= 2 and len(y) >= 2 and (x in y or y in x)):
                pairs.append([a, b])
    since = (datetime.now(timezone.utc) - timedelta(days=35)).isoformat()
    recent = [dict(r) for r in conn.execute(
        "SELECT at, action, kind, name, target, note FROM class_terms_log WHERE at>=? ORDER BY at", (since,))]
    tot = lambda t: t["core"] + t["related"]  # noqa: E731
    return {"themes": sorted(th.values(), key=lambda t: -tot(t)),
            "small": [t["name"] for t in th.values() if tot(t) < REVIEW_SMALL],
            "large": [t["name"] for t in th.values() if tot(t) > REVIEW_LARGE],
            "similar": pairs,
            "industries": sorted(ind.values(), key=lambda x: (x["sector"] or "", -x["n"])),
            "recent_changes": recent, "instruction": REVIEW_INSTRUCTION}


# ==================== 대상 ====================

def _kw_themes(conn) -> dict:
    """키움 테마 최신 스냅숏: code → [테마 이름]."""
    d = conn.execute("SELECT MAX(date) FROM sector_kw_groups").fetchone()[0]
    out: dict = {}
    if not d:
        return out
    for r in conn.execute("SELECT m.code, g.name FROM sector_kw_members m JOIN sector_kw_groups g "
                          "ON g.date=m.date AND g.grp_cd=m.grp_cd WHERE m.date=?", (d,)):
        out.setdefault(r["code"], []).append(r["name"])
    return out


def _kw_themes_of(conn, code: str) -> list:
    """한 종목의 키움 테마(최신 스냅숏)."""
    return [r[0] for r in conn.execute(
        "SELECT g.name FROM sector_kw_members m JOIN sector_kw_groups g ON g.date=m.date AND g.grp_cd=m.grp_cd "
        "WHERE m.code=? AND m.date=(SELECT MAX(date) FROM sector_kw_groups)", (code,))]


def _current(conn, code: str) -> dict | None:
    c = conn.execute("SELECT * FROM stock_class WHERE code=?", (code,)).fetchone()
    if not c:
        return None
    th = [dict(r) for r in conn.execute(
        "SELECT theme, level, pct FROM stock_class_themes WHERE code=? ORDER BY level, theme", (code,))]
    return {"sector": c["sector"], "industry": c["industry"], "themes": th, "reason": c["reason"],
            "classified_at": c["classified_at"], "classified_by": c["classified_by"], "manual": bool(c["manual"]),
            "src_hash": c["src_hash"]}


def pref_map(conn) -> dict:
    """우선주 코드 → 보통주 코드 (짝이 있는 것만)."""
    rows = conn.execute("SELECT code, name, COALESCE(is_suspended,0) AS susp FROM stocks").fetchall()
    by = {r["code"]: r for r in rows}
    out = {}
    for r in rows:
        c = r["code"]
        if c.endswith("0"):
            continue
        b = by.get(c[:-1] + "0")
        if b and not b["susp"] and (r["name"] or "").startswith(b["name"] or "\0"):
            out[c] = b["code"]
    return out


def common_of(conn, code: str) -> str | None:
    if code.endswith("0"):
        return None
    return pref_map(conn).get(code) if conn.execute(
        "SELECT 1 FROM stocks WHERE code=?", (code[:-1] + "0",)).fetchone() else None


def todo(conn) -> list[dict]:
    """다시 분류할 종목 (거래정지 제외, 사람이 고친 종목 제외). 기업개요 있는 종목 먼저."""
    stale = (datetime.now(timezone.utc) - timedelta(days=STALE_DAYS)).isoformat()
    prefs = pref_map(conn)
    kw = _kw_themes(conn)
    out = []
    for r in conn.execute(
            "SELECT s.code, s.name, s.market, s.sector AS kw_sector, ss.summary, "
            "c.src_hash, c.classified_at, c.manual FROM stocks s "
            "LEFT JOIN stock_summaries ss ON ss.code=s.code LEFT JOIN stock_class c ON c.code=s.code "
            "WHERE COALESCE(s.is_suspended,0)=0 ORDER BY s.code"):
        if r["manual"] or r["code"] in prefs:
            continue
        h = src_hash(r["summary"], kw.get(r["code"]))
        if r["classified_at"] is None:
            why = "new"
        elif src_changed(r["src_hash"], r["summary"], kw.get(r["code"])):
            why = "changed"
        elif r["classified_at"] < stale:
            why = "stale"
        else:
            continue
        out.append({**dict(r), "hash": h, "why": why})
    out.sort(key=lambda x: (x["summary"] is None, x["code"]))
    return out


def _part_of(code: str, parts: int) -> int:
    """작업자 나눔 번호. 신규 상장 코드는 영문이 섞임(예: 0001A0) → int() 대신 글자 합."""
    return sum(ord(ch) for ch in code) % parts


def class_list(conn, limit: int = 40, part: int = 0, parts: int = 1) -> dict:
    limit = max(1, min(LIST_MAX, int(limit or 40)))
    parts = max(1, int(parts or 1))
    part = int(part or 0) % parts
    all_todo = todo(conn)
    mine = [x for x in all_todo if _part_of(x["code"], parts) == part]
    kw = _kw_themes(conn)
    items = []
    for x in mine[:limit]:
        cur = _current(conn, x["code"])
        s = (x["summary"] or "").strip()
        items.append({"code": x["code"], "name": x["name"], "market": x["market"], "why": x["why"],
                      "kiwoom_sector": x["kw_sector"], "kiwoom_themes": kw.get(x["code"], [])[:12],
                      "summary": (s[:SUMMARY_CHARS] + ("…" if len(s) > SUMMARY_CHARS else "")) or None,
                      "current": {k: cur[k] for k in ("sector", "industry", "themes", "reason")} if cur else None})
    return {"remaining": len(mine), "remaining_all": len(all_todo), "returned": len(items),
            "max_themes": MAX_THEMES, "terms": terms(conn), "items": items, "instruction": INSTRUCTION}


# ==================== 저장 ====================

def _snapshot(conn, code: str) -> dict | None:
    c = _current(conn, code)
    return {"sector": c["sector"], "industry": c["industry"],
            "themes": [{"theme": t["theme"], "level": t["level"]} for t in c["themes"]]} if c else None


def _write(conn, code: str, sector: str, industry: str, themes: list, reason: str, h, actor: str, manual: bool):
    before = _snapshot(conn, code)
    now = _now()
    conn.execute(
        "INSERT INTO stock_class(code,sector,industry,reason,src_hash,classified_at,classified_by,manual) "
        "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET sector=excluded.sector, industry=excluded.industry, "
        "reason=excluded.reason, src_hash=excluded.src_hash, classified_at=excluded.classified_at, "
        "classified_by=excluded.classified_by, manual=excluded.manual",
        (code, sector, industry, reason, h, now, actor, 1 if manual else 0))
    conn.execute("DELETE FROM stock_class_themes WHERE code=?", (code,))
    for t in themes:
        conn.execute("INSERT INTO stock_class_themes(code,theme,level,pct) VALUES(?,?,?,?)",
                     (code, t["name"], t["level"], t.get("pct")))
    after = _snapshot(conn, code)
    if before != after:
        conn.execute("INSERT INTO stock_class_log(code,at,actor,before,after) VALUES(?,?,?,?,?)",
                     (code, now, actor, json.dumps(before, ensure_ascii=False) if before else None,
                      json.dumps(after, ensure_ascii=False)))
    return before != after


def reset_targets(conn, codes: list | None = None, since_kst: str | None = None,
                  include_manual: bool = False) -> list[dict]:
    """지울 분류 고르기. codes·since_kst(YYYY-MM-DD, 그날 0시 KST 이후 분류) 둘 다 없으면 전부."""
    q, p = ("SELECT c.code, s.name, c.classified_at, c.classified_by, c.manual FROM stock_class c "
            "LEFT JOIN stocks s ON s.code=c.code WHERE 1=1", [])
    if codes:
        q += f" AND c.code IN ({','.join('?' * len(codes))})"
        p += codes
    if since_kst:
        d = datetime.strptime(since_kst, "%Y-%m-%d").replace(tzinfo=timezone(timedelta(hours=9)))
        q += " AND c.classified_at >= ?"
        p.append(d.astimezone(timezone.utc).isoformat(timespec="seconds"))
    if not include_manual:
        q += " AND c.manual=0"
    return [dict(r) for r in conn.execute(q + " ORDER BY c.code", p)]


def reset_class(conn, codes: list, actor: str = "cli:class-reset") -> int:
    """분류 지우기 → 그 종목은 '분류 없음'이 되어 다음 class_list 에 다시 나온다. 이름 사전은 그대로.
    지운 내용은 stock_class_log(after=NULL)에 남긴다."""
    now, n = _now(), 0
    for code in codes:
        before = _snapshot(conn, code)
        if before is None:
            continue
        conn.execute("DELETE FROM stock_class_themes WHERE code=?", (code,))
        conn.execute("DELETE FROM stock_class WHERE code=?", (code,))
        conn.execute("INSERT INTO stock_class_log(code,at,actor,before,after) VALUES(?,?,?,?,NULL)",
                     (code, now, actor, json.dumps(before, ensure_ascii=False)))
        n += 1
    return n


# ---- 사람이 고친 분류 되돌리기 (2026-12-27, cli class-undo-manual) ----
# 직접 고친 종목(manual=1) → 마지막 AI 저장(stock_class_log actor 'ai…')의 after 로. 없으면 첫 사람 고침의 before.
# 관련 매출 비중(pct)은 기록에 없음 → 테마 이름이 같으면 지금 값 유지. 사람이 추가한 사전 이름(proposed_by 가 ai·초안 아님)은 쓰는 종목이 없으면 끔.
def _is_ai(actor: str | None) -> bool:
    return bool(actor) and (actor.startswith("ai") or actor.startswith("cli"))


def undo_manual_plan(conn, codes: list | None = None) -> list[dict]:
    q = "SELECT c.code, s.name FROM stock_class c LEFT JOIN stocks s ON s.code=c.code WHERE c.manual=1"
    rows = conn.execute(q + " ORDER BY c.code").fetchall()
    out = []
    for r in rows:
        if codes and r["code"] not in codes:
            continue
        logs = conn.execute("SELECT actor, before, after FROM stock_class_log WHERE code=? ORDER BY at, id", (r["code"],)).fetchall()
        target = None
        ai = [x for x in logs if _is_ai(x["actor"]) and x["after"]]
        if ai:
            target = json.loads(ai[-1]["after"])
        else:
            hum = [x for x in logs if not _is_ai(x["actor"])]
            if hum and hum[0]["before"]:
                target = json.loads(hum[0]["before"])
        out.append({"code": r["code"], "name": r["name"], "now": _snapshot(conn, r["code"]), "to": target})
    return out


def _unused_human_terms(conn) -> list[dict]:
    used_t = {x[0] for x in conn.execute("SELECT DISTINCT theme FROM stock_class_themes")}
    used_i = {x[0] for x in conn.execute("SELECT DISTINCT industry FROM stock_class")}
    out = []
    for t in conn.execute("SELECT kind, name, proposed_by FROM class_terms WHERE status='active' AND kind IN ('industry','theme')"):
        by = t["proposed_by"] or ""
        if not by or _is_ai(by) or by == "초안":
            continue
        if (t["kind"] == "theme" and t["name"] not in used_t) or (t["kind"] == "industry" and t["name"] not in used_i):
            out.append(dict(t))
    return out


def undo_manual(conn, plan: list[dict], actor: str = "cli:class-undo-manual") -> dict:
    now, n = _now(), 0
    for p in plan:
        to = p["to"]
        if not to:
            continue
        code = p["code"]
        pct = {r["theme"]: r["pct"] for r in conn.execute("SELECT theme, pct FROM stock_class_themes WHERE code=?", (code,))}
        before = _snapshot(conn, code)
        conn.execute("UPDATE stock_class SET sector=?, industry=?, manual=0, classified_at=?, classified_by=? WHERE code=?",
                     (to["sector"], to["industry"], now, actor, code))
        conn.execute("DELETE FROM stock_class_themes WHERE code=?", (code,))
        for t in to.get("themes") or []:
            conn.execute("INSERT INTO stock_class_themes(code,theme,level,pct) VALUES(?,?,?,?)",
                         (code, t["theme"], t["level"], pct.get(t["theme"])))
        conn.execute("INSERT INTO stock_class_log(code,at,actor,before,after) VALUES(?,?,?,?,?)",
                     (code, now, actor, json.dumps(before, ensure_ascii=False), json.dumps(_snapshot(conn, code), ensure_ascii=False)))
        n += 1
    off = []
    for t in _unused_human_terms(conn):
        conn.execute("UPDATE class_terms SET status='off', updated_by=?, updated_at=? WHERE kind=? AND name=?",
                     (actor, now, t["kind"], t["name"]))
        _log_term(conn, actor, "remove", t["kind"], t["name"], note="사람 고침 되돌리기 — 쓰는 종목 없음")
        off.append(t)
    conn.commit()
    return {"restored": n, "terms_off": off}


def _check_item(it: dict, sectors: dict, theme_names: set, need_reason: bool = True) -> tuple[dict | None, list]:
    errs = []
    sector, industry = str(it.get("sector") or "").strip(), str(it.get("industry") or "").strip()
    if sector not in sectors:
        errs.append(f"섹터 '{sector}' 는 사전에 없음")
    elif industry not in sectors[sector]:
        errs.append(f"세부 업종 '{industry}' 는 섹터 '{sector}' 아래에 없음 (필요하면 new_terms 로 추가)")
    themes, seen = [], set()
    for t in it.get("themes") or []:
        if isinstance(t, str):
            t = {"name": t, "level": "related"}
        name = str(t.get("name") or t.get("theme") or "").strip()
        level = str(t.get("level") or "related").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        if name not in theme_names:
            errs.append(f"테마 '{name}' 는 사전에 없음 (필요하면 new_themes 로 제안)")
            continue
        if level not in LEVELS:
            errs.append(f"테마 '{name}' level 은 core|related")
            continue
        pct = t.get("pct")
        pct = int(pct) if isinstance(pct, (int, float)) and 0 < pct <= 100 else None
        themes.append({"name": name, "level": level, "pct": pct})
    if len(themes) > MAX_THEMES:
        errs.append(f"테마는 최대 {MAX_THEMES}개")
    reason = str(it.get("reason") or "").strip()
    if not reason and need_reason:
        errs.append("reason(한 줄 근거) 없음")
    elif len(reason) > 120:
        errs.append(f"reason 이 너무 김 ({len(reason)}자, 최대 120)")
    if errs:
        return None, errs
    return {"sector": sector, "industry": industry, "themes": themes, "reason": reason}, []


def save_items(items: list, user: str | None, new_terms: list | None = None) -> dict:
    """AI 분류 저장 (여러 종목). new_terms(세부 업종·테마 추가)를 먼저 넣고, 종목마다 검사해 맞는 것만 저장.
    틀린 종목은 errors 로 돌려줌(그 종목만 다시 보내면 됨)."""
    if not isinstance(items, list) or not items:
        raise ValueError("items 는 종목 분류 목록")
    if len(items) > LIST_MAX:
        raise ValueError(f"한 번에 최대 {LIST_MAX}종목")
    actor = f"ai:{user}" if user else "ai"
    conn = db.connect()
    try:
        term_msgs = []
        for t in new_terms or []:
            if isinstance(t, dict):
                ok, msg = add_term(conn, t, actor)
                term_msgs.append(msg)
        sectors, theme_names = _valid(conn)
        kw_now = _kw_themes(conn)
        saved, changed, skipped, errors = [], 0, [], []
        for it in items:
            if not isinstance(it, dict):
                errors.append({"stock": str(it)[:20], "errors": ["형식 오류"]})
                continue
            code = str(it.get("code") or it.get("stock") or "").strip()
            row = conn.execute("SELECT s.code, s.name, ss.summary, c.manual FROM stocks s "
                               "LEFT JOIN stock_summaries ss ON ss.code=s.code LEFT JOIN stock_class c ON c.code=s.code "
                               "WHERE s.code=?", (code,)).fetchone()
            if not row:
                errors.append({"stock": code, "errors": ["종목 코드 없음"]})
                continue
            if (base := common_of(conn, code)):
                skipped.append(f"{row['name']}({code}) — 우선주라 보통주({base}) 분류를 따름, 저장 안 함")
                continue
            if row["manual"]:
                skipped.append(f"{row['name']}({code}) — 사람이 고친 종목이라 건너뜀")
                continue
            ok, errs = _check_item(it, sectors, theme_names)
            if errs:
                errors.append({"stock": f"{row['name']}({code})", "errors": errs})
                continue
            if _write(conn, code, ok["sector"], ok["industry"], ok["themes"], ok["reason"],
                      src_hash(row["summary"], kw_now.get(code)), actor, False):
                changed += 1
            saved.append(code)
        conn.commit()
        left = len(todo(conn))
    finally:
        conn.close()
    return {"saved": len(saved), "changed": changed, "skipped": skipped, "errors": errors,
            "terms": term_msgs, "remaining_all": left,
            "message": (f"{len(saved)}종목 저장(바뀐 것 {changed})" + (f", 오류 {len(errors)}종목 — errors 를 보고 그 종목만 고쳐 다시 저장"
                                                                if errors else "") + f". 남은 종목 {left}"
                        + (" — 다 끝났으면 class_review 로 사전 정리" if left == 0 else ""))}


# ==================== 화면 API ====================

# ---- 관심종목 '내 묶음' (2026-12-27, my_group 표) ----
MY_GROUP_MAX = 30


def my_group_info(conn, code: str) -> dict:
    """{name: 내가 정한 묶음 | None, auto: 안 정했을 때 쓰는 첫 핵심 테마, names: 고를 이름(내 묶음들 + 목록 묶음 순서)}."""
    r = conn.execute("SELECT name FROM my_group WHERE code=?", (code,)).fetchone()
    src = common_of(conn, code) or code
    th = conn.execute("SELECT theme FROM stock_class_themes WHERE code=? ORDER BY level='core' DESC, rowid LIMIT 1", (src,)).fetchone()
    names = [x[0] for x in conn.execute("SELECT name FROM tier_groups ORDER BY pos")]
    for x in conn.execute("SELECT DISTINCT name FROM my_group ORDER BY name"):
        if x[0] not in names:
            names.append(x[0])
    return {"name": r["name"] if r else None, "auto": th["theme"] if th else None, "names": names}


@router.put("/api/stocks/{code}/my-group")
def api_my_group_put(code: str, request: Request, body: dict = Body(...)):
    """내 묶음 저장. name 이 비면 지움(→ 첫 핵심 테마로 묶음). 분류(stock_class)는 안 건드림."""
    u = _user(request)
    name = str(body.get("name") or "").strip()[:MY_GROUP_MAX]
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM stocks WHERE code=?", (code,)).fetchone():
            raise HTTPException(404, "종목 없음")
        if name:
            conn.execute("INSERT INTO my_group(code,name,set_by,set_at) VALUES(?,?,?,?) ON CONFLICT(code) DO UPDATE SET "
                         "name=excluded.name, set_by=excluded.set_by, set_at=excluded.set_at", (code, name, u["username"], _now()))
        else:
            conn.execute("DELETE FROM my_group WHERE code=?", (code,))
        conn.commit()
        return my_group_info(conn, code)
    finally:
        conn.close()


def _user(request: Request) -> dict:
    from .app import _current_user
    u = _current_user(request)
    if not u:
        raise HTTPException(401, "login required")
    return u


@router.get("/api/class/terms")
def api_terms():
    conn = db.connect()
    try:
        return terms(conn, all_status=True)
    finally:
        conn.close()


@router.get("/api/class/stats")
def api_stats():
    conn = db.connect()
    try:
        prefs = pref_map(conn)
        total = conn.execute("SELECT COUNT(*) FROM stocks WHERE COALESCE(is_suspended,0)=0").fetchone()[0] - len(prefs)
        done = conn.execute("SELECT COUNT(*) FROM stock_class").fetchone()[0]
        manual = conn.execute("SELECT COUNT(*) FROM stock_class WHERE manual=1").fetchone()[0]
        summ = conn.execute("SELECT COUNT(*) FROM stock_summaries WHERE summary IS NOT NULL").fetchone()[0]
        last = conn.execute("SELECT MAX(classified_at) FROM stock_class").fetchone()[0]
        by_sector = [dict(r) for r in conn.execute(
            "SELECT sector, COUNT(*) AS n FROM stock_class GROUP BY sector ORDER BY n DESC")]
        by_theme = [dict(r) for r in conn.execute(
            "SELECT theme, SUM(level='core') AS core, SUM(level='related') AS related FROM stock_class_themes "
            "GROUP BY theme ORDER BY core DESC, related DESC")]
        return {"stocks": total, "preferred": len(prefs), "classified": done, "manual": manual, "summaries": summ, "todo": len(todo(conn)),
                "last": last, "by_sector": by_sector, "by_theme": by_theme}
    finally:
        conn.close()


@router.get("/api/class/tree")
def api_tree():
    """분류 둘러보기(주도섹터 '분류 둘러보기' 탭) 왼쪽 목록: 섹터 → 세부 업종 종목 수, 테마 핵심·관련 수.

    사전 순서(sort)를 따르고, 사전에 없거나 꺼진 이름이라도 종목이 붙어 있으면 뒤에 붙여 보여 준다.
    종목 수 = 보통주만(우선주는 보통주를 따라 저장 안 함)."""
    conn = db.connect()
    try:
        t = terms(conn)
        live = "JOIN stocks s ON s.code=c.code"
        ind_n = {(r["sector"], r["industry"]): r["n"] for r in conn.execute(
            f"SELECT c.sector, c.industry, COUNT(*) AS n FROM stock_class c {live} GROUP BY c.sector, c.industry")}
        th_n = {r["theme"]: (r["core"], r["related"]) for r in conn.execute(
            f"SELECT t.theme, SUM(t.level='core') AS core, SUM(t.level='related') AS related "
            f"FROM stock_class_themes t JOIN stocks s ON s.code=t.code GROUP BY t.theme")}
        sectors = []
        names = [s["name"] for s in t["sectors"]] + sorted({k[0] for k in ind_n} - {s["name"] for s in t["sectors"]})
        known = {s["name"]: s for s in t["sectors"]}
        for sn in names:
            inds_dict = (known.get(sn) or {}).get("industries", [])
            inds = list(inds_dict) + sorted({k[1] for k in ind_n if k[0] == sn} - set(inds_dict))
            items = [{"name": i, "n": ind_n.get((sn, i), 0)} for i in inds]
            sectors.append({"name": sn, "description": (known.get(sn) or {}).get("description"),
                            "n": sum(x["n"] for x in items), "industries": items})
        tdesc = {x["name"]: x["description"] for x in t["themes"]}
        tnames = [x["name"] for x in t["themes"]] + sorted(set(th_n) - set(tdesc))
        themes = [{"name": n, "description": tdesc.get(n), "core": (th_n.get(n) or (0, 0))[0] or 0,
                   "related": (th_n.get(n) or (0, 0))[1] or 0} for n in tnames]
        prefs = pref_map(conn)
        total = conn.execute("SELECT COUNT(*) FROM stocks WHERE COALESCE(is_suspended,0)=0").fetchone()[0] - len(prefs)
        done = conn.execute(f"SELECT COUNT(*) FROM stock_class c {live}").fetchone()[0]
        manual = conn.execute(f"SELECT COUNT(*) FROM stock_class c {live} WHERE c.manual=1").fetchone()[0]
        no_theme = conn.execute(
            f"SELECT COUNT(*) FROM stock_class c {live} WHERE NOT EXISTS "
            "(SELECT 1 FROM stock_class_themes t WHERE t.code=c.code)").fetchone()[0]
        last = conn.execute("SELECT MAX(classified_at) FROM stock_class").fetchone()[0]
        return {"sectors": sectors, "themes": themes,
                "stats": {"stocks": total, "classified": done, "manual": manual, "no_theme": no_theme, "last": last}}
    finally:
        conn.close()


@router.get("/api/class/group")
def api_group(kind: str, name: str, sector: str | None = None):
    """한 묶음(sector·industry·theme)의 종목 + 시세 요약(최근 21거래일 종가·등락률·시총).

    한 번에 한 묶음만 읽는다 — 종목마다 일봉 21줄(기본키로 바로 찾음)이라 수백 종목도 가볍다.
    industry 는 같은 이름이 다른 섹터에 있을 수 있어 sector 를 함께 받는다(없으면 이름만)."""
    if kind not in ("sector", "industry", "theme"):
        raise HTTPException(400, "kind = sector | industry | theme")
    conn = db.connect()
    try:
        base = ("SELECT c.code, c.sector, c.industry, c.reason, c.manual, c.classified_at, "
                "s.name, s.market, s.listed_shares FROM stock_class c JOIN stocks s ON s.code=c.code ")
        if kind == "sector":
            rows = conn.execute(base + "WHERE c.sector=?", (name,)).fetchall()
        elif kind == "industry":
            rows = conn.execute(base + "WHERE c.industry=?" + (" AND c.sector=?" if sector else ""),
                                (name, sector) if sector else (name,)).fetchall()
        else:
            rows = conn.execute(base + "WHERE c.code IN (SELECT code FROM stock_class_themes WHERE theme=?)",
                                (name,)).fetchall()
        out = []
        codes = [r["code"] for r in rows]
        themes: dict[str, list] = {}
        for i in range(0, len(codes), 500):
            part = codes[i:i + 500]
            for t in conn.execute(
                    f"SELECT code, theme, level, pct FROM stock_class_themes WHERE code IN ({','.join('?' * len(part))}) "
                    "ORDER BY level='related', theme", part):
                themes.setdefault(t["code"], []).append({"theme": t["theme"], "level": t["level"], "pct": t["pct"]})
        for r in rows:
            d = dict(r)
            b = conn.execute("SELECT date, close FROM daily_bars WHERE code=? ORDER BY date DESC LIMIT 21",
                             (r["code"],)).fetchall()
            pct = lambda n: (round((b[0]["close"] - b[n]["close"]) / b[n]["close"] * 100, 2)
                             if len(b) > n and b[n]["close"] else None)
            d["close"] = b[0]["close"] if b else None
            d["date"] = b[0]["date"] if b else None
            d["change_rate"], d["chg10"], d["chg20"] = pct(1), pct(10), pct(20)
            d["spark"] = [x["close"] for x in reversed(b)]
            d["mcap"] = d["close"] * d["listed_shares"] if d["close"] and d["listed_shares"] else None
            d.pop("listed_shares")
            d["themes"] = themes.get(r["code"], [])
            if kind == "theme":
                d["level"] = next((t["level"] for t in d["themes"] if t["theme"] == name), None)
            out.append(d)
        out.sort(key=lambda x: -(x["mcap"] or 0))
        desc = conn.execute("SELECT description FROM class_terms WHERE kind=? AND name=?", (kind, name)).fetchone()
        return {"kind": kind, "name": name, "sector": sector, "description": desc[0] if desc else None,
                "date": max((x["date"] for x in out if x["date"]), default=None), "stocks": out}
    finally:
        conn.close()


@router.get("/api/stocks/{code}/class")
def api_stock_class(code: str):
    conn = db.connect()
    try:
        base = common_of(conn, code)
        follows = None
        if base:
            follows = {"code": base, "name": conn.execute("SELECT name FROM stocks WHERE code=?", (base,)).fetchone()[0]}
            code_src = base
        else:
            code_src = code
        cur = _current(conn, code_src)
        mg = my_group_info(conn, code)
        if not cur:
            return {"code": code, "class": None, "follows": follows, "my_group": mg}
        s = conn.execute("SELECT summary FROM stock_summaries WHERE code=?", (code_src,)).fetchone()
        cur["recheck"] = bool(cur["manual"] and cur["src_hash"] and src_changed(
            cur["src_hash"], s["summary"] if s else None, _kw_themes_of(conn, code_src)))
        cur.pop("src_hash", None)
        return {"code": code, "class": cur, "follows": follows, "my_group": mg}
    finally:
        conn.close()


@router.put("/api/stocks/{code}/class")
def api_stock_class_put(code: str, request: Request, body: dict = Body(...)):
    """사람이 고치기 (manual=1 → 자동 분류가 덮어쓰지 않음). 종목상세 '분류' 줄 [고치기].
    body = {sector, industry, themes:[{name, level}], reason, new_terms:[{kind, name, parent, force}]}.
    목록에 없는 세부 업종·테마는 new_terms 로 같이 보내면 사전에 추가하고 바로 쓴다.
    비슷한 이름이 이미 있으면 409 {similar} → 화면이 '그래도 추가?'를 묻고 force 로 다시 보낸다.
    body.auto=true 면 사람 고침 표시만 풀어 다음 분류 때 자동으로 돌림."""
    u = _user(request)
    actor = u["username"]
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM stocks WHERE code=?", (code,)).fetchone():
            raise HTTPException(404, "종목 없음")
        code = common_of(conn, code) or code        # 우선주 → 보통주 분류를 고침
        if body.get("auto"):
            conn.execute("UPDATE stock_class SET manual=0, src_hash=NULL WHERE code=?", (code,))
            conn.commit()
            return {"saved": True, "manual": False}
        for t in body.get("new_terms") or []:
            if not isinstance(t, dict):
                continue
            kind, name = str(t.get("kind") or "theme"), str(t.get("name") or "").strip()
            if not t.get("force") and not conn.execute(
                    "SELECT 1 FROM class_terms WHERE kind=? AND name=? AND status='active'", (kind, name)).fetchone():
                sim = similar(conn, kind, name)
                if sim:
                    raise HTTPException(409, {"message": f"비슷한 '{sim}' 이(가) 이미 있습니다", "name": name,
                                              "kind": kind, "similar": sim})
            ok, msg = add_term(conn, {**t, "force": True, "why": t.get("why") or f"{actor} 직접 추가"}, actor)
            if not ok:
                raise HTTPException(400, msg)
        sectors, theme_names = _valid(conn)
        cur = _current(conn, code)
        if not str(body.get("reason") or "").strip():
            body = {**body, "reason": (cur or {}).get("reason") or ""}
        ok, errs = _check_item(body, sectors, theme_names, need_reason=False)
        if errs:
            raise HTTPException(400, " · ".join(errs))
        s = conn.execute("SELECT summary FROM stock_summaries WHERE code=?", (code,)).fetchone()
        _write(conn, code, ok["sector"], ok["industry"], ok["themes"], ok["reason"],
               src_hash(s["summary"] if s else None, _kw_themes_of(conn, code)), actor, True)
        conn.commit()
        return {"saved": True, "manual": True}
    finally:
        conn.close()
