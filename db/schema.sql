-- TRP Labs DB 스키마 (SQLite, WAL 모드)
-- 원칙: 한 번 계산/저장한 데이터는 삭제하지 않고 신규분만 추가한다.

PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS stocks (
    code          TEXT PRIMARY KEY,      -- 종목코드 (6자리)
    name          TEXT NOT NULL,
    market        TEXT NOT NULL,         -- KOSPI / KOSDAQ
    type          TEXT,                  -- 거래소/코스닥/ETF/리츠 (marketName)
    sector        TEXT,                  -- 업종 (upName)
    size_class    TEXT,                  -- 대형주/중형주/소형주 (upSizeName)
    listed_shares INTEGER,               -- 상장주식수 (listCount)
    listing_date  TEXT,                  -- 상장일 (regDay, YYYYMMDD)
    is_suspended  INTEGER DEFAULT 0,     -- 거래정지 여부 (1=정지 → 수집 제외)
    is_managed    INTEGER DEFAULT 0,     -- 관리종목 여부
    state         TEXT,                  -- 원본 state 문자열
    updated_at    TEXT NOT NULL          -- ISO8601
);
CREATE INDEX IF NOT EXISTS idx_stocks_name ON stocks(name);

-- 주식 기본정보 (PER/PBR/시총/외국인소진율 등, 매일 스냅샷 누적)
CREATE TABLE IF NOT EXISTS stock_info (
    code            TEXT NOT NULL,
    date            TEXT NOT NULL,       -- 스냅샷 날짜 YYYYMMDD
    per             REAL,
    pbr             REAL,
    eps             REAL,
    bps             REAL,
    roe             REAL,
    market_cap      INTEGER,             -- 시가총액 (억원)
    listed_shares   INTEGER,             -- 상장주식수 (천주)
    float_shares    INTEGER,             -- 유통주식수 (천주, dstr_stk)
    float_rate      REAL,                -- 유통비율(%) (dstr_rt)
    for_exhaust_rt  REAL,                -- 외국인소진율(%)
    high250         INTEGER,             -- 250일 최고가
    low250          INTEGER,             -- 250일 최저가
    face_value      INTEGER,             -- 액면가
    sales           INTEGER,             -- 매출액
    op_profit       INTEGER,             -- 영업이익
    net_profit      INTEGER,             -- 당기순이익
    PRIMARY KEY (code, date)
);


CREATE TABLE IF NOT EXISTS daily_bars (
    code        TEXT NOT NULL,
    date        TEXT NOT NULL,           -- YYYYMMDD
    open        INTEGER NOT NULL,
    high        INTEGER NOT NULL,
    low         INTEGER NOT NULL,
    close       INTEGER NOT NULL,
    volume      INTEGER NOT NULL,
    trade_value INTEGER NOT NULL DEFAULT 0,  -- 거래대금
    -- 1=장 마감 후 확정된 봉, 0=장중 잠정치(다음 확정 패스가 덮어씀).
    -- 잠정 봉은 지표 계산에서 제외한다.
    is_final    INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (code, date)
);
-- 시장분석: 특정일 전종목 순위 조회용 (date 단독 인덱스)
CREATE INDEX IF NOT EXISTS idx_daily_bars_date ON daily_bars(date);
-- is_final 인덱스는 db.py 에서 컬럼 보강 후 생성한다
-- (구버전 DB는 executescript 시점에 아직 컬럼이 없다)

-- 주봉(tf='W')·월봉(tf='M'). 일봉을 묶어 계산(collector/period.py), 키움 호출 없음.
-- date = 그 주(월)의 첫 거래일. 거래량·거래대금 = 합계.
CREATE TABLE IF NOT EXISTS period_bars (
    code        TEXT NOT NULL,
    tf          TEXT NOT NULL,           -- W / M
    date        TEXT NOT NULL,           -- YYYYMMDD
    open        INTEGER NOT NULL,
    high        INTEGER NOT NULL,
    low         INTEGER NOT NULL,
    close       INTEGER NOT NULL,
    volume      INTEGER NOT NULL,
    trade_value INTEGER NOT NULL DEFAULT 0,
    is_final    INTEGER NOT NULL DEFAULT 1,  -- 0 = 진행 중인 주(월)
    atr14       REAL,
    trend110    INTEGER,
    PRIMARY KEY (code, tf, date)
);

-- 거래일 캘린더. '오늘 봉이 없다'와 '그날은 휴장이었다'를 구분하기 위해 필요.
-- 항상 거래되는 기준종목(삼성전자)의 일봉 날짜를 그대로 적재한다.
CREATE TABLE IF NOT EXISTS trading_days (
    date TEXT PRIMARY KEY               -- YYYYMMDD
);

CREATE TABLE IF NOT EXISTS minute_bars (
    code        TEXT NOT NULL,
    dt          TEXT NOT NULL,           -- YYYYMMDDHHMM
    open        INTEGER NOT NULL,
    high        INTEGER NOT NULL,
    low         INTEGER NOT NULL,
    close       INTEGER NOT NULL,
    volume      INTEGER NOT NULL,
    trade_value INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (code, dt)
);

-- 파생 지표: 계산 결과를 저장하고 신규 봉만 증분 계산
CREATE TABLE IF NOT EXISTS indicators_daily (
    code     TEXT NOT NULL,
    date     TEXT NOT NULL,
    atr14    REAL,
    trend110 INTEGER,                    -- 1=상승추세, -1=하락추세, NULL=미계산(데이터 부족)
    PRIMARY KEY (code, date)
);

CREATE TABLE IF NOT EXISTS indicators_minute (
    code     TEXT NOT NULL,
    dt       TEXT NOT NULL,
    atr14    REAL,
    trend110 INTEGER,
    PRIMARY KEY (code, dt)
);

