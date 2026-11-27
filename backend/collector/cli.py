"""수집기 CLI.

사용법:
  python -m backend.collector.cli initdb           # DB 스키마/마이그레이션
  python -m backend.collector.cli token            # 토큰 발급 테스트
  python -m backend.collector.cli master           # 종목 마스터(거래정지 표시)
  python -m backend.collector.cli daily            # 전 종목 일봉(증분/재개)
  python -m backend.collector.cli info             # 기본정보 스냅샷(PER 등)
  python -m backend.collector.cli investor         # 투자자별 매매동향 이력
  python -m backend.collector.cli foreign          # 외국인 보유 이력
  python -m backend.collector.cli reports          # 증권사 리포트(navercomp, 키 불필요)
  python -m backend.collector.cli reports-one 005930   # 한 종목 리포트
  python -m backend.collector.cli disclosures      # 공시(DART 웹, 키 불필요. 최초 1회 회사코드 매핑이 오래 걸림)
  python -m backend.collector.cli all              # ★ 전체 풀세트 순차 수집(재개)
  python -m backend.collector.cli daily-batch      # ★ 일봉 배치(서버 예약용). 이미 있으면 건너뜀
      [--code 005930,000660] [--from 20260101] [--to 20261127] [--force] [--limit N]
  python -m backend.collector.cli period-build [--code 005930]   # 주봉·월봉 재생성(일봉에서 계산)
  python -m backend.collector.cli daily-repair --from 20260720
                                                   # 구간 일봉 강제 재확정(복구)
  각 명령에 --limit N 으로 앞 N종목만 테스트 가능
"""
import argparse

from .. import db


def _run_job(client, job, args):
    from .runner import run_per_stock
    limit = getattr(args, "limit", None)
    resume = not getattr(args, "no_resume", False)
    if job == "daily":
        from .daily import collect_daily_one
        run_per_stock(client, "daily", collect_daily_one, resume, limit)
    elif job == "info":
        from .fundamentals import collect_info_one
        from .. import settings
        # 배치는 최근 N일 내 스냅샷 있으면 스킵 (재무값 분기 변동)
        n = settings.INFO_REFRESH_DAYS
        run_per_stock(client, "info",
                      lambda cl, cn, cd: collect_info_one(cl, cn, cd, n),
                      resume, limit)
    elif job == "investor":
        from .investor import collect_investor_one
        run_per_stock(client, "investor", collect_investor_one, resume, limit)
    elif job == "foreign":
        from .foreign import collect_foreign_one
        run_per_stock(client, "foreign", collect_foreign_one, resume, limit)


def _migrate_daily_cursor():
    """구버전 'daily_collect_cursor' → 'daily_cursor' 로 이관(한 번만)."""
    conn = db.connect()
    try:
        old = db.meta_get(conn, "daily_collect_cursor")
        new = db.meta_get(conn, "daily_cursor")
        if old and not new:
            db.meta_set(conn, "daily_cursor", old)
            conn.commit()
    finally:
        conn.close()


def _run_external(cmd: str, args) -> None:
    """키움을 쓰지 않는 수집 단계 (리포트=navercomp, 공시=DART)."""
    if cmd == "reports":
        from .reports import collect_reports_batch
        collect_reports_batch(resume=not getattr(args, "no_resume", False),
                              limit=getattr(args, "limit", None))
    elif cmd == "reports-one":
        from .reports import collect_reports_one
        conn = db.connect()
        try:
            n = collect_reports_one(conn, args.code)
            print(f"{args.code}: 리포트 {n}건 저장")
        finally:
            conn.close()
    elif cmd == "disclosures":
        from .disclosures import collect_disclosures
        r = collect_disclosures(map_limit=getattr(args, "map_limit", None))
        print(f"공시 {r['saved']}건 저장 (매핑 {r['mapped']}종목, 요청 {r['calls']}회, "
              f"{r['from']}~)")


