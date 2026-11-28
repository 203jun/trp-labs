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

-- 외국인 보유/한도 (일별 이력)
CREATE TABLE IF NOT EXISTS foreign_holding (
    code           TEXT NOT NULL,
    date           TEXT NOT NULL,
    poss_qty       INTEGER,              -- 외국인 보유주식수
    weight         REAL,                 -- 보유비중(%)
    acquirable_qty INTEGER,              -- 취득가능주식수
    limit_qty      INTEGER,              -- 외국인 한도수량
    limit_exh_rt   REAL,                 -- 한도소진율(%)
    -- 1=마감 후 확정, 0=장중 잠정 (daily_bars.is_final 과 같은 규칙)
    is_final       INTEGER NOT NULL DEFAULT 1,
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

-- 증권사 리포트 상세 (목표가/의견/PDF — 리포트는 불변이라 영구 캐시)
CREATE TABLE IF NOT EXISTS stock_reports (
    research_id  INTEGER PRIMARY KEY,    -- 네이버 리서치 nid
    code         TEXT,
    target_price INTEGER,
    opinion      TEXT,
    pdf_url      TEXT,
    src          TEXT                    -- 'json' = 네이버 JSON API로 받은 상세
);

-- 증권사 리포트 (navercomp.wisereport 「최근리포트」, 2026-11-22~)
-- 출처에 리포트 고유번호가 없어 (종목, 일자, 증권사, 제목) 으로 중복 판정한다.
-- (위 stock_reports 는 구 네이버 리서치 상세 캐시 — 더 이상 쓰지 않음)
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
CREATE TABLE IF NOT EXISTS users (
    username   TEXT PRIMARY KEY,
    pw_hash    TEXT NOT NULL,          -- pbkdf2$iterations$salthex$hashhex
    role       TEXT NOT NULL,          -- admin / paid / free
    google_sub TEXT,                   -- 향후 구글 연동용 (subject id)
    created_at TEXT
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