-- 키움 조건검색식
CREATE TABLE IF NOT EXISTS conditions (
    cond_id  TEXT PRIMARY KEY,           -- 키움 조건검색식 일련번호
    name     TEXT NOT NULL,
    enabled  INTEGER NOT NULL DEFAULT 0, -- 관리자 화면 체크 여부
    sort_no  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS condition_results (
    cond_id  TEXT NOT NULL,
    code     TEXT NOT NULL,
    in_out   TEXT NOT NULL,              -- I=편입, O=이탈
    ts       TEXT NOT NULL,              -- ISO8601
    PRIMARY KEY (cond_id, code, ts)
);

-- '터틀' 조건검색식 목록 (backend/collector/turtle.py, 장중 09~20시 1분마다 trp-turtle.timer).
-- 날짜·종목당 한 줄 = 그 날 조건 안에 있는 종목(빠지면 삭제), 지난 날은 20:00 기준. MCP get_turtle_captures 가 읽는다.
CREATE TABLE IF NOT EXISTS turtle_captures (
    date            TEXT NOT NULL,       -- YYYYMMDD (KST)
    code            TEXT NOT NULL,
    name            TEXT,
    captured_at     TEXT NOT NULL,       -- ISO8601 KST, 스냅숏 받은 시각 (1분 간격)
    price           INTEGER,             -- 포착 가격(원, 조건검색 결과 현재가)
    trade_value     INTEGER,             -- 거래대금(원, 당일 누적, ka10095)
    program_net_qty INTEGER,             -- 프로그램 순매수(주, 당일 누적, ka90008)
    market_cap      INTEGER,             -- 시가총액(원, ka10095)
    change_rate     REAL,                -- 상승률(%, ka10095 flu_rt, 마지막 갱신 때)
    program_net_amt INTEGER,             -- 프로그램 순매수 금액(원, 당일 누적, ka90008)
    PRIMARY KEY (date, code)
);
-- 섹터(stock_class.sector)별 오늘 평균 등락률 (turtle.py 5분마다·20시 확정). 지난 날 연속 상승일은 daily_bars 로 계산.
CREATE TABLE IF NOT EXISTS turtle_sector_live (
    date       TEXT NOT NULL,
    sector     TEXT NOT NULL,
    avg_change REAL,                     -- %, 분류된 종목 등락률 단순 평균(±30% 자름)
    n          INTEGER,
    updated_at TEXT,
    PRIMARY KEY (date, sector)
);
-- 터틀 분석: 섹터별 '오늘 왜 올랐나' (claude.ai 가 MCP save_turtle_reason 으로 씀)
CREATE TABLE IF NOT EXISTS turtle_reasons (
    date       TEXT NOT NULL,
    sector     TEXT NOT NULL,
    reason     TEXT NOT NULL,
    written_at TEXT NOT NULL,
    written_by TEXT,
    PRIMARY KEY (date, sector)
);

-- 공매도 추이 (ka10014, 일별). ovr_shrts_qty(조회기간 누적합)는 조회 시작일에 따라 값이
-- 달라져 저장하지 않는다 — 기간 누적은 화면에서 short_qty 로 계산한다.
CREATE TABLE IF NOT EXISTS short_selling (
    code        TEXT NOT NULL,
    date        TEXT NOT NULL,           -- YYYYMMDD
    close       INTEGER,                 -- close_pric
    change_rate REAL,                    -- flu_rt (%)
    volume      INTEGER,                 -- trde_qty 거래량
    short_qty   INTEGER,                 -- shrts_qty 공매도량
    short_weight REAL,                   -- trde_wght 거래 대비 공매도 비중(%)
    short_value INTEGER,                 -- shrts_trde_prica 공매도 거래대금(원, 응답은 천원 → ×1000)
    short_avg   INTEGER,                 -- shrts_avg_pric 공매도 평균가
    is_final    INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (code, date)
);
CREATE INDEX IF NOT EXISTS idx_short_selling_date ON short_selling(date);
-- 공매도 조회 확인일 (2026-12-26): 키움 ka10014 는 공매도가 있었던 날만 돌려줘서, 공매도 0 인 종목은 줄이 없다.
-- 조회에 성공하면 그때의 확정 최신일(final_through)을 남겨 → 같은 날 다시 조회하지 않고, 설정 누락 점검에서도 뺀다.
CREATE TABLE IF NOT EXISTS short_checked (
    code    TEXT PRIMARY KEY,
    through TEXT NOT NULL              -- YYYYMMDD, 이 날까지 조회해 봄 (줄이 없으면 그날 공매도 없음)
);

-- 투자자별 매매동향 (일별 순매수, ka10059 필드 그대로)
CREATE TABLE IF NOT EXISTS investor_flows (
    code        TEXT NOT NULL,
    date        TEXT NOT NULL,
    close       INTEGER,                 -- cur_prc
    change_rate REAL,                    -- flu_rt
    volume      INTEGER,                 -- acc_trde_qty
    trade_value INTEGER,                 -- acc_trde_prica
    individual  INTEGER,                 -- ind_invsr 개인
    foreign_    INTEGER,                 -- frgnr_invsr 외국인
    institution INTEGER,                 -- orgn 기관계
    fin_invest  INTEGER,                 -- fnnc_invt 금융투자
    insurance   INTEGER,                 -- insrnc 보험
    trust       INTEGER,                 -- invtrt 투신
    etc_fin     INTEGER,                 -- etc_fnnc 기타금융
    bank        INTEGER,                 -- bank 은행
    pension     INTEGER,                 -- penfnd_etc 연기금등
    private_fund INTEGER,                -- samo_fund 사모펀드
    nation      INTEGER,                 -- natn 국가
    etc_corp    INTEGER,                 -- etc_corp 기타법인
    dom_foreign INTEGER,                 -- natfor 내외국인
    -- 1=마감 후 확정, 0=장중 잠정. 당일 순매수는 장중 내내 바뀐다.
    is_final    INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (code, date)
);
-- 시장분석: 특정일 투자자 순매수 순위 조회용
CREATE INDEX IF NOT EXISTS idx_investor_flows_date ON investor_flows(date);

-- 투자자별 매수·매도 금액 (ka10059 trde_tp=1 매수 / 2 매도, 단위 백만원, 매도는 양수로 저장).
-- 순매수(investor_flows)와 달리 '얼마나 사고 얼마나 팔았나' = 주체별 거래대금.
-- 주도섹터용이라 테마 관련 종목(확정 구성종목 + 키움 테마 종목)만 수집한다.
CREATE TABLE IF NOT EXISTS investor_gross (
    code        TEXT NOT NULL,
    date        TEXT NOT NULL,
    b_individual    INTEGER,
    b_foreign_      INTEGER,
    b_institution   INTEGER,
    b_fin_invest    INTEGER,
    b_insurance     INTEGER,
    b_trust         INTEGER,
    b_etc_fin       INTEGER,
    b_bank          INTEGER,
    b_pension       INTEGER,
    b_private_fund  INTEGER,
    b_nation        INTEGER,
    b_etc_corp      INTEGER,
    b_dom_foreign   INTEGER,
    s_individual    INTEGER,
    s_foreign_      INTEGER,
    s_institution   INTEGER,
    s_fin_invest    INTEGER,
    s_insurance     INTEGER,
    s_trust         INTEGER,
    s_etc_fin       INTEGER,
    s_bank          INTEGER,
    s_pension       INTEGER,
    s_private_fund  INTEGER,
    s_nation        INTEGER,
    s_etc_corp      INTEGER,
    s_dom_foreign   INTEGER,
    is_final    INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (code, date)
);
CREATE INDEX IF NOT EXISTS idx_investor_gross_date ON investor_gross(date);

-- 종목 요약 (네이버 기업개요, 온디맨드 수집 + 캐시)
CREATE TABLE IF NOT EXISTS stock_summaries (
    code       TEXT PRIMARY KEY,
    summary    TEXT,                     -- 요약 문단 (줄바꿈 구분)
    source     TEXT,                     -- 출처 URL
    updated_at TEXT                      -- ISO8601
);

-- 재무상태 (네이버 기업실적분석 표 JSON, 온디맨드 수집 + 캐시)
CREATE TABLE IF NOT EXISTS stock_financials (
    code       TEXT PRIMARY KEY,
    data       TEXT,                     -- 파싱 결과 JSON
    updated_at TEXT
);


-- 증권사 리포트 (navercomp.wisereport 「최근리포트」, 2026-11-22~)
-- 출처에 리포트 고유번호가 없어 (종목, 일자, 증권사, 제목) 으로 중복 판정한다.
CREATE TABLE IF NOT EXISTS reports (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    code         TEXT NOT NULL,
    date         TEXT NOT NULL,          -- YYYYMMDD (발행일, 시각 없음)
    broker       TEXT NOT NULL,          -- 제공처(증권사)
    title        TEXT NOT NULL,
    author       TEXT,                   -- 애널리스트 (여러 명이면 콤마)
    opinion      TEXT,                   -- 투자의견 (BUY/Hold 등, 없으면 NULL)
    target_price INTEGER,                -- 목표가 (없으면 NULL)
    summary      TEXT,                   -- 요약 (줄바꿈 구분)
    pages        TEXT,                   -- 분량 (예: 6P)
    created_at   TEXT NOT NULL,
    UNIQUE (code, date, broker, title)
);
CREATE INDEX IF NOT EXISTS idx_reports_code_date ON reports(code, date);

-- 종목별 리포트 마지막 수집 시각 (온디맨드 재수집 주기 판단용)
CREATE TABLE IF NOT EXISTS reports_fetched (
    code       TEXT PRIMARY KEY,
    fetched_at TEXT NOT NULL             -- UTC ISO
);

-- 종목코드 → DART 고유번호 (공시 매핑). corp_code NULL = 조회 실패(7일 후 재시도)
-- 종목 등급 (두 사람 공용): focus = 초관심(★, 매일 트래킹), wait = 관심(☆, 신호 뜨면 확인), check = 체크(○, 목록에서 주가만 — 점검·신호·수집 없음). 행 없음 = 없음.
-- (화면 이름은 2026-12-25 바뀜: 예전 관심 → 초관심, 대기 → 관심. 내부 값은 그대로)
-- 초관심·관심이 되면 리포트·컨센서스 매일 수집 토글을 켜고, 체크·없음이 되면 끈다(web/app.py set_stock_tier).
CREATE TABLE IF NOT EXISTS stock_tier (
    code   TEXT PRIMARY KEY,
    tier   TEXT NOT NULL CHECK (tier IN ('focus', 'wait', 'check')),
    set_by TEXT,
    set_at TEXT,                         -- ISO8601 UTC
    pos    INTEGER                       -- 관심종목 화면 묶음 안 순서 (사람이 끌어서 정함, NULL = 맨 뒤) (2026-12-25)
);
-- 관심종목 화면 묶음(첫 테마) 순서 (사람이 끌어서 정함, 두 사람 공용, 2026-12-25). 없는 묶음 = 맨 뒤
CREATE TABLE IF NOT EXISTS tier_groups (
    name TEXT PRIMARY KEY,
    pos  INTEGER NOT NULL
);

-- 컨센서스 (WiseReport c1050001 JSON, 키 불필요). freq A=연간 Q=분기, period=YYYYMM.
-- 빈 값은 기존 값을 덮어쓰지 않는다(분기 추정은 매출·영업이익만 오는 경우가 흔함).
CREATE TABLE IF NOT EXISTS consensus (
    code       TEXT NOT NULL,
    freq       TEXT NOT NULL,            -- A / Q
    period     TEXT NOT NULL,            -- YYYYMM
    is_est     INTEGER NOT NULL DEFAULT 0,  -- 1 = 추정(E), 0 = 실적(A)
    revenue    REAL,                     -- 매출액(억원)
    yoy        REAL,                     -- 매출 YoY(%)
    op         REAL,                     -- 영업이익(억원)
    np         REAL,                     -- 당기순이익(억원)
    eps        INTEGER,
    bps        INTEGER,
    per        REAL,
    pbr        REAL,
    roe        REAL,
    ev_ebitda  REAL,
    updated_at TEXT,
    PRIMARY KEY (code, freq, period)
);
-- 컨센서스 수집 대상 (재무상태 토글, 전체 공용) / 종목별 마지막 수집 시각
CREATE TABLE IF NOT EXISTS consensus_watch (
    code       TEXT PRIMARY KEY,
    enabled_by TEXT,
    enabled_at TEXT
);
CREATE TABLE IF NOT EXISTS consensus_fetched (
    code       TEXT PRIMARY KEY,
    fetched_at TEXT
);

-- 리포트 수집 대상 (종목상세 '매일 수집' 토글, 전체 사용자 공용). 여기 있는 종목만 배치가 받는다.
CREATE TABLE IF NOT EXISTS report_watch (
    code       TEXT PRIMARY KEY,
    enabled_by TEXT,                     -- 켠 사용자
    enabled_at TEXT                      -- ISO8601 UTC
);

CREATE TABLE IF NOT EXISTS dart_corp (
    code       TEXT PRIMARY KEY,
    corp_code  TEXT,
    checked_at TEXT NOT NULL             -- UTC ISO
);
CREATE INDEX IF NOT EXISTS idx_dart_corp_corp ON dart_corp(corp_code);

-- 공시 (DART 웹 공시검색 내부 주소 /dsab001/search.ax, 키 불필요, 2026-11-22~)
CREATE TABLE IF NOT EXISTS disclosures (
    rcept_no   TEXT PRIMARY KEY,         -- 접수번호 (원문: dart.fss.or.kr/dsaf001/main.do?rcpNo=)
    code       TEXT NOT NULL,            -- 대표 종목코드 (보통주·우선주가 같은 회사면 작은 코드)
    corp_code  TEXT,                     -- DART 고유번호
    rcept_dt   TEXT NOT NULL,            -- 접수일 YYYYMMDD
    title      TEXT NOT NULL,            -- report_nm
    submitter  TEXT,                     -- flr_nm (공시 제출인)
    rm         TEXT,                     -- 비고 (유=유가증권 공시, 코=코스닥, 정=정정, 공=공정위 등)
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_disclosures_code_dt ON disclosures(code, rcept_dt);
CREATE INDEX IF NOT EXISTS idx_disclosures_corp_dt ON disclosures(corp_code, rcept_dt);

-- 로그인 사용자 (관리자/유료회원/무료회원). pw는 pbkdf2 해시로 저장.
-- [2026-12-19 부터 안 씀 — 프롬프트는 코드 backend/prompts/<key>.md. 표는 되돌리기용으로 남김]
-- 프롬프트 (두 사람 공용, '프롬프트' 메뉴). 장부 생성 시작·끝은 claude.ai 가 MCP 로 받아 가고(study.py),
-- HTML 자료·카드는 장부 화면에서 채워 복사한다.
-- 본문의 {종목명} {종목코드} {날짜} 는 복사할 때 채운다(그 밖의 {이름} 은 직접 입력).
CREATE TABLE IF NOT EXISTS prompts (
    key        TEXT PRIMARY KEY,         -- study_start / study_finish (장부 생성 시작·끝) · html / card
    no         INTEGER NOT NULL,         -- 화면 순서
    kind       TEXT NOT NULL DEFAULT 'study', -- 묶음: study(장부 생성) / result(읽기) / card(카드 만들기·매일 점검) / profile(기업정보)
    title      TEXT NOT NULL,
    usage      TEXT,                     -- 언제 쓰나
    status     TEXT,                     -- 상태 (자유 입력: 작성 완료, 시험 전 …)
    body       TEXT NOT NULL DEFAULT '',
    updated_by TEXT,
    updated_at TEXT
);
-- 프롬프트 변수 (두 사람 공용). 본문의 {이름} 중 여기 등록된 것만 복사할 때 바뀐다.
-- source: login(로그인 아이디) | today(오늘 날짜, 복사 때 수정 가능) | stock_name | stock_code(종목 검색)
--         | ledger(장부 마크다운: 장부 화면에서 복사하면 그 장부, 종목으로 채우면 그 종목 장부)
--         | card(그 종목 장부의 최신 카드) | card_changes(카드 작성 이후 주가·수급·리포트·공시, 서버 계산)
--         | briefs(연결 종목 최근 30일 리포트·공시) | profile(그 종목 기업정보 섹션별 최신 판, MCP 에서 채움)
--         | price_pos(가격·수급 위치, card.price_position, MCP 에서 채움)
--         | ask(복사할 때 입력) | fixed(고정값 = value)
CREATE TABLE IF NOT EXISTS prompt_vars (
    name   TEXT PRIMARY KEY,             -- 중괄호 없이: 이름 → 본문에서 {이름}
    source TEXT NOT NULL,
    value  TEXT,                         -- fixed 일 때 값
    sort   INTEGER NOT NULL DEFAULT 0
);
-- 저장할 때마다 바뀌기 전 내용을 남긴다 (되돌리기용)
CREATE TABLE IF NOT EXISTS prompt_versions (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    key      TEXT NOT NULL,
    body     TEXT NOT NULL,
    status   TEXT,
    saved_by TEXT,                       -- 그 내용을 저장했던 사람
    saved_at TEXT                        -- 그 내용이 저장됐던 시각
);
CREATE INDEX IF NOT EXISTS idx_prompt_versions_key ON prompt_versions(key, id);

-- 장부 (두 사람 공용, '장부' 메뉴). 장부 생성(스터디)으로만 만든다: claude.ai 에서 "장부 마감" → "저장"
-- (MCP save_ledger, backend/web/study.py). 종목 하나 = 장부 하나, raw 통째 교체, 이전 본문은 ledger_versions.
-- (예전 붙여넣기 형식 2 — ledger_items·ledger_numbers — 는 2026-12-09 삭제, db._ledger_study_only)
CREATE TABLE IF NOT EXISTS ledgers (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL,          -- 종목 (스터디는 종목만)
    target       TEXT NOT NULL,          -- 대상 = 정식 종목명
    authors      TEXT,                   -- 처음 만든 사람
    organized_at TEXT,                   -- 마지막 저장일 (YYYY-MM-DD, KST)
    raw          TEXT NOT NULL,          -- 장부 본문 전체 (마크다운, '## 장부' 로 시작)
    updated_by   TEXT,
    updated_at   TEXT,
    fmt          TEXT NOT NULL DEFAULT '3',   -- 형식 ('3' = 스터디. 예전 '2' 는 삭제됨)
    UNIQUE (kind, target)
);
-- 장부 ↔ 종목. 스터디 저장 때 그 종목이 자동 연결된다(화면에서 더 연결할 수도 있음).
CREATE TABLE IF NOT EXISTS ledger_stocks (
    ledger_id INTEGER NOT NULL,
    code      TEXT NOT NULL,
    PRIMARY KEY (ledger_id, code)
);
CREATE INDEX IF NOT EXISTS idx_ledger_stocks_code ON ledger_stocks(code);
-- 이전 판: 저장으로 바뀌기 전 본문 (화면에서 판 선택해 보기)
CREATE TABLE IF NOT EXISTS ledger_versions (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ledger_id INTEGER NOT NULL,
    raw       TEXT NOT NULL,
    saved_by  TEXT,
    saved_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_ledger_versions_ledger ON ledger_versions(ledger_id, id);
-- HTML 자료 (프롬프트 'HTML 자료' 결과를 붙여 넣어 저장). 저장할 때마다 한 줄 = 이전 판 보관, 최신 = 가장 큰 id.
-- 화면은 CSP sandbox 로 격리해서 보여 준다(붙여 넣은 HTML 의 스크립트가 세션·API 에 못 닿게).
CREATE TABLE IF NOT EXISTS ledger_html (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ledger_id INTEGER NOT NULL,
    html      TEXT NOT NULL,
    saved_by  TEXT,
    saved_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_ledger_html_ledger ON ledger_html(ledger_id, id);

-- 카드 (이 종목의 결론, backend/web/card.py). claude.ai → MCP card_start → "저장" → save_card.
-- 저장할 때마다 한 줄 추가 = 이전 판 보관, 최신 = 큰 id. data = 칸별 JSON(한 줄·핵심 동인·리스크·
-- 일정·가격 위치·매매 기준·장부 밖 점검·근거 대응), raw = 같은 내용 마크다운({카드} 변수용).
-- checks = 일정 날짜 모음 JSON [{date, key(정렬용 YYYY-MM-DD, 없으면 ''), what}].
-- 2026-12-10 이전 붙여넣기 카드는 data 가 NULL (화면은 raw 를 글로 보여 줌).
CREATE TABLE IF NOT EXISTS ledger_cards (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ledger_id INTEGER NOT NULL,
    raw       TEXT NOT NULL,
    as_of     TEXT,                     -- 기준일
    oneline   TEXT,                     -- 한 줄
    checks    TEXT,
    saved_by  TEXT,
    saved_at  TEXT,
    data      TEXT                      -- 칸별 JSON (db.py 가 예전 DB 에 보강)
);
CREATE INDEX IF NOT EXISTS idx_ledger_cards_ledger ON ledger_cards(ledger_id, id);

-- ◆ 알림 선 기록 (backend/web/touches.py, 2026-12-31): 매일 점검 저장 때 카드 알림 선에 닿은 것을 한 줄씩.
-- 채점(5·20거래일 뒤 지킴/깨짐·막음/돌파, 등락, 시장 대비)은 저장 안 하고 읽을 때 일봉으로 계산.
CREATE TABLE IF NOT EXISTS line_touches (
    code      TEXT NOT NULL,
    base_date TEXT NOT NULL,            -- 닿은 날 YYYYMMDD
    role      TEXT NOT NULL,            -- 위 2·위 1·아래 1·아래 2
    lo        REAL NOT NULL,
    hi        REAL NOT NULL,
    src       TEXT,                     -- ai·manual·auto (선을 누가 골랐나)
    dir       TEXT,                     -- 올라와·내려와·''
    close     REAL,                     -- 닿은 날 종가
    reason    TEXT,                     -- 선 이유 (카드)
    watch     TEXT,                     -- 닿으면 볼 것 (카드)
    answer    TEXT,                     -- 그날 점검 한 줄 (AI 가 볼 것에 먼저 답함)
    card_id   INTEGER,
    saved_at  TEXT NOT NULL,
    PRIMARY KEY (code, base_date, role)
);

-- 매일 점검 (backend/web/daily.py): 관심 종목의 그날 일을 카드와 맞춰 본 결과. claude.ai 예약 작업이
-- MCP daily_list → daily_start → save_daily 로 새벽에 쓴다. 종목·기준일당 한 줄(다시 저장하면 덮어씀).
-- verdict = none 특이 없음 / info 참고 / watch 주목 / hit 조건 발생 / review 카드 다시 보기.
CREATE TABLE IF NOT EXISTS daily_checks (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    code      TEXT NOT NULL,
    base_date TEXT NOT NULL,            -- 데이터 기준일 YYYYMMDD (마지막 확정 거래일)
    verdict   TEXT NOT NULL,
    summary   TEXT,                     -- 한 줄
    data      TEXT NOT NULL,            -- 칸별 JSON (무슨 일·뉴스·카드와 대조·매매 체크·자리·다음에 볼 것)
    raw       TEXT,                     -- 같은 내용의 마크다운
    card_id   INTEGER,                  -- 비교한 카드 판 (ledger_cards.id, 카드 없으면 NULL)
    reason    TEXT,                     -- 대상이 된 이유 (관심 / 신호: …)
    saved_by  TEXT,
    saved_at  TEXT,
    UNIQUE (code, base_date)
);
CREATE INDEX IF NOT EXISTS idx_daily_checks_date ON daily_checks(base_date);

-- 기업정보 (종목별 기본 정보, 섹션 7개: backend/web/profile.py SECTIONS).
-- 종목상세 '종목 요약' 카드의 섹션 버튼 → claude.ai(MCP)가 프롬프트 '기업정보 공통 + 섹션'으로 작성 → "저장".
-- 저장할 때마다 새 행 = 새 판. 최신 = (code, section)의 가장 큰 id.
CREATE TABLE IF NOT EXISTS stock_profiles (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    code       TEXT NOT NULL,
    section    TEXT NOT NULL,            -- overview / business / customers / industry / competition / results / outlook
    body       TEXT NOT NULL,            -- 마크다운
    created_by TEXT,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_stock_profiles_code ON stock_profiles(code, section, id);

CREATE TABLE IF NOT EXISTS users (
    username   TEXT PRIMARY KEY,
    pw_hash    TEXT NOT NULL,          -- pbkdf2$iterations$salthex$hashhex
    role       TEXT NOT NULL,          -- admin / paid / free
    google_sub TEXT,                   -- 향후 구글 연동용 (subject id)
    created_at TEXT
);

-- MCP 개인 토큰 (claude.ai 커넥터 주소 /mcp/<토큰>). 원문은 발급 때 한 번만 보여 주고 해시만 저장.
CREATE TABLE IF NOT EXISTS mcp_tokens (
    username     TEXT PRIMARY KEY,
    token_hash   TEXT NOT NULL UNIQUE,  -- sha256
    created_at   TEXT,
    last_used_at TEXT
);

-- 수집 상태/커서 (중단 후 재개, 토큰 캐시 등)
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- 수집 진행상황 (수집기별 phase/진척도, 상태 페이지용)
CREATE TABLE IF NOT EXISTS collect_progress (
    job        TEXT PRIMARY KEY,         -- master/daily/info/investor/foreign
    phase      TEXT,                     -- running/done/error/idle
    done       INTEGER DEFAULT 0,        -- 완료 종목 수
    total      INTEGER DEFAULT 0,
    cursor     TEXT,                     -- 마지막 처리 종목코드
    message    TEXT,                     -- 상태/오류 메시지
    updated_at TEXT
);

-- ============================================================
-- 주도섹터 (명세서 v1.5, backend/sector/). 2026-12-06
-- ============================================================
-- 키움 테마 일일 스냅숏 (ka90001 그룹 / ka90002 구성종목). 과거 조회가 안 되므로 매일 쌓는다.
CREATE TABLE IF NOT EXISTS sector_kw_groups (
    date      TEXT NOT NULL,           -- 스냅숏 날짜 YYYYMMDD
    grp_cd    TEXT NOT NULL,
    name      TEXT NOT NULL,
    stk_num   INTEGER,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (date, grp_cd)
);
CREATE TABLE IF NOT EXISTS sector_kw_members (
    date    TEXT NOT NULL,
    grp_cd  TEXT NOT NULL,
    code    TEXT NOT NULL,
    PRIMARY KEY (date, grp_cd, code)
);
-- 비교 지수 일봉 (KOSPI / KOSDAQ, 네이버)
CREATE TABLE IF NOT EXISTS sector_bench (
    code  TEXT NOT NULL,               -- KOSPI / KOSDAQ
    date  TEXT NOT NULL,
    open  REAL, high REAL, low REAL, close REAL NOT NULL,
    PRIMARY KEY (code, date)
);
-- 시장별 거래대금 합 (시장분석 지수 차트 아래 막대, collector/index.py — 우리 일봉(개별종목·확정)을 시장별로 더함.
-- ETF·ETN·리츠·스팩 제외, 상장폐지된 종목은 일봉을 지우므로 옛날 값은 조금 작음)
CREATE TABLE IF NOT EXISTS index_tv (
    code  TEXT NOT NULL,               -- KOSPI / KOSDAQ
    date  TEXT NOT NULL,
    tv    REAL NOT NULL,               -- 거래대금 합(원)
    n     INTEGER,                     -- 더한 종목 수
    PRIMARY KEY (code, date)
);
-- 시장 수급: 코스피·코스닥 전체 투자자별 순매수 (키움 ka10051 '종합' 줄, 단위 억원, collector/index_flow.py, 2026-12-20)
-- frgn = 외국인 + 내국인대우외국인 (네이버 '외국인'과 같은 값). 나머지는 ka10051 필드 그대로.
CREATE TABLE IF NOT EXISTS index_flows (
    code    TEXT NOT NULL,             -- KOSPI / KOSDAQ
    date    TEXT NOT NULL,
    ind     REAL,                      -- 개인
    frgn    REAL,                      -- 외국인(+내국인대우외국인)
    orgn    REAL,                      -- 기관계
    sc      REAL,                      -- 금융투자(증권)
    insrnc  REAL,                      -- 보험
    invtrt  REAL,                      -- 투신
    bank    REAL,                      -- 은행
    etc_fin REAL,                      -- 기타금융(종신금)
    pension REAL,                      -- 연기금(기금)
    samo    REAL,                      -- 사모펀드
    natn    REAL,                      -- 국가
    etc_corp REAL,                     -- 기타법인
    PRIMARY KEY (code, date)
);
-- 시장(2.2: KOSPI+KOSDAQ 보통주) 일별 합계: TVS 분모·시장 폭
CREATE TABLE IF NOT EXISTS sector_market (
    date        TEXT PRIMARY KEY,
    tv_total    REAL,                  -- 시장 전체 거래대금(원)
    n_up        INTEGER,
    n_down      INTEGER,
    above50     REAL                   -- MA50 위 종목 비율 (0~1)
);
-- 테마 목록 (사용자 확정 = 이 표에 있는 것)
CREATE TABLE IF NOT EXISTS sector_themes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT,
    keywords    TEXT,                  -- 쉼표 구분 (E3 추출 때 AI 에게 줄 사업 정의, 추후)
    kw_groups   TEXT NOT NULL DEFAULT '[]',  -- 매핑된 키움 테마그룹 코드 JSON
    etfs        TEXT NOT NULL DEFAULT '[]',  -- 매핑된 ETF 코드 JSON (E1, 소스 확인 후)
    created_by  TEXT, created_at TEXT, updated_by TEXT, updated_at TEXT
);
-- 테마 구성종목 (사용자 확정). cls = core / related / exclude
CREATE TABLE IF NOT EXISTS sector_members (
    theme_id       INTEGER NOT NULL,
    code           TEXT NOT NULL,
    cls            TEXT NOT NULL CHECK (cls IN ('core','related','exclude')),
    pinned         INTEGER NOT NULL DEFAULT 0,  -- 여러 테마에 걸릴 때 이 테마로 고정 (overrides pin)
    evidence       TEXT,                        -- 확정 시점 증거 JSON {E1,E2,E3,E4}
    effective_from TEXT,                        -- 승인 다음 거래일
    approved_by    TEXT, approved_at TEXT,
    PRIMARY KEY (theme_id, code)
);
-- 테마·구성 변경 기록 (누가 언제 무엇을)
CREATE TABLE IF NOT EXISTS sector_change_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    at      TEXT NOT NULL,
    actor   TEXT,
    action  TEXT NOT NULL,
    target  TEXT,
    detail  TEXT
);
-- 계산 결과: 테마별 하루 한 행 (엔진이 매번 다시 씀)
CREATE TABLE IF NOT EXISTS sector_daily (
    date      TEXT NOT NULL,
    theme_id  INTEGER NOT NULL,
    data      TEXT NOT NULL,           -- JSON (지수·지표·점수·상태·W/X/C)
    PRIMARY KEY (date, theme_id)
);
-- 시장 국면 D
CREATE TABLE IF NOT EXISTS sector_regime (
    date  TEXT PRIMARY KEY,
    data  TEXT NOT NULL                -- JSON {d1,d2,d3,cnt,on,...}
);
-- 보유 종목 (아이디별 수동 입력: 종목·매수가·매수일. 수량 없음)
CREATE TABLE IF NOT EXISTS sector_holdings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    username   TEXT NOT NULL,
    code       TEXT NOT NULL,
    buy_price  REAL NOT NULL,
    buy_date   TEXT NOT NULL,          -- YYYYMMDD
    created_at TEXT NOT NULL,
    updated_at TEXT,
    deleted    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sector_holdings_user ON sector_holdings(username);
-- 보유 종목 수정·삭제 로그
CREATE TABLE IF NOT EXISTS sector_holdings_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    holding_id  INTEGER NOT NULL,
    owner       TEXT NOT NULL,
    actor       TEXT NOT NULL,
    action      TEXT NOT NULL,         -- create / update / delete
    before      TEXT,
    after       TEXT,
    at          TEXT NOT NULL
);

-- 신호 설정 (backend/web/signals.py): 신호는 일봉으로 그때그때 계산, 여기엔 설정만.
-- key = 신호(stage1…) 또는 묶음(trend, 기준 숫자 params JSON). note = 두 사람이 쓰는 설명(칩에 마우스).
-- 줄이 없으면 코드의 기본값.
CREATE TABLE IF NOT EXISTS signal_settings (
    key         TEXT PRIMARY KEY,
    enabled     INTEGER NOT NULL DEFAULT 1,
    params      TEXT,
    note        TEXT,
    updated_by  TEXT,
    updated_at  TEXT
);

-- ============================================================
-- 종목 분류 (2026-12-16): 섹터 1 · 세부 업종 1 · 테마 최대 3(핵심·관련). AI 가 매달 분류(MCP class_list → save_class),
-- 재료 = 네이버 기업개요(stock_summaries) + 키움 업종(stocks.sector) + 키움 테마(sector_kw_members). backend/web/classify.py
-- stocks.sector(키움 업종)는 그대로 두고 따로 저장한다.
-- ============================================================
-- 네이버 기업개요 캐시 (종목상세 '종목 요약'이 온디맨드로 쓰던 표, 이제 cli overview-batch 가 전 종목 매달 채움)
CREATE TABLE IF NOT EXISTS stock_summaries (
    code       TEXT PRIMARY KEY,
    summary    TEXT,
    source     TEXT,
    updated_at TEXT
);
-- 이름 사전: kind = sector | industry(parent = 섹터 이름) | theme. status = active | off.
-- 섹터는 고정(사람만), 세부 업종·테마는 AI 가 분류하면서 스스로 추가·합침·뺌 (class_terms_log 에 기록, 승인 없음)
CREATE TABLE IF NOT EXISTS class_terms (
    kind        TEXT NOT NULL CHECK (kind IN ('sector','industry','theme')),
    name        TEXT NOT NULL,
    parent      TEXT,
    description TEXT,
    status      TEXT NOT NULL DEFAULT 'active',
    sort        INTEGER NOT NULL DEFAULT 0,
    sector_theme_id INTEGER,              -- 연결된 주도섹터 테마(sector_themes.id), 나중에
    proposed_by TEXT, proposed_note TEXT,  -- 추가한 쪽('ai:아이디'·'초안')과 이유
    updated_by  TEXT, updated_at TEXT,
    PRIMARY KEY (kind, name)
);
-- 종목 분류 (종목당 한 줄)
CREATE TABLE IF NOT EXISTS stock_class (
    code          TEXT PRIMARY KEY,
    sector        TEXT NOT NULL,
    industry      TEXT NOT NULL,
    reason        TEXT,                    -- 한 줄 근거
    src_hash      TEXT,                    -- 분류할 때 쓴 기업개요 지문 (바뀌면 다시 분류 대상)
    classified_at TEXT NOT NULL,
    classified_by TEXT,                    -- 'ai:<아이디>' 또는 사람 아이디
    manual        INTEGER NOT NULL DEFAULT 0    -- 1 = 사람이 고침 → 자동 분류가 덮어쓰지 않음
                                                --     (그 뒤 기업개요 지문이 바뀌면 화면에 '다시 보기' — 계산으로 판단)
);
-- 종목 테마 (종목당 최대 3줄). level = core(핵심) | related(관련). pct = 관련 매출 비중 대략(%), 모르면 NULL
CREATE TABLE IF NOT EXISTS stock_class_themes (
    code   TEXT NOT NULL,
    theme  TEXT NOT NULL,
    level  TEXT NOT NULL CHECK (level IN ('core','related')),
    pct    INTEGER,
    PRIMARY KEY (code, theme)
);
CREATE INDEX IF NOT EXISTS idx_stock_class_themes_theme ON stock_class_themes(theme);
-- 분류가 바뀐 기록 (바뀐 종목만)
CREATE TABLE IF NOT EXISTS stock_class_log (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    code   TEXT NOT NULL,
    at     TEXT NOT NULL,
    actor  TEXT,
    before TEXT,                           -- JSON {sector, industry, themes:[{theme,level}]}
    after  TEXT
);
CREATE INDEX IF NOT EXISTS idx_stock_class_log_code ON stock_class_log(code, at);
-- 이름 사전이 바뀐 기록 (AI 가 스스로 추가·이름 바꿈·합침·뺌 — 사람 승인 없음, 기록만 남김)
CREATE TABLE IF NOT EXISTS class_terms_log (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    at     TEXT NOT NULL,
    actor  TEXT,
    action TEXT NOT NULL,                  -- add | rename | merge | remove
    kind   TEXT NOT NULL,
    name   TEXT NOT NULL,
    target TEXT,                           -- rename·merge 의 새 이름
    note   TEXT                            -- 이유
);

-- 카드 주간 갱신 기록 (backend/web/refresh.py, 2026-12-19). 일정·계획만 다시 맞춘 때 한 줄.
-- changed=1 이면 카드 새 판도 생김, 0 이면 '바뀐 것 없음'만 기록. 최근 기록이 있으면 그 주 대상에서 빠진다.
CREATE TABLE IF NOT EXISTS card_refresh_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    code    TEXT NOT NULL,
    at      TEXT NOT NULL,                -- ISO UTC
    by      TEXT,
    changed INTEGER NOT NULL DEFAULT 0,
    alert   INTEGER NOT NULL DEFAULT 0,   -- 1 = 판단(투자포인트·리스크)을 흔들 일을 찾음 → 주간 판 '판단 확인'
    note    TEXT,
    judge   TEXT                          -- 판단 칸 대조 (2026-12-26) JSON [{part, name, change, why, date, source}] → '카드 다시 볼 종목'
);
CREATE INDEX IF NOT EXISTS idx_card_refresh_log_code ON card_refresh_log(code, at);

-- 종목상세 '가격대 후보'에서 차트에 그리려고 체크한 구간·후보 (backend/web/levels.py, 2026-12-19, 두 사람 공용).
-- 후보는 매일 다시 계산되므로 값으로 저장: zones = [{lo, hi}], cands = [{lo, hi, label, family}]. 화면이 오늘 후보와 겹치는 것을 다시 체크.
CREATE TABLE IF NOT EXISTS level_marks (
    code       TEXT PRIMARY KEY,
    zones      TEXT NOT NULL DEFAULT '[]',
    cands      TEXT NOT NULL DEFAULT '[]',
    updated_by TEXT,
    updated_at TEXT
);

-- 아침 시황 (backend/web/market_brief.py, 2026-12-20): claude.ai 예약 작업이 MCP save_market 으로 저장. 국장 기준일당 한 줄(다시 돌리면 덮어씀).
-- pred = 오늘(기준일 다음 거래일) 코스피 방향 예상 up·down·flat, conf = high·mid·low → 채점은 저장 안 하고 읽을 때 sector_bench 로 계산.
-- data = JSON {world{chips,text}, korea, facts(서버 계산 줄), judge{text,wrong_if,schedule}, mine[], outside[], watch}
CREATE TABLE IF NOT EXISTS market_briefs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    kind      TEXT NOT NULL DEFAULT 'morning',
    base_date TEXT NOT NULL,               -- 국장 기준일 YYYYMMDD (마감 점검 kind='close' 는 오늘 장 날짜, pred = 내일 시가 방향)
    pred      TEXT NOT NULL CHECK (pred IN ('up','down','flat')),
    conf      TEXT NOT NULL CHECK (conf IN ('high','mid','low')),
    summary   TEXT NOT NULL,
    data      TEXT NOT NULL,
    saved_at  TEXT NOT NULL,               -- ISO UTC
    saved_by  TEXT,
    UNIQUE (kind, base_date)
);
-- 마감 뒤 시장 저장 (2026-12-20, collector/market_snap.py — 마감 점검 재료). 지수 지금·시장 수급 지금까지·오른·내린 종목·
-- 업종·테마 평균 등락·관심·대기 종목 시세를 JSON 한 덩어리로. 일봉(daily_bars)은 건드리지 않음. kind = 'close'(15:50)
CREATE TABLE IF NOT EXISTS market_snaps (
    date  TEXT NOT NULL,                   -- YYYYMMDD (오늘 장)
    kind  TEXT NOT NULL DEFAULT 'close',
    at    TEXT NOT NULL,                   -- 저장 시각 ISO KST
    data  TEXT NOT NULL,
    PRIMARY KEY (date, kind)
);

-- 관심종목 목록 '내 묶음' (2026-12-27): 종목상세 분류 [고치기]에서 입력. 있으면 목록이 이 이름으로 묶음(없으면 첫 핵심 테마).
-- 분류(AI, stock_class)와 따로 — 등급을 빼도 남음. 두 사람 공용.
CREATE TABLE IF NOT EXISTS my_group (
    code   TEXT PRIMARY KEY,
    name   TEXT NOT NULL,
    set_by TEXT,
    set_at TEXT
);

-- 사건 백테스트 실행 기록 (2026-12-30, collector/event_backtest.py — cli backtest / backtest-show).
-- 한 줄 = 한 번 실행: summary = 사건마다 전체 통계·판정(JSON), 나눔까지 전체 결과는 path(DB 폴더 backtests/<id>.json)
CREATE TABLE IF NOT EXISTS backtest_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, made_at TEXT NOT NULL,
    data_from TEXT, data_to TEXT, codes INTEGER, seconds INTEGER,
    params TEXT, summary TEXT, path TEXT
);
