"""SQLite 연결 헬퍼. 수집기는 쓰기, 웹은 읽기 전용으로 사용한다."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import settings

SCHEMA_PATH = settings.ROOT_DIR / "db" / "schema.sql"


def connect(readonly: bool = False) -> sqlite3.Connection:
    settings.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if readonly:
        uri = f"file:{settings.DB_PATH.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10)
    else:
        conn = sqlite3.connect(settings.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


# 기존 DB(구버전 스키마)에 없을 수 있는 컬럼 → 있으면 추가
_STOCK_COLS = {
    "type": "TEXT", "sector": "TEXT", "size_class": "TEXT",
    "listed_shares": "INTEGER", "listing_date": "TEXT",
    "is_suspended": "INTEGER DEFAULT 0", "is_managed": "INTEGER DEFAULT 0",
    "state": "TEXT",
}
_INVESTOR_COLS = {
    "trade_value": "INTEGER", "nation": "INTEGER",
    "etc_corp": "INTEGER", "dom_foreign": "INTEGER",
    "is_final": "INTEGER NOT NULL DEFAULT 1",
}
_STOCK_INFO_COLS = {
    "float_shares": "INTEGER", "float_rate": "REAL",
    "is_final": "INTEGER NOT NULL DEFAULT 1",
}
_DAILY_BAR_COLS = {
    "is_final": "INTEGER NOT NULL DEFAULT 1",
}

# 장중 스냅샷(ka10095 현재가)이 종가로 저장돼 오염된 구간.
# is_final=0 으로 되돌려 다음 확정 패스가 ka10081 확정값으로 덮어쓰게 한다.
# (2026-07-20~24 확인: 종가·고저·거래량 불일치. 7/13 이전 표본은 일치)
_UNFINAL_FROM = "20260720"
_UNFINAL_MIGR_KEY = f"migr_unfinal_from_{_UNFINAL_FROM}"


def _add_missing_columns(conn, table: str, cols: dict) -> None:
    existing = {c["name"] for c in conn.execute(f"PRAGMA table_info({table})")}
    for name, decl in cols.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def _mark_polluted_unfinal(conn) -> None:
    """오염 구간을 미확정으로 되돌린다 (한 번만)."""
    if meta_get(conn, _UNFINAL_MIGR_KEY):
        return
    cur = conn.execute(
        "UPDATE daily_bars SET is_final=0 WHERE date>=?", (_UNFINAL_FROM,))
    # 잠정 봉으로 계산된 지표도 지운다 → 확정 후 재계산 대상
    conn.execute("DELETE FROM indicators_daily WHERE date>=?", (_UNFINAL_FROM,))
    # 마지막 확정일을 메타에 못박는다. 이게 없으면 매번
    # `MAX(date) WHERE is_final=1` 로 1,300만 행을 훑는다.
    prev = conn.execute("SELECT MAX(date) FROM daily_bars WHERE date<?",
                        (_UNFINAL_FROM,)).fetchone()[0]
    if prev:
        meta_set(conn, "daily_final_through", prev)
    meta_set(conn, _UNFINAL_MIGR_KEY, str(cur.rowcount))
    print(f"[migrate] {_UNFINAL_FROM} 이후 일봉 {cur.rowcount}행을 미확정으로 표시 "
          f"(확정 패스가 재수집), 해당 구간 지표 삭제")


def _ledger_study_only(conn) -> None:
    """장부 = 장부 생성(스터디)만 (2026-12-09, 한 번만). 예전 붙여넣기 형식(fmt≠'3') 장부와 그 카드·HTML·
    판·연결을 지우고, 질문 단위 테이블(ledger_items·ledger_numbers)을 없앤다 — 사용자 결정: 기존 데이터 삭제."""
    key = "migr_ledger_study_only"
    if meta_get(conn, key):
        return
    ids = [r[0] for r in conn.execute("SELECT id FROM ledgers WHERE fmt IS NULL OR fmt<>'3'")]
    for lid in ids:
        for t in ("ledger_stocks", "ledger_versions", "ledger_html", "ledger_cards"):
            conn.execute(f"DELETE FROM {t} WHERE ledger_id=?", (lid,))
        conn.execute("DELETE FROM ledgers WHERE id=?", (lid,))
    conn.execute("DROP TABLE IF EXISTS ledger_numbers")
    conn.execute("DROP TABLE IF EXISTS ledger_items")
    meta_set(conn, key, str(len(ids)))
    if ids:
        print(f"[migrate] 예전 형식 장부 {len(ids)}개 삭제 (장부 = 스터디만)")


def _prompts_study(conn) -> None:
    """프롬프트 = 장부 생성(시작·끝) + 읽기·카드(HTML 자료·카드). 2026-12 정리.

    kind = 프롬프트 화면의 묶음:
      study  = 장부 생성: 종목상세 [스터디] → claude.ai(MCP study_start = '시작'에 카드·장부를 채움)
               → 질문 → "장부 마감"(MCP study_finish = '끝') → "저장"(MCP save_ledger)
      result = 읽기: 장부 화면 [HTML 만들기] → MCP html_start
      card   = 카드: [카드 만들기] → MCP card_start(카드 만들기), 매일 점검(card_daily → claude.ai 예약 작업이
               MCP daily_list·daily_start·save_daily 로 새벽에 돌림, web/daily.py)
    예전 4개(새 장부 시작·끝, 갱신 시작·끝)는 지우고, 본문은 새 시작·끝의 이전 버전으로 옮겨 둔다.
    """
    import hashlib
    from .prompt_defaults import STUDY_START, STUDY_FINISH, DAILY_CHECK, OLD_DEFAULTS
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if not conn.execute("SELECT 1 FROM prompts WHERE key='update_start'").fetchone():
        conn.execute("UPDATE prompts SET key='update_start' WHERE key='merge'")
        conn.execute("UPDATE prompt_versions SET key='update_start' WHERE key='merge'")
    for no, key, kind, title, usage, body in (
            (1, "study_start", "study", "시작",
             "종목상세 [스터디] → claude.ai 가 MCP 로 받아 감 ({카드}·{카드이후변동}·{장부}는 그 종목 것)", STUDY_START),
            (2, "study_finish", "study", "끝",
             "대화 중 \"장부 마감\" → MCP 로 받아 감. 장부 전체를 다시 쓰고 \"저장\"하면 DB 에 새 판으로", STUDY_FINISH),
            (3, "html", "result", "HTML 자료", "장부가 만들어지거나 바뀌었을 때", ""),
            (4, "card", "card", "카드 만들기",
             "장부·종목상세 [카드 만들기] → claude.ai 가 MCP card_start 로 받아 감 → \"저장\"하면 save_card", ""),
            (5, "card_daily", "card", "매일 점검",
             "새벽 예약 작업(claude.ai)이 MCP daily_start 로 받아 감 — 관심 종목의 카드와 그날 데이터"
             "(주가·거래대금·수급·공매도·리포트·공시 + 웹 검색 뉴스)를 비교해 save_daily 로 저장", DAILY_CHECK)):
        conn.execute("INSERT OR IGNORE INTO prompts(key,no,kind,title,usage,status,body) "
                     "VALUES(?,?,?,?,?,?,?)", (key, no, kind, title, usage, "", body))
        # 번호·묶음·제목·용도는 화면에서 못 고치는 값이라 코드 기준으로 맞춘다 (본문·상태는 그대로)
        conn.execute("UPDATE prompts SET no=?, kind=?, title=?, usage=? WHERE key=?",
                     (no, kind, title, usage, key))
        # 본문이 손대지 않은 예전 기본값이면 새 기본값으로 (예전 본문은 버전으로 보관)
        cur = conn.execute("SELECT body, status, updated_by FROM prompts WHERE key=?", (key,)).fetchone()
        norm = (cur["body"] or "").replace("\r\n", "\n").strip()
        if body and not norm:      # 본문이 비어 있으면 기본값을 넣는다 (사람이 쓴 본문은 건드리지 않음)
            conn.execute("UPDATE prompts SET body=?, updated_by=?, updated_at=? WHERE key=?",
                         (body, "기본값", now, key))
            continue
        if body and norm and norm != body.strip() and \
                hashlib.sha256(norm.encode()).hexdigest()[:16] in OLD_DEFAULTS.get(key, ()):
            conn.execute("INSERT INTO prompt_versions(key,body,status,saved_by,saved_at) VALUES(?,?,?,?,?)",
                         (key, cur["body"], cur["status"], cur["updated_by"], now))
            conn.execute("UPDATE prompts SET body=?, updated_by=?, updated_at=? WHERE key=?",
                         (body, "기본값 갱신", now, key))
    # 기업정보 묶음 (공통 + 섹션 7개). 본문은 비워 두고 사람이 프롬프트 화면에서 쓴다.
    from .web.profile import prompt_rows
    for no, key, title, usage in prompt_rows():
        conn.execute("INSERT OR IGNORE INTO prompts(key,no,kind,title,usage,status,body) "
                     "VALUES(?,?,'profile',?,?,'','')", (key, no, title, usage))
        conn.execute("UPDATE prompts SET no=?, kind='profile', title=?, usage=? WHERE key=?",
                     (no, title, usage, key))
    # 예전 장부 프롬프트 4개 → 본문을 새 시작·끝의 이전 버전으로 남기고 삭제
    for old, new in (("start", "study_start"), ("update_start", "study_start"),
                     ("end", "study_finish"), ("update_end", "study_finish")):
        row = conn.execute("SELECT title, body, updated_by FROM prompts WHERE key=?", (old,)).fetchone()
        if row is None:
            continue
        conn.execute("UPDATE prompt_versions SET key=? WHERE key=?", (new, old))
        if (row["body"] or "").strip():
            conn.execute("INSERT INTO prompt_versions(key,body,status,saved_by,saved_at) VALUES(?,?,?,?,?)",
                         (new, f"[예전 '{row['title']}' 프롬프트]\n{row['body']}", "", row["updated_by"], now))
        conn.execute("DELETE FROM prompts WHERE key=?", (old,))
    # 변수: 기본 + 장부 생성용 카드·카드이후변동 (없을 때만)
    for sort, name, source in ((1, "이름", "login"), (2, "날짜", "today"),
                               (3, "종목명", "stock_name"), (4, "종목코드", "stock_code"),
                               (5, "장부", "ledger"), (6, "리포트공시목록", "briefs"),
                               (7, "카드", "card"), (8, "카드이후변동", "card_changes"),
                               (9, "기업정보", "profile"), (10, "가격위치", "price_pos"),
                               (11, "오늘데이터", "daily_data"), (12, "점검기록", "daily_history"),
                               (13, "가격후보", "levels")):
        conn.execute("INSERT OR IGNORE INTO prompt_vars(name,source,value,sort) VALUES(?,?,'',?)",
                     (name, source, sort))


def _class_terms_seed(conn) -> None:
    """종목 분류 이름 사전: 비어 있을 때만 초안(backend/class_defaults.py)을 넣는다. 이후는 화면에서 고친다."""
    if conn.execute("SELECT 1 FROM class_terms LIMIT 1").fetchone():
        return
    from .class_defaults import SECTORS, THEMES
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    n = 0
    for sname, sdesc, inds in SECTORS:
        n += 1
        conn.execute("INSERT INTO class_terms(kind,name,description,sort,updated_by,updated_at) VALUES('sector',?,?,?,?,?)",
                     (sname, sdesc, n, "초안", now))
        for i, ind in enumerate(inds, 1):
            conn.execute("INSERT OR IGNORE INTO class_terms(kind,name,parent,sort,updated_by,updated_at) "
                         "VALUES('industry',?,?,?,?,?)", (ind, sname, n * 100 + i, "초안", now))
    for i, (tname, tdesc) in enumerate(THEMES, 1):
        conn.execute("INSERT INTO class_terms(kind,name,description,sort,updated_by,updated_at) VALUES('theme',?,?,?,?,?)",
                     (tname, tdesc, i, "초안", now))


# 이미 사전이 있는 DB 에 나중에 넣는 테마 (이름이 없을 때만 — AI 가 뺀(off)·바꾼 이름은 건드리지 않음)
_CLASS_TERMS_ADD = [
    ("migr_class_terms_20261216", [
        ("전력반도체", "SiC·GaN 등 전력반도체와 그 소재·장비"),
        ("지배구조·상법개정", "경영권 분쟁·지배구조 개편·자사주 소각 의무화 대상"),
    ]),
]
# 사전 설명 바로잡기 (지금 설명이 예전 초안 그대로일 때만 — AI·사람이 고친 설명은 둠)
_CLASS_TERMS_DESC = [
    ("migr_class_terms_desc_20261216", [
        ("theme", "지배구조·상법개정", "지주사·상법 개정·자사주 소각 의무화 기대", "경영권 분쟁·지배구조 개편·자사주 소각 의무화 대상"),
        ("theme", "밸류업", "저PBR·주주환원 확대 기대", "자사주 소각·배당 확대 등 주주환원 발표"),
    ]),
]


def _class_terms_add(conn) -> None:
    """사전 초안에 나중에 더한 테마를 기존 DB 에도 한 번 넣는다(2026-12-16 사용자 결정). 기록은 class_terms_log."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for key, themes in _CLASS_TERMS_ADD:
        if meta_get(conn, key) or not conn.execute("SELECT 1 FROM class_terms LIMIT 1").fetchone():
            continue
        n = 0
        for name, desc in themes:
            if conn.execute("SELECT 1 FROM class_terms WHERE kind='theme' AND name=?", (name,)).fetchone():
                continue
            sort = conn.execute("SELECT COALESCE(MAX(sort),0)+1 FROM class_terms WHERE kind='theme'").fetchone()[0]
            conn.execute("INSERT INTO class_terms(kind,name,description,sort,proposed_by,proposed_note,updated_by,updated_at) "
                         "VALUES('theme',?,?,?,'초안','초안 보강',?,?)", (name, desc, sort, "초안", now))
            conn.execute("INSERT INTO class_terms_log(at,actor,action,kind,name,note) VALUES(?,?,?,?,?,?)",
                         (now, "초안", "add", "theme", name, "초안 보강"))
            n += 1
        # 'AI 소프트웨어' 설명이 추가 이유 글로 잘려 들어간 것 바로잡기 (설명이 그 글일 때만)
        conn.execute("UPDATE class_terms SET description=? WHERE kind='theme' AND name='AI 소프트웨어' "
                     "AND description LIKE '생성형 AI·AI 플랫폼·AI 에이전트 솔루션 회사들이%'",
                     ("생성형 AI·AI 플랫폼·AI 에이전트 솔루션",))
        meta_set(conn, key, str(n))
    for key, rows in _CLASS_TERMS_DESC:
        if meta_get(conn, key):
            continue
        n = 0
        for kind, name, old, new in rows:
            n += conn.execute("UPDATE class_terms SET description=?, updated_by='초안', updated_at=? "
                              "WHERE kind=? AND name=? AND description=?", (new, now, kind, name, old)).rowcount
        meta_set(conn, key, str(n))


