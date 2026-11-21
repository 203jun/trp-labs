"""전 종목 반복 수집 공용 실행기.

- 거래정지 제외 종목을 코드순으로 순회
- meta 커서로 중단 후 재개
- collect_progress 에 진척도 기록 (상태 페이지용)
- 한 종목 실패는 건너뜀 (전체 중단 방지)
"""
from .. import db
from ..kiwoom.client import KiwoomClient
from .master import active_codes


def run_per_stock(client: KiwoomClient, job: str, per_stock_fn,
                  resume: bool = True, limit: int | None = None) -> None:
    """per_stock_fn(client, conn, code) -> int(저장건수) 를 전 종목에 적용."""
    cursor_key = f"{job}_cursor"
    conn = db.connect()
    try:
        codes = active_codes(conn)
        total = len(codes)
        cursor = db.meta_get(conn, cursor_key) if resume else None
        start = 0
        if cursor:
            # 커서 다음 종목부터
            for i, c in enumerate(codes):
                if c > cursor:
                    start = i
                    break
            else:
                start = total  # 한 바퀴 완료됨
        if start >= total:
            # 일일 증분 모드: 커서 리셋 후 처음부터
            db.meta_set(conn, cursor_key, "")
            conn.commit()
            start = 0
        db.progress_set(conn, job, phase="running", done=start, total=total,
                        cursor=cursor, message="수집 중")
        print(f"[{job}] 대상 {total}종목, {start}번째부터 시작")

        processed = start
        for i in range(start, total):
            if limit is not None and (i - start) >= limit:
                print(f"[{job}] limit {limit} 도달")
                break
            code = codes[i]
            try:
                n = per_stock_fn(client, conn, code)
            except Exception as e:
                print(f"[{job}] {code} 실패: {e}")
                db.progress_set(conn, job, message=f"{code} 실패: {e}")
                continue
            db.meta_set(conn, cursor_key, code)
            conn.commit()
            processed = i + 1
            if i % 50 == 0 or n:
                db.progress_set(conn, job, done=processed, total=total, cursor=code)
                print(f"[{job}] ({processed}/{total}) {code}: +{n}")
        db.progress_set(conn, job, phase="done", done=processed, total=total,
                        message="완료")
    finally:
        conn.close()