def _job_done_today(job: str) -> bool:
    """해당 단계가 오늘(KST) 이미 전량 완료됐는지 → all 재실행 시 건너뛰기용.

    UTC 기준이던 것을 KST 로 바꿨다. UTC 날짜 경계는 09:00 KST = 장 시작
    시각이라, 09:05 에 한 번 완료되면 그날 나머지 실행이 전부 스킵됐다.

    일봉은 추가 조건이 있다: 확정 기준시각(18:10) 전에 끝난 실행은 '완료'로
    인정하지 않는다. 그 시점 값은 잠정치이므로 마감 후 한 번 더 돌아야 한다.
    """
    from .session import KST, is_past_cutoff, pending_final_days
    from datetime import datetime
    today = datetime.now(KST).date().isoformat()
    conn = db.connect()
    try:
        r = conn.execute(
            "SELECT phase, done, total, updated_at FROM collect_progress "
            "WHERE job=?", (job,)).fetchone()
        if not r:
            return False
        done = (r["phase"] == "done" and r["total"] and r["done"] >= r["total"])
        if not done:
            return False
        # updated_at 은 UTC ISO → KST 날짜로 변환해 비교
        try:
            when = datetime.fromisoformat(r["updated_at"]).astimezone(KST)
        except (TypeError, ValueError):
            return False
        if when.date().isoformat() != today:
            return False
        if job == "daily" and pending_final_days(conn):
            # 미확정 거래일이 남아 있으면 완료로 보지 않는다
            return False
        if job in ("daily", "investor", "foreign", "info"):
            # 이 넷은 모두 당일 값이 마감 후에야 확정된다(종가·순매수·보유수량·
            # 시총/PER). 확정 기준시각 전에 끝난 실행은 완료로 인정하지 않는다.
            # 인정해버리면 잠정치가 그날 내내 고정된다 — 원래 버그의 경로.
            if not is_past_cutoff(when):
                return False
        return True
    finally:
        conn.close()


def _daily_batch(args) -> None:
    """일봉 배치. 중복 실행 방지 잠금 + 실패 시 종료코드 1 (예약 실행이 감지하도록)."""
    from .batchlock import BatchLocked, batch_lock
    from .daily_batch import parse_date, run_daily_batch
    try:
        codes = [c.strip() for c in args.code.split(",") if c.strip()] if args.code else None
        frm = parse_date(args.from_date) if args.from_date else None
        to = parse_date(args.to_date) if args.to_date else None
    except ValueError:
        raise SystemExit("날짜 형식 오류: YYYYMMDD 또는 YYYY-MM-DD")
    if frm and to and frm > to:
        raise SystemExit(f"--from({frm}) 이 --to({to}) 보다 뒤입니다")
    from ..kiwoom.client import KiwoomClient
    try:
        with batch_lock("daily_batch"):
            client = KiwoomClient()
            try:
                r = run_daily_batch(client, codes, frm, to, args.force, args.limit)
            finally:
                client.close()
    except BatchLocked as e:
        raise SystemExit(str(e))
    if r.get("failed"):
        raise SystemExit(1)


