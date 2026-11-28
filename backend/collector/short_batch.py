"""공매도 배치 (ka10014, 서버 예약 실행용). 형식은 투자자동향 배치와 같다.

- 기본: 전종목 증분. 확정 최신일까지 있는 종목은 API 없이 스킵. 신규 종목은 SHORT_HISTORY_DAYS(90일).
- --code / --from / --force / --limit. 종목당 1콜 → 전종목 약 1시간.
"""
from .. import settings
from ..kiwoom.client import KiwoomClient
from .investor_batch import run_per_stock_batch
from .short import collect_short_one


def run_short_batch(client: KiwoomClient, codes=None, frm=None,
                    force=False, limit=None) -> dict:
    return run_per_stock_batch(client, "short", "short_selling", collect_short_one,
                               settings.short_cutoff_date, codes, frm, force, limit)
