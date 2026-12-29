"""키움 REST API TR 정의.

주의: api-id, 엔드포인트, 요청/응답 필드명은 키움 공식 문서(openapi.kiwoom.com의
API 가이드) 기준으로 작성했으나, 실제 첫 호출 시 TRP_DEBUG_DUMP=1 로 원본 응답을
debug_dumps/ 에 저장해 필드명을 반드시 검증할 것. 다르면 이 파일만 고치면 된다.
"""

# ---- 엔드포인트 (카테고리별 URL path) ----
PATH_STKINFO = "/api/dostk/stkinfo"
PATH_CHART = "/api/dostk/chart"
PATH_FRGNISTT = "/api/dostk/frgnistt"
PATH_SHSA = "/api/dostk/shsa"          # 공매도

# ---- TR: 종목정보 리스트 (시장별 전 종목 코드/이름) ----
# 실검증(ka10099) 필드: code,name,listCount(상장주식수),regDay(상장일),
#   marketName(거래소/코스닥/ETF/리츠), upName(업종), upSizeName(대/중/소형),
#   state(관리종목|거래정지|... '|'구분), kind
TR_STOCK_LIST = "ka10099"
MARKET_CODES = {"0": "KOSPI", "10": "KOSDAQ"}
STOCK_LIST_KEYS = ("list",)
STOCK_CODE_FIELDS = ("code", "stk_cd")
STOCK_NAME_FIELDS = ("name", "stk_nm")

# ---- TR: 주식 기본정보 (PER/PBR/시총/외국인소진율 등, 현재 스냅샷) ----
# 실검증(ka10001) 스칼라 필드 사용
TR_STOCK_INFO = "ka10001"

# ---- TR: 종목별 투자자기관별 매매동향 (일별 이력) ----
# 실검증(ka10059): 리스트 stk_invsr_orgn, 필드 ind_invsr/frgnr_invsr/orgn/...
TR_INVESTOR = "ka10059"
INVESTOR_LIST_KEYS = ("stk_invsr_orgn",)

# ---- TR: 주식 외국인 보유/한도 (일별 이력) ----
# 실검증(ka10008): 리스트 stk_frgnr, 필드 poss_stkcnt/frgnr_limit/limit_exh_rt
TR_FOREIGN = "ka10008"
FOREIGN_LIST_KEYS = ("stk_frgnr",)

# ---- TR: 공매도추이요청 (일별) ----
# 실검증(ka10014, 모의서버 2026-11-28): 요청 stk_cd, tm_tp='1'(시작일 기준), strt_dt, end_dt.
#   리스트 shrts_trnsn. 필드 dt, close_pric, flu_rt, trde_qty, shrts_qty, trde_wght(%),
#   shrts_trde_prica(천원 — qty×avg 로 확인), shrts_avg_pric, ovr_shrts_qty(=조회기간 누적합, 잔고 아님)
TR_SHORT = "ka10014"
SHORT_LIST_KEYS = ("shrts_trnsn",)

# ---- TR: 관심종목정보요청 (다종목 시세, 일봉 EOD 증분용) ----
# 실검증(ka10095): 요청 stk_cd = 종목코드를 '|'(파이프)로 연결, 최대 100개/콜.
#   응답 리스트 atn_stk_infr, 종목당 오늘 세션 OHLCV. 값에 +/- 부호 붙음.
#   dt=날짜, cur_prc=종가, open/high/low_pric, trde_qty=거래량,
#   trde_prica=거래대금(백만원).
#   거래소(2026-12-29 cli probe-nxt 확인): 코드 그대로 = KRX, '코드_NX' = NXT, '코드_AL' = 통합(KRX+NXT).
#   일봉·마감 저장은 코드 그대로(KRX 종가), 화면 현재가는 통합(LIVE_SUFFIX).
TR_MULTI_QUOTE = "ka10095"
MULTI_QUOTE_KEY = "atn_stk_infr"
MULTI_QUOTE_MAX = 100  # 초과 시 return_code=5 오류

