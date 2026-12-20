"""프롬프트 = 코드 (2026-12-19). 본문은 이 폴더의 <key>.md, 고치면 git 커밋으로 (서버는 trp-update).

예전엔 DB(prompts·prompt_vars·prompt_versions 표)에서 사람이 설정 화면으로 고쳤다. 로컬·서버 본문이 갈라지고
숨은 고정 지시(plan.GUIDE 등)와 어긋나기 쉬워 전부 코드로 옮겼다. DB 표는 지우지 않고 남겨 둠(되돌리기용, 아무도 안 읽음).
설정 → 프롬프트 탭은 읽기 전용 (/api/prompts — 본문 + 변수 + 고정 지시).

본문의 {변수}는 VARS 의 이름만 채워진다(study.fill_prompt). 등록 안 된 {이름}은 그대로 남는다.
"""
from functools import lru_cache
from pathlib import Path

_DIR = Path(__file__).parent

# (key, 화면 순서, 묶음, 제목, 언제 쓰나)
# 묶음: study = 장부 생성 · result = 읽기 · card = 카드·매일 점검 · profile = 기업정보 · market = 아침 시황·마감 전 점검
_BASE = [
    ("study_start", 1, "study", "시작",
     "종목상세 [스터디] → claude.ai 가 MCP study_start 로 받아 감 ({카드}·{카드이후변동}·{장부}는 그 종목 것). 뒤에 '가격대 후보' 고정 지시가 붙음"),
    ("study_finish", 2, "study", "끝",
     "대화 중 \"장부 마감\" → MCP study_finish. 장부 전체를 다시 쓰고 \"저장\"하면 save_ledger 로 새 판"),
    ("html", 3, "result", "HTML 자료", "장부 화면·종목상세 [HTML 만들기] → MCP html_start → \"저장\" save_html"),
    ("card", 4, "card", "카드 만들기",
     "[카드 만들기] → MCP card_start → \"저장\" save_card. 뒤에 '계획 칸' 고정 지시가 붙음"),
    ("card_daily", 5, "card", "매일 점검",
     "새벽 예약 작업(claude.ai 'TRP 매일 점검')이 MCP daily_start 로 받아 감 → save_daily. "
     "뒤에 '판정·소식 칩' 고정 지시(장부 없는 종목이면 '장부 없는 종목' 지시도)가 붙음"),
    ("card_refresh", 6, "card", "주간 갱신",
     "일 08:00 예약 작업(claude.ai 'TRP 카드 주간 갱신')이 MCP refresh_list → refresh_start 로 받아 감 → save_refresh. "
     "카드의 일정·계획 칸만 다시 맞춤. 뒤에 '계획 칸' 고정 지시가 붙음"),
    ("market_morning", 7, "market", "아침 시황",
     "평일 07:00 예약 작업(claude.ai 'TRP 아침 시황')이 MCP market_start 로 받아 감 → 웹 검색 → save_market. "
     "뒤에 '아침 시황 저장 형식' 고정 지시가 붙음"),
    ("market_close", 8, "market", "마감 전 점검",
     "평일 14:47 예약 작업(claude.ai 'TRP 마감 전 점검')이 MCP market_close_start 로 받아 감(14:40 서버 장중 저장 뒤) → 웹 검색 → save_market_close. "
     "뒤에 '마감 전 점검 저장 형식' 고정 지시가 붙음"),
]


def prompt_list() -> list[dict]:
    from ..web.profile import prompt_rows
    rows = [dict(key=k, no=n, kind=kd, title=t, usage=u) for k, n, kd, t, u in _BASE]
    rows += [dict(key=k, no=n, kind="profile", title=t, usage=u) for n, k, t, u in prompt_rows()]
    return rows


@lru_cache(maxsize=None)
def body(key: str) -> str:
    """프롬프트 본문. 없는 key 면 ''."""
    p = _DIR / f"{key}.md"
    if not p.is_file() or p.parent != _DIR:
        return ""
    return p.read_text(encoding="utf-8")


# 본문 변수 {이름} → 무엇으로 채우나 (study.fill_prompt 가 source 로 값을 고름)
VARS = [
    ("이름", "login", "로그인 아이디"),
    ("날짜", "today", "오늘 날짜"),
    ("종목명", "stock_name", "종목 이름"),
    ("종목코드", "stock_code", "6자리 코드"),
    ("장부", "ledger", "그 종목 장부 본문"),
    ("리포트공시목록", "briefs", "최근 30일 리포트·공시 (서버 DB)"),
    ("카드", "card", "그 종목 최신 카드"),
    ("카드이후변동", "card_changes", "카드 저장일 이후 주가·수급·리포트·공시 (서버 계산)"),
    ("기업정보", "profile", "기업정보 섹션별 최신 판"),
    ("가격위치", "price_pos", "가격·수급 위치 (서버 계산)"),
    ("오늘데이터", "daily_data", "매일 점검: 기준일 주가·거래·수급·공매도·리포트·공시·계획 자리"),
    ("점검기록", "daily_history", "매일 점검: 최근 점검 기록"),
    ("가격후보", "levels", "가격대 후보 (서버 계산, levels.py)"),
    ("시장재료", "market_facts", "아침 시황: 코스피·코스닥 연속 등락·이격·과거 통계·수급·시장 폭·옵션 만기·가격대 (서버 계산)"),
    ("지난시황", "market_history", "아침 시황: 최근 10일 시황 + 채점 요약"),
    ("내종목", "market_mine", "아침 시황: 관심·대기 종목(분류·등락·카드 한 줄)"),
    ("장중재료", "close_snap", "마감 전 점검: 지수 지금·시장 수급 지금까지·오른·내린 종목·묶음 등락·종가→시가 기록 (서버 저장·계산)"),
    ("아침시황", "close_morning", "마감 전 점검: 오늘 아침 시황(예상·판단·대응·틀렸다고 볼 조건)"),
    ("내종목장중", "close_mine", "마감 전 점검: 관심·대기 종목 지금 가격·계획 자리·종가→시가 기록"),
    ("지난점검", "close_history", "마감 전 점검: 최근 점검 + 채점(다음 날 시가)"),
]
VAR_SOURCE = {name: src for name, src, _ in VARS}


def fixed_guides() -> list[dict]:
    """프롬프트 뒤에 서버가 붙이는 고정 지시 (보기용 — 실제로는 [가격대 후보] 등 종목 데이터가 뒤에 더 붙음)."""
    from ..web import daily, market_brief, market_close, plan
    return [
        dict(key="plan_study", title="가격대 후보", after="시작 (study_start)", body=plan.STUDY_GUIDE),
        dict(key="plan_card", title="계획 칸", after="카드 만들기 (card)", body=plan.GUIDE),
        dict(key="daily_guide", title="판정·소식 칩", after="매일 점검 (card_daily)", body=daily.GUIDE),
        dict(key="daily_no_ledger", title="장부 없는 종목", after="매일 점검 — 장부 없는 종목만", body=daily.NO_LEDGER_GUIDE),
        dict(key="market_guide", title="아침 시황 저장 형식", after="아침 시황 (market_morning)", body=market_brief.GUIDE),
        dict(key="close_guide", title="마감 전 점검 저장 형식", after="마감 전 점검 (market_close)", body=market_close.GUIDE),
    ]
