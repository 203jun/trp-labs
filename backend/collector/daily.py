"""일봉 수집.

TR 두 개를 역할로 나눠 쓴다.
- ka10081 (종목별 일봉차트): **확정값의 출처.** 마감된 날짜는 항상 정확.
  종목당 1콜(600봉/페이지)이라 전종목 = 3,853콜 ≈ 16분.
- ka10095 (다종목 시세): 100종목/콜, 전종목 39콜 ≈ 52초. 응답의 cur_prc 는
  '현재가'다. 20:05(확정 기준시각) 이후에는 확정 종가와 일치하지만(실측 24/24
  OHLC·거래량 전부 일치), 장중에는 그 시점 스냅샷일 뿐이다.

따라서:
- 확정 기준시각 이후: ka10095 로 그날을 52초에 확정(is_final=1) + 표본 검증
- 장중: 저장하더라도 is_final=0 (잠정). 확정 패스가 나중에 덮어쓴다
- 결손 거래일(며칠 껐던 경우): 그 구간은 ka10095 로 못 받으므로 종목별 ka10081

저장은 UPSERT다. 확정값은 항상 덮어쓰고(수정주가 반영), 잠정값은 기존이 잠정일
때만 덮는다 → 확정된 종가가 장중 스냅샷으로 훼손되지 않는다.

수정주가 자동 감지(2026-12-30): 증분은 새 날짜만 받으므로 감자·병합·분할·권리락으로
키움이 과거 가격을 고쳐도 DB 의 옛 봉은 그대로 남는다(levels-check 로 5종목 확인).
키움 기준가(base_pric)는 정규장 종가라 DB·ka10081 종가(시간외 포함)와 평소에도 0.3~1% 다르다(probe-base 실측) →
기준가는 큰 변화(±10.5% 넘게 — 시간외 단일가 ±10% 밖 = 병합·분할·큰 무상증자)만 잡고,
작은 조정(권리락 등)은 ka10081 로 잡는다: 날마다 전 종목의 1/5 을 ka10081 한 쪽으로 받아 최근 확정 종가를 DB 와 비교(5거래일에 한 바퀴),
며칠 결손으로 종목별로 받을 때는 응답에 겹치는 옛 날짜도 비교. 다르면 그 종목만 처음부터 다시 받는다.
"""
from .. import db
from ..kiwoom import tr
from ..kiwoom.client import KiwoomClient
from . import session
from .indicators import update_daily_indicators

# 표본 검증: 확정 패스 후 이 개수만큼 ka10081 과 대조한다 (25콜 ≈ 7초)
VERIFY_SAMPLE = 25

# 수정주가 감지 (2026-12-30)
ADJ_TOL = 0.003       # ka10081 옛 종가가 DB 와 이만큼 넘게 다르면 과거 가격이 고쳐진 것
ADJ_BASE_TOL = 0.105  # 기준가(정규장 종가) vs DB 어제 종가(시간외 포함): 시간외 ±10% 밖이면 고쳐진 것
ADJ_JUMP = 0.31       # 기준가 칸이 없을 때: 종가가 DB 어제 종가 대비 ±31% 밖(가격제한폭 밖)
ADJ_ROTATE = 5        # 날마다 전 종목의 1/이 값 을 ka10081 로 대조 (5거래일에 한 바퀴)
ADJ_RECENT = 40       # 대조할 최근 확정 봉 수
ADJ_MAX = 60          # 한 번에 이보다 많이 걸리면 칸을 잘못 읽은 것으로 보고 다시 받지 않음(경고만)
_SIG_DOWN = {"4", "5"}  # 전일대비 기호: 1 상한·2 상승·3 보합·4 하한·5 하락

_UPSERT_SQL = (
    "INSERT INTO daily_bars"
    "(code,date,open,high,low,close,volume,trade_value,is_final) "
    "VALUES(?,?,?,?,?,?,?,?,?) "
    "ON CONFLICT(code,date) DO UPDATE SET "
    "open=excluded.open, high=excluded.high, low=excluded.low, "
    "close=excluded.close, volume=excluded.volume, "
    "trade_value=excluded.trade_value, is_final=excluded.is_final "
    # 확정값은 항상 덮어쓰고, 잠정값은 기존이 잠정일 때만 덮어쓴다
    "WHERE excluded.is_final=1 OR daily_bars.is_final=0"
)


