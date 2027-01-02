"""수집기 CLI.

사용법:
  python -m backend.collector.cli initdb           # DB 스키마/마이그레이션
  python -m backend.collector.cli token            # 토큰 발급 테스트
  python -m backend.collector.cli conditions-batch # ★ 키움 조건검색식 목록 갱신(체크 상태 유지)
  python -m backend.collector.cli db-backup [--keep 2]   # DB 백업 → data/backups/trp_날짜.db.gz
  python -m backend.collector.cli user-list | user-set 아이디 [--role admin|paid|free] | user-del 아이디
                                                   # 로그인 계정 관리 (비밀번호는 입력창으로)
  python -m backend.collector.cli mcp-token 아이디 [--revoke] | --list  # claude.ai 커넥터용 MCP 주소 발급/끊기/현황
  python -m backend.collector.cli master-batch     # ★ 종목마스터 배치(신규상장 추가·거래정지 갱신·상폐 삭제)
  python -m backend.collector.cli reports-batch    # ★ 증권사 리포트 배치(navercomp, 키 불필요, 토글 on 종목만)
      [--code 005930] [--force] [--limit N]
  python -m backend.collector.cli consensus-batch  # ★ 컨센서스 배치(WiseReport, 키 불필요, 토글 on 종목만)
      [--code 005930] [--force] [--limit N]
  python -m backend.collector.cli disclosures-batch   # ★ 공시 배치(DART 웹, 키 불필요. 최초 1회 회사코드 매핑이 오래 걸림)
      [--code 005930] [--from 20260901] [--to 20261127] [--force] [--limit N(매핑 종목 수)]
  python -m backend.collector.cli index-batch      # 코스피·코스닥 지수 일봉(네이버) + 시장별 거래대금 합 (시장분석 차트, 키 불필요)
  python -m backend.collector.cli market-snap      # 마감 뒤 시장 저장(마감 점검 재료, 평일 15:50, 약 1분)
  python -m backend.collector.cli turtle-watch     # '터틀' 조건식 목록 기록 (평일 09~20시 1분마다 trp-turtle.timer, 20:01~05 마감 확정, --force = 시간 확인 건너뜀, --dry-run = 출력만)
  python -m backend.collector.cli index-flow-batch # ★ 코스피·코스닥 시장 수급(키움 ka10051, 처음 약 10년 20~30분, 그 뒤 하루 2회)
      [--days 2500] [--force]
  python -m backend.collector.cli probe-nxt [005930] [--secs 15]  # KRX·NXT·통합 가격 비교 점검(읽기 전용, 저장 안 함)
  python -m backend.collector.cli probe-market-flow  # 시장 수급 출처 점검(키움 ka10051·네이버, 읽기 전용, 저장 안 함)
  python -m backend.collector.cli overview-batch   # ★ 네이버 기업개요 전 종목(종목 분류 재료, 매달, 키 불필요)
      [--code 005930] [--force] [--limit N]
  python -m backend.collector.cli class-reset      # 종목 분류 지우기(다시 분류하게). --yes 없으면 대상만 보여 줌
      [--code 005930,000660] [--since 2026-12-16(KST, 그날 이후 분류)] [--all] [--manual(사람이 고친 것도)] [--yes]
  python -m backend.collector.cli daily-batch      # ★ 일봉 배치(서버 예약용). 이미 있으면 건너뜀
      [--code 005930,000660] [--from 20260101] [--to 20261127] [--force] [--limit N]
  python -m backend.collector.cli investor-batch   # ★ 투자자별 매매동향 배치 (신규 90일, 이후 증분)
  python -m backend.collector.cli investor-gross-batch  # 주체별 매수·매도 금액 (주도섹터 관련 종목만)
      [--code 005930] [--from 20260901] [--force] [--limit N]
  python -m backend.collector.cli info-batch       # ★ 기본정보(시총·PER·EPS 등) 배치, 5일에 한 바퀴
      [--code 005930] [--force] [--limit N]
  python -m backend.collector.cli short-batch      # ★ 공매도 배치 (신규 90일, 이후 증분)
      [--code 005930] [--from 20260901] [--force] [--limit N]
  python -m backend.collector.cli period-build [--code 005930]   # 주봉·월봉 재생성(일봉에서 계산)
      (복구: daily-batch --from 20260720 --force)
  각 *-batch 명령에 --limit N 으로 앞 N종목만 테스트 가능.
  서버에서는 deploy/cli.sh 명령 (root 로 실행해도 trp 계정으로 전환)
"""
import argparse
import os
import sys
from datetime import datetime, timezone

from .. import db


