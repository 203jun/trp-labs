"""DB 백업 — SQLite 온라인 백업 API 로 일관된 복사본을 만들어 gzip 압축, 최근 N개만 보관.

- 수집·웹서버가 돌고 있어도 안전하다(파일 복사와 달리 쓰는 중인 페이지가 섞이지 않음).
- 복사본은 무결성 검사(quick_check) 통과 후에만 압축·보관한다.
- 디스크 여유가 DB 크기의 2배보다 작으면 백업하지 않고 실패로 끝낸다(디스크를 꽉 채우지 않게).
- 보관 위치: data/backups/trp_YYYYMMDD_HHMM.db.gz (data/ 와 함께 git 제외 대상)
"""
import gzip
import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from .. import settings
from .session import KST

KEEP = int(os.getenv("TRP_BACKUP_KEEP", "2"))   # 보관 개수
BACKUP_DIR = settings.DB_PATH.parent / "backups"


def _fmt(n: int) -> str:
    return f"{n / 1024 / 1024:,.0f}MB" if n < 1024 ** 3 else f"{n / 1024 ** 3:,.2f}GB"


def run_backup(keep: int = KEEP) -> Path:
    src_path = settings.DB_PATH
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    size = src_path.stat().st_size
    free = shutil.disk_usage(BACKUP_DIR).free
    if free < size * 2:
        raise RuntimeError(f"디스크 여유 부족: 여유 {_fmt(free)} < DB {_fmt(size)}×2 — 백업 중단")

    stamp = datetime.now(KST).strftime("%Y%m%d_%H%M")
    tmp = BACKUP_DIR / f".trp_{stamp}.db.tmp"
    out = BACKUP_DIR / f"trp_{stamp}.db.gz"
    print(f"[backup] {src_path.name} ({_fmt(size)}) → {out.name}")
    try:
        src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True, timeout=30)
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst, pages=4096)            # 조금씩 복사 → 쓰기 작업을 오래 막지 않음
            ok = dst.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            dst.close()
            src.close()
        if ok != "ok":
            raise RuntimeError(f"백업본 무결성 검사 실패: {ok}")
        with open(tmp, "rb") as f, gzip.open(out, "wb", compresslevel=6) as g:
            shutil.copyfileobj(f, g, 16 * 1024 * 1024)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"[backup] 완료 — {out.name} ({_fmt(out.stat().st_size)}, 무결성 ok)")

    olds = sorted(BACKUP_DIR.glob("trp_*.db.gz"))[:-keep] if keep > 0 else []
    for p in olds:
        p.unlink()
        print(f"[backup] 오래된 백업 삭제: {p.name}")
    return out


def latest_backup() -> Path | None:
    files = sorted(BACKUP_DIR.glob("trp_*.db.gz"))
    return files[-1] if files else None