def _price(v) -> int:
    return abs(tr.to_int(v))  # 키움 가격 필드는 +/- 부호가 붙는 경우가 있어 절대값 사용


def _base_of(r: dict) -> tuple[int, str]:
    """ka10095 한 줄의 오늘 기준가 (가격, 어느 칸). 못 구하면 (0, '')."""
    for k in ("base_pric", "base_prc", "std_pric"):
        b = _price(r.get(k))
        if b:
            return b, k
    c = _price(r.get("cur_prc"))
    if c and r.get("pred_pre") not in (None, ""):
        d = tr.to_int(r.get("pred_pre"))
        if d > 0 and str(r.get("pred_pre_sig") or "").strip() in _SIG_DOWN:
            d = -d
        return c - d, "cur_prc-pred_pre"
    return 0, ""


def _prev_close(conn, code: str, day: str) -> int:
    r = conn.execute("SELECT close FROM daily_bars WHERE code=? AND is_final=1 AND date<? "
                     "ORDER BY date DESC LIMIT 1", (code, day)).fetchone()
    return r["close"] if r else 0


def _old_mismatch(conn, code: str, rows: list, upto: str) -> str:
    """ka10081 응답 rows 중 upto 이하 날짜의 종가가 DB 확정 종가와 다르면 이유 문자열, 같으면 ''."""
    old = {x["date"]: x["close"] for x in conn.execute(
        "SELECT date, close FROM daily_bars WHERE code=? AND is_final=1 AND date<=? "
        "ORDER BY date DESC LIMIT ?", (code, upto, ADJ_RECENT))}
    for r in rows:
        d = str(tr.pick(r, tr.BAR_FIELDS["date"]) or "")[:8]
        c0 = _price(tr.pick(r, tr.BAR_FIELDS["close"]))
        if c0 and old.get(d) and abs(c0 / old[d] - 1) > ADJ_TOL:
            return f"{d} 종가 DB {old[d]:,} ≠ 키움 {c0:,}"
    return ""


def rotate_check(client: KiwoomClient, conn, codes: list[str], day: str, adjusted: dict) -> int:
    """오늘 차례인 1/ADJ_ROTATE 종목을 ka10081 한 쪽(최근 약 600봉)으로 받아 최근 확정 종가 대조. 대조한 종목 수."""
    from datetime import datetime
    k = datetime.strptime(day, "%Y%m%d").toordinal() % ADJ_ROTATE   # 평일 다섯 날이 서로 다른 몫
    part = [c for i, c in enumerate(codes) if i % ADJ_ROTATE == k and c not in adjusted]
    n = 0
    for i, code in enumerate(part, 1):
        try:
            payload, _, _ = client.request(tr.PATH_CHART, tr.TR_DAILY_CHART,
                                           {"stk_cd": code, "base_dt": day, "upd_stkpc_tp": "1"})
            why = _old_mismatch(conn, code, tr.pick_list(payload, tr.DAILY_LIST_KEYS), _prev(day))   # 오늘 봉은 표본 검증 몫
            n += 1
            if why:
                adjusted[code] = why
        except Exception as e:
            print(f"[daily] 수정주가 대조 실패 {code}: {e}")
        if i % 100 == 0:
            db.progress_set(conn, "daily", message=f"수정주가 대조 {i}/{len(part)}")
    print(f"[daily] 수정주가 대조(ka10081, {k + 1}/{ADJ_ROTATE}번째 몫): {n}종목")
    return n


def refetch_full(client: KiwoomClient, conn, code: str) -> int:
    """과거 가격이 고쳐진 종목: DB 에 있는 가장 오래된 날부터 ka10081 로 다시 받아 덮어씀 + 지표 다시 계산.
    (주봉·월봉은 일봉 배치 끝의 rebuild_all 이 다시 만든다)"""
    r = conn.execute("SELECT MIN(date) AS d FROM daily_bars WHERE code=?", (code,)).fetchone()
    first = r["d"] if r and r["d"] else ""
    n = collect_daily_one(client, conn, code, refetch_from=first or None)
    conn.execute("DELETE FROM indicators_daily WHERE code=?", (code,))
    conn.commit()
    update_daily_indicators(conn, code)
    return n