def _run_external(cmd: str, args) -> int:
    """키움을 쓰지 않는 수집 단계 (리포트=navercomp, 공시=DART)."""
    if cmd in ("reports", "reports-batch"):
        from .reports import collect_reports_batch
        code = getattr(args, "code", None)
        codes = [c.strip() for c in code.split(",") if c.strip()] if code else None
        r = collect_reports_batch(codes=codes, force=bool(getattr(args, "force", False)),
                                  limit=getattr(args, "limit", None))
        return r["failed"]
    elif cmd == "overview-batch":
        from .overview import collect_overview_batch
        code = getattr(args, "code", None)
        codes = [c.strip() for c in code.split(",") if c.strip()] if code else None
        r = collect_overview_batch(codes=codes, force=bool(getattr(args, "force", False)),
                                   limit=getattr(args, "limit", None))
        return r["failed"] if r["failed"] > max(20, r["total"] // 20) else 0   # 몇 종목 실패는 정상 (다음 달 다시)
    elif cmd == "consensus-batch":
        from .consensus import collect_consensus_batch
        code = getattr(args, "code", None)
        codes = [c.strip() for c in code.split(",") if c.strip()] if code else None
        r = collect_consensus_batch(codes=codes, force=bool(getattr(args, "force", False)),
                                    limit=getattr(args, "limit", None))
        return r["failed"]
    elif cmd in ("disclosures", "disclosures-batch"):
        from .disclosures import collect_disclosures
        from .daily_batch import parse_date
        a = lambda k: getattr(args, k, None)  # noqa: E731  (all 에서 부를 땐 옵션 없음)
        try:
            frm = parse_date(a("from_date")) if a("from_date") else None
            to = parse_date(a("to_date")) if a("to_date") else None
        except ValueError:
            raise SystemExit("날짜 형식 오류: YYYYMMDD 또는 YYYY-MM-DD")
        codes = [c.strip() for c in a("code").split(",") if c.strip()] if a("code") else None
        r = collect_disclosures(map_limit=a("limit"), frm=frm, to=to, codes=codes,
                                force=bool(a("force")))
        print(f"[disclosures] 완료 — 공시 {r['saved']}건 저장 (매핑 {r['mapped']}종목, "
              f"요청 {r['calls']}회, {r['from']}~)")
    return 0  # 실패한 종목 수 (공시는 실패 시 예외)


def _job_done_today(job: str) -> bool:
    """해당 단계가 오늘(KST) 이미 전량 완료됐는지 → all 재실행 시 건너뛰기용.

    UTC 기준이던 것을 KST 로 바꿨다. UTC 날짜 경계는 09:00 KST = 장 시작
    시각이라, 09:05 에 한 번 완료되면 그날 나머지 실행이 전부 스킵됐다.

    일봉은 추가 조건이 있다: 확정 기준시각(20:05) 전에 끝난 실행은 '완료'로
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


def _kiwoom_batch(args) -> None:
    """키움 배치(daily-batch / investor-batch) 공통 실행.

    키움 배치는 유량제한을 나눠 쓰므로 잠금 하나(kiwoom_batch)로 동시에 하나만 돈다.
    실패 종목이 있으면 종료코드 1 (예약 실행이 감지하도록).
    """
    from .batchlock import BatchLocked, batch_lock
    from .daily_batch import parse_date
    try:
        code = getattr(args, "code", None)
        codes = [c.strip() for c in code.split(",") if c.strip()] if code else None
        frm = parse_date(args.from_date) if getattr(args, "from_date", None) else None
        to = parse_date(args.to_date) if getattr(args, "to_date", None) else None
    except ValueError:
        raise SystemExit("날짜 형식 오류: YYYYMMDD 또는 YYYY-MM-DD")
    if frm and to and frm > to:
        raise SystemExit(f"--from({frm}) 이 --to({to}) 보다 뒤입니다")
    from ..kiwoom.client import KiwoomClient
    try:
        with batch_lock("kiwoom_batch"):
            client = KiwoomClient()
            try:
                if args.cmd == "conditions-batch":
                    from .conditions import refresh_condition_list
                    n = refresh_condition_list(client)
                    print(f"[conditions] 완료 — 조건식 {n}개 (체크 상태는 유지)")
                    r = {"failed": 0}
                elif args.cmd == "master-batch":
                    from .master import collect_master
                    m = collect_master(client)
                    print(f"[master] 완료 — {m['saved']}종목 (거래정지 {m['suspended']}, "
                          f"상장폐지 삭제 {len(m['delisted'])})")
                    r = {"failed": 0}
                elif args.cmd == "daily-batch":
                    from .daily_batch import run_daily_batch
                    r = run_daily_batch(client, codes, frm, to, args.force, args.limit)
                elif args.cmd == "info-batch":
                    from .info_batch import run_info_batch
                    r = run_info_batch(client, codes, args.force, args.limit)
                elif args.cmd == "short-batch":
                    from .short_batch import run_short_batch
                    r = run_short_batch(client, codes, frm, args.force, args.limit)
                elif args.cmd == "market-snap":
                    from .market_snap import run_market_snap
                    r = run_market_snap(client)
                    if not r.get("saved"):
                        print(f"[snap] 저장 안 함 — {r.get('reason')}")
                elif args.cmd == "index-flow-batch":
                    from .index_flow import FLOW_DAYS, run_index_flow_batch
                    r = run_index_flow_batch(client, args.days or FLOW_DAYS, args.force)
                elif args.cmd == "investor-gross-batch":
                    from .investor_batch import run_investor_gross_batch
                    r = run_investor_gross_batch(client, codes, frm, args.force, args.limit)
                else:
                    from .investor_batch import run_investor_batch
                    r = run_investor_batch(client, codes, frm, args.force, args.limit)
            finally:
                client.close()
    except BatchLocked as e:
        raise SystemExit(str(e))
    if r.get("failed"):
        raise SystemExit(1)


def _user_cmd(args) -> None:
    """로그인 계정 관리. 비밀번호는 화면에 보이지 않게 두 번 입력받는다."""
    from ..web import auth
    if args.cmd == "user-list":
        users = auth.list_users()
        for u in users:
            print(f"{u['username']:20s} {u['role']:6s} {u['created_at'] or ''}")
        print(f"총 {len(users)}개")
    elif args.cmd == "user-set":
        import getpass
        pw = getpass.getpass(f"{args.username} 새 비밀번호: ")
        if len(pw) < 10:
            raise SystemExit("비밀번호는 10자 이상으로 하세요.")
        if pw != getpass.getpass("한 번 더: "):
            raise SystemExit("두 입력이 다릅니다.")
        created = auth.set_user(args.username, pw, args.role)
        print(f"{args.username}: {'생성' if created else '비밀번호·역할 변경 (기존 로그인은 풀림)'} — 역할 {args.role}")
    else:
        try:
            auth.delete_user(args.username)
        except ValueError as e:
            raise SystemExit(str(e))
        print(f"{args.username}: 삭제 (기존 로그인도 풀림)")


def _class_reset(args) -> None:
    from ..web import classify
    codes = [c.strip() for c in args.code.split(",") if c.strip()] if args.code else None
    if not (codes or args.since or args.all):
        raise SystemExit("대상을 정하세요: --code 005930,000660 · --since 2026-12-16 · --all")
    try:
        conn = db.connect()
    except Exception as e:
        raise SystemExit(str(e))
    try:
        try:
            rows = classify.reset_targets(conn, codes, args.since, args.manual)
        except ValueError:
            raise SystemExit(f"--since 형식은 YYYY-MM-DD: {args.since}")
        kept = 0 if args.manual else conn.execute(
            "SELECT COUNT(*) FROM stock_class WHERE manual=1").fetchone()[0]
        print(f"지울 분류 {len(rows)}종목" + (f" (사람이 고친 {kept}종목은 남김, 지우려면 --manual)" if kept else ""))
        for r in rows[:20]:
            print(f"  {r['code']} {r['name'] or ''}  {r['classified_at']}  {r['classified_by'] or ''}"
                  + ("  [사람]" if r["manual"] else ""))
        if len(rows) > 20:
            print(f"  … 외 {len(rows) - 20}종목")
        if not rows:
            return
        if not args.yes:
            print("확인만 했습니다. 지우려면 같은 명령에 --yes 를 붙이세요.")
            return
        n = classify.reset_class(conn, [r["code"] for r in rows])
        conn.commit()
        print(f"{n}종목 분류 지움 → 다음 'TRP 종목 분류' 때 다시 분류됩니다 (기록: stock_class_log)")
    finally:
        conn.close()


def main() -> None:
    ap = argparse.ArgumentParser(prog="trp-collector")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("initdb")
    sub.add_parser("token")
    sub.add_parser("master-batch")  # 종목마스터 배치 (신규상장 추가·거래정지 갱신·상폐 삭제)
    sub.add_parser("conditions-batch")  # 키움 조건검색식 목록 갱신 (WS, 체크 상태 유지)
    p_tw = sub.add_parser("turtle-watch")  # '터틀' 조건식 포착 기록 (키움 CNSRREQ·ka10095·ka90008 조회 전용 → turtle_captures)
    p_tw.add_argument("--force", action="store_true", help="장중 시간 확인 없이 지금 한 번 (점검용, 휴장이면 저장 안 함)")
    p_tw.add_argument("--dry-run", action="store_true", help="키움에서 받아 출력만, DB 안 씀 (휴장일 점검용)")
    p_tw.add_argument("--eod", action="store_true", help="장 마감 뒤 보충: 지금 결과를 마지막 장 날짜로 저장(포착 시각 모름)")
    p_db = sub.add_parser("daily-batch")  # 일봉 배치 (서버 예약 실행용)
    p_db.add_argument("--code", help="종목코드, 여러 개는 콤마 (예: 005930,000660)")
    p_db.add_argument("--from", dest="from_date", help="시작일 YYYYMMDD (포함)")
    p_db.add_argument("--to", dest="to_date", help="종료일 YYYYMMDD (포함, 기본=확정가능 최신일)")
    p_db.add_argument("--force", action="store_true", help="이미 있어도 다시 받기")
    p_db.add_argument("--limit", type=int, default=None, help="앞 N종목만 (테스트용)")
    p_ib = sub.add_parser("investor-batch")  # 투자자별 매매동향 배치 (서버 예약 실행용)
    p_ib.add_argument("--code", help="종목코드, 여러 개는 콤마")
    p_ib.add_argument("--from", dest="from_date", help="시작일 YYYYMMDD (기본: 증분, 신규 종목은 90일)")
    p_ib.add_argument("--force", action="store_true", help="이미 있어도 다시 받기")
    p_ib.add_argument("--limit", type=int, default=None, help="앞 N종목만 (테스트용)")
    p_ig = sub.add_parser("investor-gross-batch")  # 주체별 매수·매도 금액 (주도섹터 관련 종목만)
    p_ig.add_argument("--code", help="종목코드, 여러 개는 콤마 (기본: 테마 관련 종목)")
    p_ig.add_argument("--from", dest="from_date", help="시작일 YYYYMMDD (기본: 증분, 신규 종목은 90일)")
    p_ig.add_argument("--force", action="store_true", help="이미 있어도 다시 받기")
    p_ig.add_argument("--limit", type=int, default=None, help="앞 N종목만 (테스트용)")
    p_bk = sub.add_parser("db-backup")  # DB 백업 (온라인 백업 → gzip, 최근 N개 보관)
    p_bk.add_argument("--keep", type=int, default=None, help="보관 개수 (기본 TRP_BACKUP_KEEP=2)")
    p_sec = sub.add_parser("sector-batch")  # 주도섹터: 키움 테마 스냅숏(조회 전용) + 지수 + 계산
    p_sec.add_argument("--no-snapshot", action="store_true", help="키움 테마 스냅숏 건너뛰기")
    sub.add_parser("user-list")  # 계정 목록
    p_us = sub.add_parser("user-set")  # 계정 생성 / 비밀번호·역할 변경 (비밀번호는 입력창)
    p_us.add_argument("username")
    p_us.add_argument("--role", default="admin", choices=("admin", "paid", "free"))
    p_ud = sub.add_parser("user-del")  # 계정 삭제 (마지막 관리자는 불가)
    p_ud.add_argument("username")
    p_mt = sub.add_parser("mcp-token")  # claude.ai 커넥터용 MCP 주소 발급(재발급 = 이전 주소 무효)
    p_mt.add_argument("username", nargs="?")
    p_mt.add_argument("--list", action="store_true", help="발급 현황(마지막 사용 시각)만 보기")
    p_mt.add_argument("--revoke", action="store_true", help="발급하지 않고 기존 주소만 끊기")
    p_ib2 = sub.add_parser("info-batch")  # 기본정보 배치 (ka10001, 5일에 한 바퀴 분산)
    p_ib2.add_argument("--code", help="종목코드, 여러 개는 콤마")
    p_ib2.add_argument("--force", action="store_true", help="오늘 받았어도 다시 받기")
    p_ib2.add_argument("--limit", type=int, default=None, help="앞 N종목만 (테스트용)")
    p_sb = sub.add_parser("short-batch")  # 공매도 배치 (ka10014, 서버 예약 실행용)
    p_sb.add_argument("--code", help="종목코드, 여러 개는 콤마")
    p_sb.add_argument("--from", dest="from_date", help="시작일 YYYYMMDD (기본: 증분, 신규 종목은 90일)")
    p_sb.add_argument("--force", action="store_true", help="이미 있어도 다시 받기")
    p_sb.add_argument("--limit", type=int, default=None, help="앞 N종목만 (테스트용)")
    p_pb = sub.add_parser("period-build")  # 주봉·월봉 재생성 (일봉에서 계산, 키 불필요)
    p_pb.add_argument("--code", help="종목코드, 여러 개는 콤마 (기본: 전종목)")
    p_disc = sub.add_parser("disclosures-batch")  # DART 공시 배치 (키 불필요)
    p_disc.add_argument("--code", help="종목코드, 여러 개는 콤마 (그 종목만 매핑·저장)")
    p_disc.add_argument("--from", dest="from_date", help="시작일 YYYYMMDD (기본: 마지막 수집일)")
    p_disc.add_argument("--to", dest="to_date", help="종료일 YYYYMMDD (기본: 오늘)")
    p_disc.add_argument("--force", action="store_true", help="마지막 수집일 무시, 90일 전부 다시")
    p_disc.add_argument("--limit", type=int, default=None, help="회사코드 매핑을 앞 N종목만 (테스트용)")
    p_con = sub.add_parser("consensus-batch")  # 컨센서스 배치 (토글 on 종목만)
    p_con.add_argument("--code", help="종목코드, 여러 개는 콤마 (토글과 무관하게 그 종목)")
    p_con.add_argument("--force", action="store_true", help="오늘 받았어도 다시 받기")
    p_con.add_argument("--limit", type=int, default=None, help="앞 N종목만 (테스트용)")
    p_rep = sub.add_parser("reports-batch")  # 증권사 리포트 배치 (토글 on 종목만)
    p_rep.add_argument("--code", help="종목코드, 여러 개는 콤마 (토글과 무관하게 그 종목)")
    p_rep.add_argument("--force", action="store_true", help="오늘 받았어도 다시 받기")
    p_rep.add_argument("--limit", type=int, default=None, help="앞 N종목만 (테스트용)")
    p_if = sub.add_parser("index-flow-batch")  # 코스피·코스닥 시장 수급 (키움 ka10051 → index_flows, 저녁 배치 '지수' 다음)
    p_if.add_argument("--days", type=int, default=None)
    p_if.add_argument("--force", action="store_true")
    sub.add_parser("market-snap")  # 마감 뒤 시장 저장 (마감 점검 재료, 평일 15:50 trp-snap.timer — 키움 ka10095·ka10051 읽기 전용 + 네이버 지수)
    p_nx = sub.add_parser("probe-nxt")  # KRX·NXT·통합(_NX·_AL) 가격 비교 점검 (tools/probe_nxt.py, 읽기 전용)
    p_nx.add_argument("code", nargs="?", default="005930")
    p_nx.add_argument("--secs", type=int, default=15, help="실시간 체결 받는 초")
    p_lc = sub.add_parser("levels-check")  # 가격선 재료 점검: 수정주가(DB·키움 ka10081 읽기 전용)·카드 선 거리·폭·밸류 재료 (tools/levels_check.py, 저장 안 함)
    p_lc.add_argument("--code")
    p_lc.add_argument("--no-kiwoom", action="store_true")
    p_lc.add_argument("--days", type=int, default=750)
    p_lc.add_argument("--max-kiwoom", type=int, default=40)
    p_pbs = sub.add_parser("probe-base")  # 수정주가 감지가 읽는 ka10095 기준가 칸 확인 (tools/probe_base.py, 읽기 전용)
    p_pbs.add_argument("codes", nargs="?", default="")
    sub.add_parser("probe-market-flow")  # 코스피·코스닥 수급 출처 점검 (tools/probe_market_flow.py, 읽기 전용)
    p_ix = sub.add_parser("index-batch")  # 코스피·코스닥 지수 일봉(네이버) + 시장별 거래대금 합 (시장분석 지수 차트, 저녁 배치)
    p_ix.add_argument("--days", type=int, default=None, help="처음 받을 지수 일봉 수 (기본 2500 ≈ 10년)")
    p_ov = sub.add_parser("overview-batch")  # 네이버 기업개요 (종목 분류 재료, 매달)
    p_ov.add_argument("--code", help="종목코드, 여러 개는 콤마")
    p_ov.add_argument("--force", action="store_true", help="최근에 받았어도 다시 받기")
    p_ov.add_argument("--limit", type=int, default=None, help="앞 N종목만 (테스트용)")
    p_cu = sub.add_parser("class-undo-manual")  # 직접 고친 분류 → 마지막 AI 분류로 되돌림 + 사람이 추가한 안 쓰는 이름 끔. --yes 없으면 보기만
    p_cu.add_argument("--code", help="종목코드, 여러 개는 콤마 (없으면 직접 고친 종목 전부)")
    p_cu.add_argument("--yes", action="store_true", help="실제로 되돌림")
    p_cr = sub.add_parser("class-reset")  # 종목 분류 지우기 → 다음 분류 때 다시 (이름 사전은 그대로)
    p_cr.add_argument("--code", help="종목코드, 여러 개는 콤마")
    p_cr.add_argument("--since", help="이 날(KST, YYYY-MM-DD) 0시 이후에 분류된 것만")
    p_cr.add_argument("--all", action="store_true", help="분류 전부 (--code·--since 없이 쓸 때 필요)")
    p_cr.add_argument("--manual", action="store_true", help="사람이 고친 분류도 지움 (기본: 남김)")
    p_cr.add_argument("--yes", action="store_true", help="정말 지움 (없으면 대상만 보여 줌)")
    p_lb = sub.add_parser("levels-backtest")  # 가격대 성적표: 가격대 후보를 과거로 돌려 지킴·튕김 세기 (DB 읽기만)
    p_lb.add_argument("--code", help="종목코드, 여러 개는 콤마 (없으면 무작위 --sample 개)")
    p_lb.add_argument("--sample", type=int, default=150, help="무작위로 뽑을 종목 수 (기본 150)")
    p_lb.add_argument("--years", type=int, default=5, help="돌려 볼 기간(년, 기본 5)")
    p_lb.add_argument("--step", type=int, default=5, help="기준일 간격(거래일, 기본 5)")
    p_lb.add_argument("--seed", type=int, default=1, help="종목 뽑기 씨앗 (같으면 같은 종목)")
    p_pb = sub.add_parser("plan-backtest")  # 계획 백테스트: 위 1·아래 1·아래 2 선으로 사고팔았다면 (DB 읽기만)
    p_pb.add_argument("--code", help="종목코드, 여러 개는 콤마 (없으면 무작위 --sample 개)")
    p_pb.add_argument("--sample", type=int, default=150, help="무작위로 뽑을 종목 수 (기본 150)")
    p_pb.add_argument("--years", type=int, default=5, help="돌려 볼 기간(년, 기본 5)")
    p_pb.add_argument("--step", type=int, default=5, help="기준일 간격(거래일, 기본 5)")
    p_pb.add_argument("--seed", type=int, default=1, help="종목 뽑기 씨앗 (같으면 같은 종목)")
    p_fb = sub.add_parser("factor-backtest")  # 효과 백테스트: 모멘텀·52주 고점·단기 반전·거래 폭발·보조지표 (DB 읽기만)
    p_fb.add_argument("--years", type=int, default=9, help="돌려 볼 기간(년, 기본 9)")
    p_sb = sub.add_parser("signal-backtest")  # 신호 탭 신호가 난 뒤 초과 수익 (DB 읽기만)
    p_sb.add_argument("--years", type=int, default=5)
    p_lb = sub.add_parser("line-backtest")  # 매일 점검 판정 선: 계획 선 vs 이평선 사건 뒤 초과 수익 (DB 읽기만)
    p_lb.add_argument("--sample", type=int, default=150)
    p_lb.add_argument("--years", type=int, default=5)
    p_bt = sub.add_parser("backtest")  # 사건 백테스트 엔진 (가격선·1년 고저·신호·행동 규칙 → 같은 날 평균 대비, DB 읽기만 + 결과 backtest_runs)
    p_bt.add_argument("--sample", type=int, default=0, help="무작위 N종목만 (0 = 전 종목)")
    p_bt.add_argument("--years", type=int, default=10)
    p_bt.add_argument("--jobs", type=int, default=1, help="동시에 도는 작업 수 (서버 메모리 1GB → 1)")
    p_bt.add_argument("--only", default="", help="lines,hl,signals,actions,pullback 중 일부 (없으면 전부)")
    p_bt.add_argument("--min-cap", type=int, default=0, help="그날 시총(지금 상장주식수 × 그날 종가)이 이 억 이상인 날만 (0 = 전부)")
    p_bt.add_argument("--split-all", action="store_true", help="판정과 상관없이 모든 사건을 나눔별로 출력")
    p_bs = sub.add_parser("backtest-show")  # 저장된 사건 백테스트 결과 다시 보기 (없으면 가장 최근)
    p_bs.add_argument("--id", type=int)
    p_bs.add_argument("--split-all", action="store_true")
    p_bs.add_argument("--list", action="store_true", help="실행 목록")
    p_bs.add_argument("--key", default="", help="이 글자가 든 사건은 나눔별로 (콤마로 여러 개, 예: '최대거래 양봉,신저가')")
    p_pr = sub.add_parser("plan-realign")  # 카드 계획 가격선을 지금 가격으로 다시 맞춤 (예전 역할 계획 → 위 2·위 1·아래 1·아래 2)
    p_pr.add_argument("--code", help="종목코드, 여러 개는 콤마 (없으면 모든 종목 카드)")
    p_pr.add_argument("--dry", action="store_true", help="바뀔 것만 보여 주고 저장 안 함")
    p_pr.add_argument("--crossed", action="store_true", help="종가가 넘은 선만 다시 고름 (저녁 배치 — 넘기 전 선은 plan.before 에 남김)")
    sub.add_parser("telegram-test")  # 텔레그램 시험 메시지 (.env TRP_TELEGRAM_TOKEN·TRP_TELEGRAM_CHAT_ID)
    for _tk in ("telegram-morning", "telegram-close", "telegram-weekly", "telegram-market"):   # 매일 점검 아침 · 마감 점검 · 주간 · 아침 시황
        sub.add_parser(_tk).add_argument("--dry", action="store_true", help="보내지 않고 화면에만 출력")
    sub.add_parser("batch-begin")  # 저녁 배치 시작 기록 (meta evening_started) — run_evening_batch 처음
    p_tb = sub.add_parser("telegram-batch")  # 저녁 배치 끝: 문제 있을 때만 텔레그램 한 통 (meta evening_done)
    p_tb.add_argument("--failed", default="", help="종료 코드가 0 이 아닌 단계(콤마)")
    p_tb.add_argument("--dry", action="store_true", help="보내지 않고 화면에만 출력")
    p_ta = sub.add_parser("telegram-alert")  # 하나짜리 작업 실패 한 통 (마감 뒤 시장 저장·백업 스크립트가 부름)
    p_ta.add_argument("what")
    p_ta.add_argument("--rc", type=int, default=1)
    p_ta.add_argument("--log")
    args = ap.parse_args()

    if args.cmd == "batch-begin":
        conn = db.connect()
        try:
            db.meta_set(conn, "evening_started", datetime.now().astimezone().isoformat(timespec="seconds"))
            conn.commit()
        finally:
            conn.close()
        print("저녁 배치 시작 기록")
        return
    if args.cmd in ("telegram-batch", "telegram-alert"):
        from .. import notify
        conn = db.connect()
        try:
            if args.cmd == "telegram-alert":
                text = notify.job_fail_text(args.what, args.rc, args.log)
            else:
                since = db.meta_get(conn, "evening_started")
                # collect_progress.updated_at 은 UTC ISO — 비교하려고 시작 시각을 UTC 로
                if since:
                    since = datetime.fromisoformat(since).astimezone(timezone.utc).isoformat()
                text = notify.batch_text(conn, since, [x for x in args.failed.split(",") if x])
                if not args.dry:
                    db.meta_set(conn, "evening_done", db.meta_get(conn, "evening_started") or "")
                    conn.commit()
        finally:
            conn.close()
        if not text:
            print("문제 없음 — 보내지 않음")
            return
        if getattr(args, "dry", False):
            print(text)
            return
        print(notify.send_quiet(text, "배치 알림"))
        return

    if args.cmd in ("telegram-test", "telegram-morning", "telegram-close", "telegram-weekly", "telegram-market"):
        from .. import notify
        mkey = None                       # 한 번만 보내는 기록 키 (아침 점검·주간)
        if args.cmd == "telegram-test":
            text = f"TRP Labs 시험 메시지 — 텔레그램 연결 성공 ({datetime.now():%Y-%m-%d %H:%M})"
        else:
            conn = db.connect(readonly=True)
            info = {}
            try:
                if args.cmd == "telegram-morning":
                    text = notify.morning_text(conn, info)
                elif args.cmd == "telegram-weekly":
                    text = notify.weekly_text(conn, info)
                else:
                    text = {"telegram-close": notify.close_text, "telegram-market": notify.market_text}[args.cmd](conn)
            finally:
                conn.close()
            # 매일 점검 아침: 마감 기준일마다 한 번만 (2026-12-26) — 새 점검이 없으면(휴일 다음 날 등) 안 보냄, 최근 거래일 점검이 없으면 경고는 보냄
            mkey = f"tele_daily_{info.get('base')}" if args.cmd == "telegram-morning" and info.get("base") and not info.get("stale") else None
            if args.cmd == "telegram-weekly" and info.get("end"):    # 주간: 주 마지막 거래일마다 한 번만
                mkey = f"tele_weekly_{info['end']}"
            if mkey and not args.dry:
                wc = db.connect()
                try:
                    sent = db.meta_get(wc, mkey)
                finally:
                    wc.close()
                if sent:
                    print(f"이미 보낸 점검({info['base']}, {sent}) — 보내지 않음")
                    return
        if text is None:
            print("보낼 기록 없음 — 보내지 않음")
            return
        if getattr(args, "dry", False):
            print(text)
            return
        try:
            notify.send(text)
        except RuntimeError as e:
            print(f"실패: {e}")
            sys.exit(1)
        if mkey:
            wc = db.connect()
            try:
                db.meta_set(wc, mkey, datetime.now().astimezone().isoformat(timespec="minutes"))
                wc.commit()
            finally:
                wc.close()
        print("보냄" if args.cmd == "telegram-test" else f"보냄 ({len(text)}자)")
        return

    if args.cmd == "initdb":
        db.init_db()
        from .. import settings
        print(f"DB 초기화/마이그레이션 완료: {settings.DB_PATH}")
        return

    db.init_db()

    # 리포트(navercomp)·공시(DART)는 키움과 무관 → 키움 클라이언트 없이 실행
    if args.cmd in ("reports-batch", "consensus-batch", "disclosures-batch", "overview-batch"):
        from .batchlock import BatchLocked, batch_lock
        from .consensus import ConsensusSourceError
        from .disclosures import DartError
        from .reports import ReportSourceError
        try:
            with batch_lock(args.cmd.replace("-", "_")):
                failed = _run_external(args.cmd, args)
        except BatchLocked as e:
            raise SystemExit(str(e))
        except (DartError, ReportSourceError, ConsensusSourceError) as e:
            raise SystemExit(f"[{args.cmd}] 실패: {e}")
        if failed:
            raise SystemExit(1)
        return

    if args.cmd == "probe-base":
        from tools.probe_base import main as pb_main
        pb_main([args.codes])
        return
    if args.cmd == "levels-check":
        from tools.levels_check import main as lc_main
        lc_main((["--code", args.code] if args.code else []) + (["--no-kiwoom"] if args.no_kiwoom else [])
                + ["--days", str(args.days), "--max-kiwoom", str(args.max_kiwoom)])
        return
    if args.cmd == "probe-nxt":
        from tools.probe_nxt import main as nxt_main
        nxt_main([args.code, "--secs", str(args.secs)])
        return

    if args.cmd == "probe-market-flow":
        from tools.probe_market_flow import main as probe_main
        probe_main()
        return

    if args.cmd == "index-batch":
        from .batchlock import BatchLocked, batch_lock
        from .index import INDEX_DAYS, collect_index
        try:
            with batch_lock("index_batch"):
                collect_index(args.days or INDEX_DAYS)
        except BatchLocked as e:
            raise SystemExit(str(e))
        except Exception as e:
            raise SystemExit(f"[index-batch] 실패: {e}")
        return

    if args.cmd == "levels-backtest":
        from . import levels_backtest as lb
        codes = [c.strip() for c in args.code.split(",") if c.strip()] if args.code else None
        print(lb.report(lb.run(codes, args.sample, args.years, args.step, args.seed)))
        return

    if args.cmd == "plan-backtest":
        from . import plan_backtest as pb
        codes = [c.strip() for c in args.code.split(",") if c.strip()] if args.code else None
        print(pb.report(pb.run(codes, args.sample, args.years, args.step, args.seed)))
        return

    if args.cmd == "factor-backtest":
        from . import factor_backtest as fb
        print(fb.report(fb.run(args.years)))
        return

    if args.cmd == "signal-backtest":
        from . import signal_backtest
        print(signal_backtest.report(signal_backtest.run(years=args.years)))
        return

    if args.cmd == "line-backtest":
        from . import line_backtest
        print(line_backtest.report(line_backtest.run(sample=args.sample, years=args.years)))
        return

    if args.cmd == "backtest":
        from . import event_backtest as eb
        parts = tuple(x.strip() for x in args.only.split(",") if x.strip()) or eb.PARTS
        print(eb.report(eb.run(sample=args.sample, years=args.years, jobs=args.jobs, parts=parts,
                                cap_min=args.min_cap), split_all=args.split_all))
        return

    if args.cmd == "backtest-show":
        import json as _json
        from . import event_backtest as eb
        with db.connect() as bc:
            eb.ensure(bc)
            if args.list:
                for r in bc.execute("SELECT id, name, made_at, data_from, data_to, codes, seconds FROM backtest_runs ORDER BY id DESC LIMIT 30"):
                    print(f"#{r[0]} {r[2]} {r[1]} · {r[5]}종목 · {r[3]}~{r[4]} · {r[6]}초")
                return
            r = bc.execute("SELECT path, id FROM backtest_runs WHERE id=?" if args.id else
                           "SELECT path, id FROM backtest_runs ORDER BY id DESC LIMIT 1", (args.id,) if args.id else ()).fetchone()
        if not r:
            print("저장된 백테스트 없음")
            return
        with open(r[0], encoding="utf-8") as fp:
            bo = _json.load(fp)
            bo["id"], bo["path"] = r[1], r[0]
            print(eb.report(bo, split_all=args.split_all,
                            keys=[x.strip() for x in args.key.split(",") if x.strip()]))
        return

    if args.cmd == "plan-realign":
        from ..web import plan as plan_mod
        from .batchlock import BatchLocked, batch_lock
        codes = [c.strip() for c in args.code.split(",") if c.strip()] if args.code else None
        track = args.crossed and not args.dry and not codes      # 저녁 배치 단계 = 설정 배치 현황에 기록
        try:
            with batch_lock("plan_realign_batch"):
                if track:
                    with db.connect() as pc:
                        db.progress_set(pc, "plan_realign", phase="running", done=0, total=0, message="카드 계획 선 확인 중")
                try:
                    out = plan_mod.realign_all(dry=args.dry, codes=codes, crossed_only=args.crossed)
                except Exception as e:
                    if track:
                        with db.connect() as pc:
                            db.progress_set(pc, "plan_realign", phase="error", message=str(e)[:200])
                    raise
                msg = f"카드 {out['cards']}개 중 {out['changed']}개 {'바뀔 예정(--dry)' if args.dry else '선 다시 맞춤'}"
                if track:
                    with db.connect() as pc:
                        db.progress_set(pc, "plan_realign", phase="done", done=out["cards"], total=out["cards"], message=msg)
        except BatchLocked as e:
            raise SystemExit(str(e))
        print(f"[plan-realign] {msg}")
        return

    if args.cmd == "class-reset":
        _class_reset(args)
        return
    if args.cmd == "class-undo-manual":
        from ..web import classify as cl
        conn = db.connect()
        try:
            plan = cl.undo_manual_plan(conn, [c.strip() for c in args.code.split(",")] if args.code else None)
            fmt = lambda x: "없음" if not x else f"{x['sector']} › {x['industry']} | " + ", ".join(   # noqa: E731
                f"{t['theme']}{'(핵심)' if t['level'] == 'core' else ''}" for t in x.get("themes") or [])
            if not plan:
                print("직접 고친 종목 없음")
            for p in plan:
                print(f"{p['name']}({p['code']})\n  지금   {fmt(p['now'])}\n  되돌림 {fmt(p['to']) if p['to'] else '되돌릴 AI 기록 없음 — 그대로 둠'}")
            terms = cl._unused_human_terms(conn) if not args.yes else []
            if not args.yes:
                print(f"\n되돌린 뒤 끌 이름(직접 추가, 쓰는 종목 없어지는 것)은 실행할 때 계산 — 지금 이미 안 쓰는 것: "
                      + (", ".join(t["name"] for t in terms) or "없음"))
                print("실제로 되돌리려면 --yes")
                return
            r = cl.undo_manual(conn, plan)
            print(f"되돌림 {r['restored']}종목 · 끈 이름 {', '.join(t['kind'] + ':' + t['name'] for t in r['terms_off']) or '없음'}")
        finally:
            conn.close()
        return

    if args.cmd == "db-backup":
        from .backup import KEEP, run_backup
        try:
            run_backup(args.keep if args.keep is not None else KEEP)
        except Exception as e:
            raise SystemExit(f"[backup] 실패: {e}")
        return

    if args.cmd == "sector-batch":
        from .batchlock import BatchLocked, batch_lock
        from ..web.sector import run_refresh
        try:
            with batch_lock("sector"):
                db_conn = db.connect()
                try:
                    db.progress_set(db_conn, "sector", phase="running", message="주도섹터 계산 중")
                    db_conn.commit()
                finally:
                    db_conn.close()
                res = run_refresh(snapshot=not args.no_snapshot)
                db_conn = db.connect()
                try:
                    db.progress_set(db_conn, "sector", phase="done", message=str(res.get("engine")))
                    db_conn.commit()
                finally:
                    db_conn.close()
                print(f"[sector-batch] 완료: {res}")
        except BatchLocked as e:
            raise SystemExit(str(e))
        except Exception as e:
            raise SystemExit(f"[sector-batch] 실패: {e}")
        return

    if args.cmd in ("user-list", "user-set", "user-del"):
        _user_cmd(args)
        return

    if args.cmd == "mcp-token":
        from ..web import mcp
        if args.list:
            rows = mcp.list_tokens()
            if not rows:
                print("발급된 MCP 주소 없음")
            for u, created, used in rows:
                print(f"{u}: 발급 {created or '-'} / 마지막 사용 {used or '아직 없음 (claude.ai 접속 기록 없음)'}")
            return
        if not args.username:
            raise SystemExit("아이디를 적어 주세요: mcp-token 아이디  (현황은 mcp-token --list)")
        if args.revoke:
            print(f"{args.username}: {'MCP 주소 끊음' if mcp.revoke_token(args.username) else '발급된 주소 없음'}")
            return
        try:
            token = mcp.issue_token(args.username)
        except ValueError as e:
            raise SystemExit(str(e))
        base = os.environ.get("TRP_PUBLIC_URL", "https://cantoluna3.cafe24.com").rstrip("/")
        print(f"{args.username} MCP 주소 (이전 주소는 무효, 다시 볼 수 없으니 바로 claude.ai 에 등록):")
        print(f"  {base}/mcp/{token}")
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

    if args.cmd == "turtle-watch":
        # 키움 배치 잠금은 쓰지 않는다 — 장중에만 돌고, 같은 서비스가 겹쳐 뜨는 건 systemd 가 막는다
        from ..kiwoom.client import KiwoomClient
        from .turtle import run_turtle_eod, run_turtle_watch
        client = KiwoomClient()
        try:
            if args.eod:
                r = run_turtle_eod(client)
                if r.get("skipped"):
                    print(f"[turtle] 보충 안 함 — {r['skipped']}")
                return
            r = run_turtle_watch(client, force=args.force, dry=args.dry_run)
        finally:
            client.close()
        if r.get("skipped") and (args.force or args.dry_run):
            print(f"[turtle] 건너뜀 — {r['skipped']}")
        elif args.force or args.dry_run:
            print(f"[turtle] 스냅숏 {r.get('snapshot')}종목, 새 포착 {r.get('new')}")
        return

    if args.cmd in ("master-batch", "conditions-batch", "daily-batch", "investor-batch",
                    "investor-gross-batch", "short-batch", "info-batch", "index-flow-batch", "market-snap"):
        _kiwoom_batch(args)
        return

    from ..kiwoom.client import KiwoomClient
    client = KiwoomClient()
    try:
        if args.cmd == "token":
            client.ensure_token()
            print("토큰 발급 성공")
    finally:
        client.close()


if __name__ == "__main__":
    main()
