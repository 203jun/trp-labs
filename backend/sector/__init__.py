"""주도섹터 판단·손절 타이밍 (명세서 v1.5, 1단계 웹 구현).

층 구분 (명세서 0.6):
- 판단 층 (순수 계산, 외부 API·DB·증권사 모름): theme_index, indicators, scoring,
  state_machine, regime, stops, diagnosis
- 데이터 층: data.py (키움 테마 스냅숏·지수·시장 합계), engine.py (DB 읽고 판단 층 호출 후 저장)
- 화면: backend/web/sector.py + frontend/sector.html
주문 기능은 없다 (1단계: 판단과 표시까지만, 주문은 사람이 직접).
"""
import json
from pathlib import Path

_CFG_PATH = Path(__file__).with_name("config.json")


def load_config() -> dict:
    """본문의 모든 숫자는 여기서 읽는다 (hard_rules.py 만 예외)."""
    return json.loads(_CFG_PATH.read_text(encoding="utf-8"))
