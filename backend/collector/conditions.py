"""조건검색식 수집 (WebSocket, 조회 전용).

- 조건식 목록을 conditions 테이블에 저장 (기존 enabled 상태 유지)
- 결과 종목은 웹에서 on-demand 로 조회 (backend.web 에서 사용)
"""
import asyncio

from .. import db
from ..kiwoom.client import KiwoomClient
from ..kiwoom.ws import KiwoomWS


async def _refresh_list(token: str) -> int:
    async with KiwoomWS(token) as ws:
        conditions = await ws.condition_list()
    conn = db.connect()
    try:
        for seq, name in conditions:
            # sort_no = seq 숫자값 (HTS 원래 순서 = 생성 순서)
            try:
                sort_no = int(seq)
            except (TypeError, ValueError):
                sort_no = 0
            conn.execute(
                "INSERT INTO conditions(cond_id,name,enabled,sort_no) "
                "VALUES(?,?,0,?) ON CONFLICT(cond_id) DO UPDATE SET "
                "name=excluded.name, sort_no=excluded.sort_no",
                (seq, name, sort_no))
        from .turtle import TURTLE_NAME   # '터틀' 은 고정(항상 켜짐) — 포착 기록 대상
        conn.execute("UPDATE conditions SET enabled=1 WHERE name=?", (TURTLE_NAME,))
        conn.commit()
        db.progress_set(conn, "conditions", phase="done",
                        done=len(conditions), total=len(conditions),
                        message=f"조건식 {len(conditions)}개")
    finally:
        conn.close()
    return len(conditions)


def refresh_condition_list(client: KiwoomClient) -> int:
    token = client.ensure_token()
    return asyncio.run(_refresh_list(token))