def fix_adjusted(client: KiwoomClient, conn, found: dict) -> list[str]:
    """found = {code: 이유}. 다시 받은 종목 목록. 너무 많으면 경고만."""
    if not found:
        return []
    if len(found) > ADJ_MAX:
        print(f"[daily] 수정주가 의심 {len(found)}종목 — {ADJ_MAX}개 초과라 기준가 칸을 잘못 읽은 것으로 보고 "
              f"다시 받지 않음 (예: {', '.join(f'{c} {w}' for c, w in list(found.items())[:5])})")
        return []
    done = []
    for code, why in found.items():
        try:
            n = refetch_full(client, conn, code)
            done.append(code)
            print(f"[daily] 수정주가 다시 받음 {code}: {why} → {n}봉")
        except Exception as e:
            print(f"[daily] 수정주가 다시 받기 실패 {code}: {e}")
    return done


def _ohlc(open_v, high_v, low_v, close_v, volume: int) -> tuple:
    """거래가 없던 종목의 시/고/저 0 을 종가로 메운다.

    ka10095 는 무거래 종목의 open/high/low 를 0 으로 준다. 그대로 저장하면
    캔들이 0까지 늘어지고 ATR(고-저)이 종가만큼 튄다. 무거래일은
    O=H=L=C(기준가) 로 두는 것이 차트·지표 양쪽에 맞다.
    """
    o, h, l, c = (_price(open_v), _price(high_v), _price(low_v),
                  _price(close_v))
    if c and (not o or not h or not l):
        o = o or c
        h = h or c
        l = l or c
    return o, h, l, c


def _save_bar(conn, code: str, date: str, o: int, h: int, l: int, c: int,
              volume: int, trade_value_mn: int, is_final: bool) -> int:
    """일봉 1건 UPSERT. 실제 반영된 행 수 반환."""
    cur = conn.execute(_UPSERT_SQL, (
        code, date, o, h, l, c, volume,
        # trde_prica 는 백만원 단위 → 원 단위로 환산 저장 (실측 검증됨)
        trade_value_mn * 1_000_000, 1 if is_final else 0))
    return cur.rowcount


# ---------- 종목별 (ka10081) ----------

def collect_daily_one(client: KiwoomClient, conn, code: str,
                      base_dt: str = "", refetch_from: str | None = None,
                      adjusted: dict | None = None) -> int:
    """한 종목의 일봉을 수집. 저장/갱신 건수 반환.

    refetch_from(YYYYMMDD, 포함) 이 주어지면 그 날짜 이후는 이미 저장돼 있어도
    다시 받아 덮어쓴다(확정·복구용).
    """
    row = conn.execute(
        "SELECT MAX(date) AS d FROM daily_bars WHERE code=?", (code,)).fetchone()
    last_date = row["d"] or ""

    # floor 이하 날짜는 이미 확정된 것으로 보고 건드리지 않는다(쓰기량 절약).
    if refetch_from:
        floor = _prev(refetch_from)
    elif not last_date:
        floor = ""  # 최초 백필: 전체 이력
    else:
        # 확정 지점 이후는 늘 다시 받는다. 장중에 잠정으로 박힌 봉과
        # 권리락 수정주가 변경이 그래야 따라온다.
        floor = min(last_date, session.final_through(conn))

    def stop_fn(page_rows: list) -> bool:
        # 페이지의 가장 오래된 봉이 확정 범위에 들어오면 중단 (응답은 최신→과거 순)
        if not floor or floor == "00000000":
            return False
        oldest = tr.pick(page_rows[-1], tr.BAR_FIELDS["date"])
        return bool(oldest) and str(oldest)[:8] <= floor

    if not base_dt:
        base_dt = session.today_kst()
    body = {"stk_cd": code, "base_dt": base_dt, "upd_stkpc_tp": "1"}
    rows = client.request_all(tr.PATH_CHART, tr.TR_DAILY_CHART, body,
                              tr.DAILY_LIST_KEYS, stop_fn=stop_fn)

    today = session.today_kst()
    past_cutoff = session.is_past_cutoff()
    saved = 0
    for r in rows:
        date = tr.pick(r, tr.BAR_FIELDS["date"])
        if not date:
            continue
        date = str(date)[:8]
        if floor and date <= floor:
            continue  # 이미 확정된 과거분 — 다시 쓰지 않는다 (아래에서 수정주가 대조만)
        # 오늘 봉은 확정 기준시각 전에는 잠정이다. 과거 날짜는 항상 확정.
        is_final = date < today or past_cutoff
        volume = tr.to_int(tr.pick(r, tr.BAR_FIELDS["volume"]))
        o, h, l, c = _ohlc(tr.pick(r, tr.BAR_FIELDS["open"]),
                           tr.pick(r, tr.BAR_FIELDS["high"]),
                           tr.pick(r, tr.BAR_FIELDS["low"]),
                           tr.pick(r, tr.BAR_FIELDS["close"]), volume)
        if not c:
            continue
        saved += _save_bar(
            conn, code, date, o, h, l, c, volume,
            tr.to_int(tr.pick(r, tr.BAR_FIELDS["trade_value"])), is_final)
    if adjusted is not None and code not in adjusted and floor:
        # 겹치는 옛 날짜의 키움(수정주가) 종가가 DB 와 다르면 과거 가격이 고쳐진 것
        why = _old_mismatch(conn, code, [r for r in rows if str(tr.pick(r, tr.BAR_FIELDS["date"]) or "")[:8] <= floor], floor)
        if why:
            adjusted[code] = why
    if saved:
        conn.commit()
        update_daily_indicators(conn, code)
    return saved


