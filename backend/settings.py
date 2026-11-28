"""환경설정. .env 파일에서 키움 API 키와 DB 경로를 읽는다."""
import os
from pathlib import Path

from dotenv import load_dotenv

# 프로젝트 루트 (backend/ 의 부모)
ROOT_DIR = Path(__file__).resolve().parent.parent

load_dotenv(ROOT_DIR / ".env")

USE_MOCK = os.getenv("KIWOOM_USE_MOCK", "0") == "1"

if USE_MOCK:
    KIWOOM_APPKEY = os.getenv("KIWOOM_MOCK_APPKEY", "")
    KIWOOM_SECRETKEY = os.getenv("KIWOOM_MOCK_SECRETKEY", "")
    KIWOOM_HOST = "https://mockapi.kiwoom.com"
    KIWOOM_WS_URL = "wss://mockapi.kiwoom.com:10000/api/dostk/websocket"
else:
    KIWOOM_APPKEY = os.getenv("KIWOOM_APPKEY", "")
    KIWOOM_SECRETKEY = os.getenv("KIWOOM_SECRETKEY", "")
    KIWOOM_HOST = "https://api.kiwoom.com"
    KIWOOM_WS_URL = "wss://api.kiwoom.com:10000/api/dostk/websocket"

DB_PATH = ROOT_DIR / os.getenv("TRP_DB_PATH", "data/trp.db")

# 투자자동향·외국인보유 수집 기간(년). 기본 1년.
# 나중에 이 값을 늘려 다시 수집하면 과거분이 추가로 채워진다 (INSERT OR IGNORE).
# 0 = 전체 이력.
SUPP_HISTORY_YEARS = int(os.getenv("TRP_SUPP_HISTORY_YEARS", "1"))

# 투자자별 매매동향(ka10059) 최초 수집 기간(일). 이후는 마지막 수집일부터 이어서 쌓는다
# (기간이 지난 과거분을 지우지 않음).
INVESTOR_HISTORY_DAYS = int(os.getenv("TRP_INVESTOR_HISTORY_DAYS", "90"))


def investor_cutoff_date() -> str:
    """투자자별 매매동향 최초 수집 하한 YYYYMMDD."""
    from datetime import date, timedelta
    return (date.today() - timedelta(days=INVESTOR_HISTORY_DAYS)).strftime("%Y%m%d")

# 공매도(ka10014) 최초 수집 기간(일). 이후는 마지막 수집일부터 이어서 쌓는다.
SHORT_HISTORY_DAYS = int(os.getenv("TRP_SHORT_HISTORY_DAYS", "90"))


def short_cutoff_date() -> str:
    """공매도 최초 수집 하한 YYYYMMDD."""
    from datetime import date, timedelta
    return (date.today() - timedelta(days=SHORT_HISTORY_DAYS)).strftime("%Y%m%d")

# 기본정보(ka10001) 나이틀리 배치 재수집 주기(일). 재무값은 분기마다만 바뀌므로
# 최근 N일 내 스냅샷이 있으면 배치에서 건너뜀(속도↑). 수집은 서버 배치 전용.
INFO_REFRESH_DAYS = int(os.getenv("TRP_INFO_REFRESH_DAYS", "5"))


def supp_cutoff_date() -> str:
    """투자자동향·외국인보유 수집 하한 날짜 YYYYMMDD. 0이면 아주 옛날(전체)."""
    from datetime import date, timedelta
    if SUPP_HISTORY_YEARS <= 0:
        return "19000101"
    return (date.today() - timedelta(days=365 * SUPP_HISTORY_YEARS)).strftime(
        "%Y%m%d")

# 공시(DART 웹 공시검색, 키 불필요) 최초 수집 기간(일). 이후는 마지막 수집일부터 이어서 받는다.
DISCLOSURE_HISTORY_DAYS = int(os.getenv("TRP_DISCLOSURE_HISTORY_DAYS", "90"))

# 로그인 쿠키를 HTTPS 에서만 보낼지 (서버=1, 로컬 http 개발=0)
COOKIE_SECURE = os.getenv("TRP_COOKIE_SECURE", "0") == "1"

# 디버그: API 원본 응답을 debug_dumps/ 에 저장 (필드명 검증용)
DEBUG_DUMP = os.getenv("TRP_DEBUG_DUMP", "0") == "1"
DEBUG_DUMP_DIR = ROOT_DIR / "debug_dumps"