def init_db() -> None:
    conn = connect()
    try:
        # 새 테이블은 CREATE IF NOT EXISTS 로 생성 (기존 테이블은 건드리지 않음)
        conn.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
        # 기존 테이블에 신규 컬럼 보강
        _add_missing_columns(conn, "stocks", _STOCK_COLS)
        _add_missing_columns(conn, "investor_flows", _INVESTOR_COLS)
        _add_missing_columns(conn, "stock_info", _STOCK_INFO_COLS)
        _add_missing_columns(conn, "prompts", {"kind": "TEXT NOT NULL DEFAULT 'chat'"})
        _add_missing_columns(conn, "daily_bars", _DAILY_BAR_COLS)
        # is_final 인덱스는 만들지 않는다. is_final=1 은 전체의 99%라서
        # SQLite 가 `code=? AND is_final=1` 조회에 이 인덱스를 골라
        # 1,300만 행을 스캔한다(측정: 종목당 수십 초). PK(code,date)가 정답.
        conn.execute("DROP INDEX IF EXISTS idx_daily_bars_final")
        # 안 쓰게 된 테이블 정리 (2026-11-28): 외국인 보유(ka10008, 화면·배치 없음),
        # 구 네이버 리서치 리포트 캐시(reports 테이블로 대체)
        _add_missing_columns(conn, "ledgers", {"fmt": "TEXT NOT NULL DEFAULT '2'"})
        _add_missing_columns(conn, "ledger_cards", {"data": "TEXT"})
        _prompts_study(conn)
        _ledger_study_only(conn)
        _class_terms_seed(conn)
        _class_terms_add(conn)
        conn.execute("DROP TABLE IF EXISTS foreign_holding")
        conn.execute("DROP TABLE IF EXISTS stock_reports")
        conn.commit()
        _mark_polluted_unfinal(conn)
        conn.commit()
    finally:
        conn.close()


def meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def progress_set(conn: sqlite3.Connection, job: str, *, phase: str | None = None,
                 done: int | None = None, total: int | None = None,
                 cursor: str | None = None, message: str | None = None) -> None:
    """수집 진행상황 갱신 (상태 페이지용). None인 필드는 기존값 유지."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT INTO collect_progress(job,phase,done,total,cursor,message,updated_at) "
        "VALUES(?,?,?,?,?,?,?) ON CONFLICT(job) DO UPDATE SET "
        "phase=COALESCE(?,phase), done=COALESCE(?,done), total=COALESCE(?,total), "
        "cursor=COALESCE(?,cursor), message=COALESCE(?,message), updated_at=? ",
        (job, phase, done or 0, total or 0, cursor, message, now,
         phase, done, total, cursor, message, now),
    )
    conn.commit()