# ---------- 다종목 (ka10095) ----------

def _bulk_pass(client: KiwoomClient, conn, codes: list[str], is_final: bool,
               expect_day: str, job_label: str = "daily") -> dict:
    """전종목을 100개씩 묶어 ka10095 로 받아 저장.

    expect_day 와 응답의 dt 가 다르면 **한 행도 쓰지 않고** 중단한다.
    ka10095 는 '현재 세션 또는 직전 세션'을 주므로, 확정하려는 날짜와
    다른 날을 받아 쓰면 장중 스냅샷이 종가로 박히는 원래 버그가 재현된다.

    반환: {"day", "written", "missing", "aborted"}
    """
    total = len(codes)
    day = ""
    written = 0
    touched: list[str] = []
    got: set[str] = set()
    adjusted: dict = {}
    base_key = ""
    for i in range(0, total, tr.MULTI_QUOTE_MAX):
        batch = codes[i:i + tr.MULTI_QUOTE_MAX]
        payload, _, _ = client.request(
            tr.PATH_STKINFO, tr.TR_MULTI_QUOTE, {"stk_cd": "|".join(batch)})
        rows = payload.get(tr.MULTI_QUOTE_KEY, [])
        if not day:
            for r in rows:  # 첫 배치에서 응답 날짜 확인 (쓰기 전에)
                d = str(r.get("dt") or "")[:8]
                if len(d) == 8:
                    day = d
                    break
            if day and expect_day and day != expect_day:
                print(f"[daily] ka10095 응답일 {day} != 대상 {expect_day} "
                      f"→ 저장하지 않고 중단")
                return {"day": day, "written": 0, "missing": [],
                        "aborted": True}
        for r in rows:
            code = (r.get("stk_cd") or "").strip()
            date = str(r.get("dt") or "")[:8]
            if not code or len(date) != 8:
                continue
            got.add(code)
            volume = tr.to_int(r.get("trde_qty"))
            o, h, l, c = _ohlc(r.get("open_pric"), r.get("high_pric"),
                               r.get("low_pric"), r.get("cur_prc"), volume)
            if not c:
                continue  # 값 없음(거래정지 등) 스킵
            if is_final:      # 수정주가 감지: 오늘 기준가 ≠ DB 어제 종가
                prev = _prev_close(conn, code, date)
                b, k = _base_of(r)
                base_key = base_key or k
                if prev and b and abs(b / prev - 1) > ADJ_BASE_TOL:
                    adjusted[code] = f"기준가 {b:,} ≠ DB 어제 종가 {prev:,}"
                elif prev and not b and abs(c / prev - 1) > ADJ_JUMP:
                    adjusted[code] = f"종가 {c:,} ÷ DB 어제 종가 {prev:,} = {c / prev:.2f}배"
            n = _save_bar(conn, code, date, o, h, l, c, volume,
                          tr.to_int(r.get("trde_prica")), is_final)
            if n:
                written += n
                touched.append(code)
        conn.commit()
        db.progress_set(conn, job_label, done=min(i + len(batch), total),
                        total=total)
    # 새로/다시 들어간 봉이 있는 종목만 지표 증분 갱신
    for code in touched:
        try:
            update_daily_indicators(conn, code)
        except Exception as e:
            print(f"[daily] {code} 지표 실패: {e}")
    if is_final:
        print(f"[daily] 수정주가 감지: 기준가 칸 {base_key or '없음 (±31% 변화로만 봄)'} · 의심 {len(adjusted)}종목")
    return {"day": day, "written": written, "aborted": False,
            "missing": [c for c in codes if c not in got], "adjusted": adjusted}


