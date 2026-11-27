"""배치 중복 실행 방지 잠금 (윈도우·맥·리눅스 공용).

OS 파일 잠금을 쓴다 → 프로세스가 죽으면 잠금도 자동으로 풀린다(남은 잠금 파일 무해).
"""
import os
from contextlib import contextmanager

from .. import settings


class BatchLocked(RuntimeError):
    pass


@contextmanager
def batch_lock(name: str):
    path = settings.DB_PATH.parent / f"{name}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    try:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise BatchLocked(f"'{name}' 배치가 이미 실행 중입니다 ({path})")
        yield
    finally:
        f.close()  # 닫으면 잠금 해제