def main() -> None:
    ap = argparse.ArgumentParser(prog="trp-collector")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("initdb")
    sub.add_parser("token")
    sub.add_parser("master")
    sub.add_parser("conditions")
    sub.add_parser("daily-bulk")  # 일봉 증분(마감 후 확정 / 장중 잠정)
    p_rep = sub.add_parser("daily-repair")  # 구간 강제 재확정
    p_rep.add_argument("--from", dest="from_date", required=True,
                       help="이 날짜(YYYYMMDD, 포함) 이후 일봉을 전종목 재수집")
    p_srep = sub.add_parser("supp-repair")  # 투자자동향·외국인보유 재확정
    p_srep.add_argument("--from", dest="from_date", required=True,
                        help="이 날짜(YYYYMMDD, 포함) 이후를 전종목 재수집")
    p_srep.add_argument("--only", choices=("investor", "foreign"),
                        help="한 쪽만 복구 (기본: 둘 다)")
    for name in ("daily", "info", "investor", "foreign", "reports", "all"):
        p = sub.add_parser(name)
        p.add_argument("--limit", type=int, default=None)
        p.add_argument("--no-resume", action="store_true")
        # --force: 오늘 이미 완료한 단계도 다시 수집
        p.add_argument("--force", action="store_true")
    p_db = sub.add_parser("daily-batch")  # 일봉 배치 (서버 예약 실행용)
    p_db.add_argument("--code", help="종목코드, 여러 개는 콤마 (예: 005930,000660)")
    p_db.add_argument("--from", dest="from_date", help="시작일 YYYYMMDD (포함)")
    p_db.add_argument("--to", dest="to_date", help="종료일 YYYYMMDD (포함, 기본=확정가능 최신일)")
    p_db.add_argument("--force", action="store_true", help="이미 있어도 다시 받기")
    p_db.add_argument("--limit", type=int, default=None, help="앞 N종목만 (테스트용)")
    p_pb = sub.add_parser("period-build")  # 주봉·월봉 재생성 (일봉에서 계산, 키 불필요)
    p_pb.add_argument("--code", help="종목코드, 여러 개는 콤마 (기본: 전종목)")
    p_one = sub.add_parser("daily-one")
    p_one.add_argument("code")
    p_disc = sub.add_parser("disclosures")  # DART 공시 (키 불필요)
    p_disc.add_argument("--map-limit", type=int, default=None,
                        help="회사코드 매핑을 앞 N종목만 (테스트용)")
    p_rone = sub.add_parser("reports-one")
    p_rone.add_argument("code")
    args = ap.parse_args()

    if args.cmd == "initdb":
        db.init_db()
        from .. import settings
        print(f"DB 초기화/마이그레이션 완료: {settings.DB_PATH}")
        return

    db.init_db()
    _migrate_daily_cursor()

    # 리포트(navercomp)·공시(DART)는 키움과 무관 → 키움 클라이언트 없이 실행
    if args.cmd in ("reports", "reports-one", "disclosures"):
        from .disclosures import DartError
        from .reports import ReportSourceError
        try:
            _run_external(args.cmd, args)
        except (DartError, ReportSourceError) as e:
            raise SystemExit(f"[{args.cmd}] 실패: {e}")
        return

    if args.cmd == "period-build":
        from .period import rebuild_all
        conn = db.connect()
        try:
            codes = [c.strip() for c in args.code.split(",")] if args.code else None
            rebuild_all(conn, codes)
        finally:
            conn.close()
        return

    if args.cmd == "daily-batch":
        _daily_batch(args)
        return

    from ..kiwoom.client import KiwoomClient
    client = KiwoomClient()
    try:
        if args.cmd == "token":
            client.ensure_token()
            print("토큰 발급 성공")
        elif args.cmd == "master":
            from .master import collect_master
            r = collect_master(client)
            print(f"종목 마스터: {r['saved']}종목 (거래정지 {r['suspended']} 제외대상, "
                  f"상장폐지 삭제 {len(r['delisted'])})")
        elif args.cmd == "conditions":
            from .conditions import refresh_condition_list
            n = refresh_condition_list(client)
            print(f"조건검색식 {n}개 저장")
        elif args.cmd in ("daily", "info", "investor", "foreign"):
            _run_job(client, args.cmd, args)
        elif args.cmd == "all":
            from datetime import datetime, timezone
            from .master import collect_master
            from .conditions import refresh_condition_list
            # 전체 수집 소요시간 타이머: 시작 기록 + 종료 기록 비움
            conn0 = db.connect()
            db.meta_set(conn0, "collect_all_started_at",
                        datetime.now(timezone.utc).isoformat())
            db.meta_set(conn0, "collect_all_finished_at", "")
            conn0.commit()
            conn0.close()
            print("===== 풀세트 순차 수집 시작 =====")
            collect_master(client)
            try:
                n = refresh_condition_list(client)
                print(f"조건검색식 {n}개 저장")
            except Exception as e:
                print(f"조건검색식 갱신 실패(건너뜀): {e}")
            for job in ("daily", "info", "investor", "foreign"):
                if not args.force and _job_done_today(job):
                    print(f"\n===== [{job}] 오늘 이미 완료 — 건너뜀 "
                          f"(다시 하려면 --force) =====")
                    continue
                print(f"\n===== [{job}] 단계 =====")
                if job == "daily":
                    # 일봉 증분은 다종목 TR(ka10095)로 ~36초에
                    from .daily import collect_daily_bulk
                    collect_daily_bulk(client)
                else:
                    _run_job(client, job, args)
            # 키움 외 출처: 실패해도 전체 수집은 계속 (키 미입력·출처 장애 등)
            for job in ("reports", "disclosures"):
                if not args.force and _job_done_today(job):
                    print(f"\n===== [{job}] 오늘 이미 완료 — 건너뜀 =====")
                    continue
                print(f"\n===== [{job}] 단계 =====")
                try:
                    _run_external(job, args)
                except Exception as e:
                    print(f"[{job}] 실패(건너뜀): {e}")
            # 종료 시각 기록
            conn1 = db.connect()
            db.meta_set(conn1, "collect_all_finished_at",
                        datetime.now(timezone.utc).isoformat())
            conn1.commit()
            conn1.close()
            print("\n===== 전체 수집 완료 =====")
        elif args.cmd == "daily-bulk":
            from .daily import collect_daily_bulk
            collect_daily_bulk(client)
        elif args.cmd == "daily-repair":
            from .daily import repair_daily
            r = repair_daily(client, args.from_date)
            print(f"복구 완료: {r['updated']}종목 갱신, "
                  f"확정일 {r['final_through']}")
        elif args.cmd == "supp-repair":
            from .supp_repair import repair_supp
            jobs = (args.only,) if args.only else ("investor", "foreign")
            r = repair_supp(client, args.from_date, jobs)
            print(f"복구 완료: {r}")
        elif args.cmd == "daily-one":
            from .daily import collect_daily_one
            conn = db.connect()
            try:
                n = collect_daily_one(client, conn, args.code)
                print(f"{args.code}: +{n}봉 저장")
            finally:
                conn.close()
    finally:
        client.close()


if __name__ == "__main__":
    main()