# ---------- 확정 패스 ----------

def _verify_sample(client: KiwoomClient, conn, day: str,
                   codes: list[str]) -> list[str]:
    """확정된 day 의 값을 ka10081 과 대조. 불일치 종목코드 목록 반환."""
    step = max(1, len(codes) // VERIFY_SAMPLE)
    sample = codes[::step][:VERIFY_SAMPLE]
    bad = []
    for code in sample:
        row = conn.execute(
            "SELECT open,high,low,close,volume FROM daily_bars "
            "WHERE code=? AND date=?", (code, day)).fetchone()
        if not row:
            continue
        payload, _, _ = client.request(
            tr.PATH_CHART, tr.TR_DAILY_CHART,
            {"stk_cd": code, "base_dt": day, "upd_stkpc_tp": "1"})
        for r in tr.pick_list(payload, tr.DAILY_LIST_KEYS):
            if str(tr.pick(r, tr.BAR_FIELDS["date"]) or "")[:8] != day:
                continue
            volume = tr.to_int(r.get("trde_qty"))
            api = _ohlc(r.get("open_pric"), r.get("high_pric"),
                        r.get("low_pric"), r.get("cur_prc"), volume) + (volume,)
            if tuple(row) != api:
                bad.append(code)
                print(f"[daily-verify] {code} {day} 불일치 DB={tuple(row)} "
                      f"API={api}")
            break
    return bad


def _codes(conn) -> list[str]:
    return [r["code"] for r in conn.execute(
        "SELECT code FROM stocks WHERE COALESCE(is_suspended,0)=0 ORDER BY code")]


def collect_daily_bulk(client: KiwoomClient, conn=None) -> dict:
    """일봉 증분의 진입점. 언제 실행돼도 빠진 종가를 남기지 않는다.

    1) 거래일 캘린더 갱신
    2) 미확정 거래일 목록 산출 (마지막 확정일 → 지금 확정 가능한 마지막 거래일)
    3) 미확정이 '확정가능 마지막 거래일' 하나뿐이면 ka10095 로 52초에 확정
       그 외(며칠 결손)엔 종목별 ka10081 로 그 구간 전체를 확정
    4) 표본 검증 후 daily_final_through 갱신
    5) 장중이면 오늘 봉을 잠정(is_final=0)으로 갱신
    """
    own = conn is None
    if own:
        conn = db.connect()
    try:
        session.refresh_trading_days(client, conn)
        codes = _codes(conn)
        total = len(codes)
        pending = session.pending_final_days(conn)
        db.progress_set(conn, "daily", phase="running", done=0, total=total,
                        message=f"미확정 거래일 {len(pending)}일")
        print(f"[daily] 미확정 거래일: {pending or '없음'}")

        confirmed_through = None
        adjusted: dict = {}
        refixed: list[str] = []
        if pending:
            last_day = pending[-1]
            if len(pending) == 1:
                # 흔한 경우: 오늘(또는 직전 거래일) 하나만 확정하면 됨 → 52초
                db.progress_set(conn, "daily",
                                message=f"{last_day} 확정 (다종목 ka10095)")
                res = _bulk_pass(client, conn, codes, is_final=True,
                                 expect_day=last_day)
                if res["aborted"]:
                    # ka10095 가 다른 날(예: 오늘 장중)을 주는 상황
                    # → 그 날짜는 종목별 ka10081 로 확정한다
                    print(f"[daily] {last_day} 은 ka10081 로 확정 "
                          f"(약 {total // 240 + 1}분)")
                    _chart_pass(client, conn, codes, last_day, adjusted)
                    confirmed_through = last_day
                else:
                    adjusted.update(res.get("adjusted") or {})
                    rotate_check(client, conn, codes, last_day, adjusted)
                    bad = _verify_sample(client, conn, last_day, codes)
                    fix = bad + res["missing"]
                    if fix:
                        print(f"[daily] 개별 보정 {len(fix)}종목 "
                              f"(표본불일치 {len(bad)}, 응답누락 {len(res['missing'])})")
                        for code in fix:
                            try:
                                collect_daily_one(client, conn, code,
                                                  refetch_from=last_day, adjusted=adjusted)
                            except Exception as e:
                                print(f"[daily] {code} 보정 실패: {e}")
                    # 표본이 대량 불일치면 신뢰 불가 → 전종목 ka10081 로 승격
                    if len(bad) > max(2, VERIFY_SAMPLE // 5):
                        print("[daily] 표본 불일치 과다 → 전종목 ka10081 확정으로 승격")
                        _chart_pass(client, conn, codes, last_day, adjusted)
                    confirmed_through = last_day
            else:
                # 며칠 결손: ka10095 는 최신일만 주므로 종목별 ka10081 필요
                print(f"[daily] 결손 {len(pending)}일({pending[0]}~{last_day}) "
                      f"→ 전종목 ka10081 확정 (약 {total // 240 + 1}분)")
                _chart_pass(client, conn, codes, pending[0], adjusted)
                confirmed_through = last_day

            if confirmed_through:
                session.set_final_through(conn, confirmed_through)
            refixed = fix_adjusted(client, conn, adjusted)

        # 장중이면 오늘 봉을 잠정으로 갱신 (차트에 오늘 캔들이 보이게)
        provisional = 0
        if session.in_session(conn):
            res = _bulk_pass(client, conn, codes, is_final=False,
                             expect_day=session.today_kst())
            provisional = res["written"]

        msg = (f"확정 {confirmed_through or '없음'}"
               + (f", 잠정 {provisional}종목" if provisional else "")
               + (f", 수정주가 다시 받음 {len(refixed)}종목({','.join(refixed[:5])}{'…' if len(refixed) > 5 else ''})" if refixed else ""))
        db.progress_set(conn, "daily", phase="done", done=total, total=total,
                        message=msg)
        print(f"[daily] {msg}")
        return {"confirmed_through": confirmed_through,
                "provisional": provisional, "adjusted": refixed}
    finally:
        if own:
            conn.close()


def _prev(day: str) -> str:
    """day 하루 전 (refetch_from 하한용, 거래일 아니어도 무해)."""
    from datetime import datetime, timedelta
    return (datetime.strptime(day, "%Y%m%d")
            - timedelta(days=1)).strftime("%Y%m%d")


def _chart_pass(client: KiwoomClient, conn, codes: list[str],
                refetch_from: str, adjusted: dict | None = None) -> int:
    """전종목 ka10081 확정 패스 (refetch_from 포함 이후 덮어쓰기). 종목당 1콜."""
    total = len(codes)
    ok = 0
    for i, code in enumerate(codes):
        try:
            if collect_daily_one(client, conn, code,
                                 refetch_from=refetch_from, adjusted=adjusted):
                ok += 1
        except Exception as e:
            print(f"[daily] {code} 확정 실패: {e}")
        if i % 100 == 0:
            db.progress_set(conn, "daily", done=i, total=total,
                            message=f"ka10081 확정 {i}/{total}")
    print(f"[daily] ka10081 확정 패스: {ok}/{total}종목 갱신")
    return ok