# ---- TR: 주식 일봉차트 조회 ----
TR_DAILY_CHART = "ka10081"
# 요청: {"stk_cd": "005930", "base_dt": "YYYYMMDD", "upd_stkpc_tp": "1"}
#   upd_stkpc_tp: 1=수정주가 반영
DAILY_LIST_KEYS = ("stk_dt_pole_chart_qry",)

# ---- TR: 주식 분봉차트 조회 ----
TR_MINUTE_CHART = "ka10080"
# 요청: {"stk_cd": "005930", "tic_scope": "1", "upd_stkpc_tp": "1"}
#   tic_scope: 분 단위 (1/3/5/10/15/30/45/60)
MINUTE_LIST_KEYS = ("stk_min_pole_chart_qry",)

# ---- 실시간 시세 (WebSocket REG/REAL, 조회 전용) ----
# 주식체결 타입. 등록: {"trnm":"REG","grp_no":"1","refresh":"1",
#   "data":[{"item":["005930"],"type":["0B"]}]}
# 해지는 trnm=REMOVE, 동일 형식. 서버는 trnm=REAL 로 값을 밀어준다.
REALTIME_TYPE_TRADE = "0B"
# 화면 현재가(관심종목 목록·종목상세 실시간)에 붙이는 거래소 꼬리 — '_AL' 통합(KRX+NXT, 08:00~20:00 가격). '' 이면 KRX 만.
# .env TRP_LIVE_SUFFIX 로 바꿀 수 있음(예: 키움 실시간이 _AL 을 안 받으면 빈 값).
import os as _os
LIVE_SUFFIX = _os.getenv("TRP_LIVE_SUFFIX", "_AL")
# 체결 FID (문서 기준, ws 첫 수신 시 TRP_DEBUG_DUMP 로 검증할 것)
RT_FIDS = {
    "time": "20",      # 체결시간 HHMMSS
    "price": "10",     # 현재가
    "change": "11",    # 전일대비
    "rate": "12",      # 등락율
    "volume": "13",    # 누적거래량
    "amount": "14",    # 누적거래대금(백만원)
    "open": "16",      # 시가
    "high": "17",      # 고가
    "low": "18",       # 저가
}

# ---- 봉 데이터 공통 필드 후보 (응답마다 이름이 다를 수 있어 순서대로 탐색) ----
BAR_FIELDS = {
    "date": ("dt", "date"),                        # 일봉: YYYYMMDD
    "dt": ("cntr_tm", "dt", "time"),               # 분봉: YYYYMMDDHHMMSS
    "open": ("open_pric", "open_prc", "opn_pric"),
    "high": ("high_pric", "high_prc"),
    "low": ("low_pric", "low_prc"),
    "close": ("cur_prc", "close_pric", "clos_pric"),
    "volume": ("trde_qty", "trd_qty", "vol"),
    "trade_value": ("trde_prica", "trd_prica", "trde_amt"),
}


def pick(row: dict, candidates: tuple) -> str | None:
    """필드명 후보 중 존재하는 첫 값을 반환."""
    for k in candidates:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return None


def pick_list(payload: dict, candidates: tuple) -> list:
    """응답에서 리스트 키를 찾는다. 후보에 없으면 값이 list인 첫 키를 사용."""
    for k in candidates:
        if isinstance(payload.get(k), list):
            return payload[k]
    for k, v in payload.items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            return v
    return []


def to_int(v, default: int = 0) -> int:
    """키움 숫자 문자열 → int. 부호 문자(+/-), 콤마 제거. 절대값 아님(부호 유지)."""
    if v is None:
        return default
    s = str(v).replace(",", "").replace("+", "").strip()
    if not s or s == "-":
        return default
    try:
        return int(float(s))
    except ValueError:
        return default
