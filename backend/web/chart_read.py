"""차트 사실 (2026-12-26): 매일 점검 '차트 풀이'의 재료. 이평선·거래량·수급·재료 반응을 서버가 계산해 평문 사실 목록으로.

AI(매일 점검)는 이 사실만으로 3~6문장 '차트 풀이'(chart_note)를 쓴다 — 예측이 아니라 지금 모양 설명.
조용한 날(AI 없음)은 화면이 이 사실 목록을 그대로 보여 준다. 저장 때 data.chart_facts 로 붙음(그날 것으로 남김).
사실 = {"key", "text"} — text 는 화면에 그대로 쓰는 문장.
"""
from datetime import date, timedelta

LOOK_CROSS = 10          # 골든·데드크로스: 최근 몇 거래일 안
LOOK_TURN = 5            # 이평 방향 전환: 최근 몇 거래일 안에 돌아섰나
SLOPE_GAP = 5            # 기울기 = 오늘 이평 vs 5거래일 전 이평
BIG_UP = 5.0             # 장대양봉 = +5% 이상 ...
BIG_VOL = 2.0            # ... 거래량 20일 평균 2배 이상
BIG_LOOK = 10            # 장대양봉 찾는 기간 (거래일)
EVENT_DAYS = 30          # 공시·리포트 반응: 최근 며칠(달력)


def _ma(xs: list, n: int, i: int):
    if i + 1 < n:
        return None
    return sum(xs[i + 1 - n:i + 1]) / n


def _md(ymd: str) -> str:
    return f"{int(ymd[4:6])}월 {int(ymd[6:8])}일"


def _won(v: float) -> str:
    v = float(v)
    if v >= 10000:
        m = v / 10000
        return f"{m:,.1f}만원".replace(".0만", "만") if m < 100 else f"{m:,.0f}만원"
    return f"{v:,.0f}원"


def _eok(mil: float) -> str:
    return f"{abs(mil) / 100:,.0f}억" if abs(mil) >= 100 else f"{abs(mil) * 100:,.0f}만원"


def _turns(cl: list, n: int, look: int) -> tuple | None:
    """n일선 기울기가 최근 look 거래일 안에 바뀌었으면 ('up'|'down', 그날 인덱스)."""
    last = len(cl) - 1

    def slope(i):
        a, b = _ma(cl, n, i), _ma(cl, n, i - SLOPE_GAP)
        return None if a is None or b is None else a - b
    for k in range(look):
        i = last - k
        s, s0 = slope(i), slope(i - 1)
        if s is None or s0 is None:
            return None
        if s > 0 >= s0:
            return "up", i
        if s < 0 <= s0:
            return "down", i
    return None


def _ma_facts(dates, cl, unit: str, ns: tuple, tag: str) -> list:
    out = []
    last = len(cl) - 1
    c = cl[last]
    for n in ns:
        m = _ma(cl, n, last)
        if m is None:
            continue
        t = _turns(cl, n, LOOK_TURN if unit == "일" else 2)
        if t:
            k, i = t
            where = _md(dates[i]) + ("" if unit == "일" else " 주")
            out.append({"key": f"{tag}turn{n}", "text": f"{n}{unit}선이 {'내려가다 위로' if k == 'up' else '오르다 아래로'} 돌아섰습니다({where}부터)."})
    # 종가가 이평 위로 올라섬 / 깨짐 (최근 며칠 안)
    for n in ns:
        m = _ma(cl, n, last)
        if m is None:
            continue
        side = c > m
        run = 0
        for i in range(last, max(n - 2, last - 60), -1):
            mi = _ma(cl, n, i)
            if mi is None or (cl[i] > mi) != side:
                break
            run += 1
        if run <= (3 if unit == "일" else 1):
            out.append({"key": f"{tag}side{n}", "text": f"종가가 {n}{unit}선({_won(m)}) {'위로 올라섰습니다' if side else '아래로 내려왔습니다'}"
                                                       f"({run}{'거래일' if unit == '일' else '주'}째)."})
    return out


def _cross_facts(dates, cl, a: int, b: int, unit: str, look: int, tag: str) -> list:
    last = len(cl) - 1
    for k in range(look):
        i = last - k
        x, y, x0, y0 = _ma(cl, a, i), _ma(cl, b, i), _ma(cl, a, i - 1), _ma(cl, b, i - 1)
        if None in (x, y, x0, y0):
            return []
        if x > y and x0 <= y0:
            return [{"key": f"{tag}gc{a}_{b}", "text": f"{_md(dates[i])}{'' if unit == '일' else ' 주'}에 {a}{unit}선이 {b}{unit}선을 위로 뚫었습니다(골든크로스)."}]
        if x < y and x0 >= y0:
            return [{"key": f"{tag}dc{a}_{b}", "text": f"{_md(dates[i])}{'' if unit == '일' else ' 주'}에 {a}{unit}선이 {b}{unit}선 아래로 내려갔습니다(데드크로스)."}]
    return []


def _arrangement(cl) -> dict | None:
    last = len(cl) - 1
    m = [_ma(cl, n, last) for n in (20, 60, 120)]
    if None in m:
        return None
    c = cl[last]
    if c > m[0] > m[1] > m[2]:
        return {"key": "arr", "text": "종가 위로 20·60·120일선이 차례로 놓인 정배열 — 오르는 흐름이 정리된 모양입니다."}
    if c < m[0] < m[1] < m[2]:
        return {"key": "arr", "text": "종가 위로 20·60·120일선이 차례로 쌓인 역배열 — 내리는 흐름이 정리된 모양입니다."}
    return None


def _big_candle(bars) -> list:
    """최근 BIG_LOOK 거래일 안 장대양봉 뒤: 거래가 줄며 몸통 절반 위에서 쉬는지 / 몸통 절반 아래로 밀렸는지."""
    last = len(bars) - 1
    for k in range(1, BIG_LOOK + 1):
        i = last - k
        if i < 21:
            break
        b, p = bars[i], bars[i - 1]
        if not p["close"] or not b["volume"]:
            continue
        chg = (b["close"] / p["close"] - 1) * 100
        v20 = [x["volume"] for x in bars[i - 20:i] if x["volume"]]
        if not v20:
            continue
        vx = b["volume"] / (sum(v20) / len(v20))
        if chg < BIG_UP or vx < BIG_VOL or b["close"] <= b["open"]:
            continue
        after = bars[i + 1:]
        half = (b["open"] + b["close"]) / 2
        av = sum(x["volume"] for x in after) / len(after)
        vr = av / b["volume"] * 100
        lowest = min(x["low"] for x in after)
        c = bars[last]["close"]
        head = f"{_md(b['date'])} 거래가 평소의 {vx:.1f}배 붙은 장대양봉(+{chg:.1f}%)이 있었습니다."
        if lowest >= half and vr <= 60:
            tail = f" 그 뒤 {len(after)}거래일 동안 거래가 그날의 {vr:.0f}% 수준으로 줄면서 몸통 절반({_won(half)}) 위에서 쉬고 있어 숨고르기 모양입니다."
        elif c < half:
            tail = f" 지금은 그 몸통 절반({_won(half)}) 아래로 밀려 그날 오른 몫을 많이 돌려줬습니다."
        else:
            tail = f" 그 뒤 거래는 그날의 {vr:.0f}% 수준이고, 한때 몸통 절반 아래까지 밀렸다가 지금은 그 위입니다."
        return [{"key": "big", "text": head + tail}]
    return []


def _volume_state(bars) -> list:
    v = [x["volume"] for x in bars if x["volume"]]
    if len(v) < 60:
        return []
    v5, v60 = sum(v[-5:]) / 5, sum(v[-60:]) / 60
    r = v5 / v60
    if r <= 0.5:
        return [{"key": "vol", "text": f"최근 5일 거래가 석 달 평균의 {r * 100:.0f}% 수준으로 말라 있습니다 — 사고팔려는 사람이 적은 상태입니다."}]
    if r >= 2:
        return [{"key": "vol", "text": f"최근 5일 거래가 석 달 평균의 {r:.1f}배로 크게 늘었습니다 — 관심이 몰리는 중입니다."}]
    return []


def _who_lifted(conn, code, bars) -> list:
    """최근 60거래일 저점 이후 오른 동안 외국인·기관·개인 순매수 합 (오른 폭 10% 이상일 때)."""
    seg = bars[-60:]
    if len(seg) < 10:
        return []
    li = min(range(len(seg)), key=lambda i: seg[i]["low"])
    lo = seg[li]
    c = seg[-1]["close"]
    up = (c / lo["low"] - 1) * 100 if lo["low"] else 0
    if up < 10 or li >= len(seg) - 3:
        return []
    r = conn.execute("SELECT COUNT(*) n, SUM(foreign_) f, SUM(institution) i, SUM(individual) p FROM investor_flows "
                     "WHERE code=? AND date>=? AND date<=?", (code, lo["date"], seg[-1]["date"])).fetchone()
    if not r or not r["n"]:
        return []
    parts = sorted([("외국인", r["f"] or 0), ("기관", r["i"] or 0), ("개인", r["p"] or 0)], key=lambda x: -x[1])
    buy = [f"{n} {_eok(v)}" for n, v in parts if v > 0]
    sell = [f"{n} {_eok(v)}" for n, v in parts if v < 0]
    t = f"{_md(lo['date'])} 저점({_won(lo['low'])})에서 {up:.0f}% 올라오는 동안 "
    if buy and sell:
        t += f"{', '.join(buy)}어치를 샀고 {', '.join(sell)}어치를 팔았습니다."
    elif buy:
        t += f"{', '.join(buy)}어치를 샀습니다."
    else:
        t += f"외국인·기관·개인 모두 팔았습니다({', '.join(sell)})."
    lead = parts[0][0]
    if parts[0][1] > 0:
        t += f" 이번 반등은 {lead}이 이끈 모양입니다."
    return [{"key": "who", "text": t}]


def _event_reaction(conn, code, bars, base) -> list:
    """최근 EVENT_DAYS 일 공시·리포트 사건(신호 분류 그대로) 뒤 주가: 그날 종가 대비 지금."""
    from . import signals as S
    cfg = S.settings(conn)
    end = bars[-1]["date"]
    lo = (date(int(end[:4]), int(end[4:6]), int(end[6:8])) - timedelta(days=EVENT_DAYS)).strftime("%Y%m%d")
    evs = S._disc_events(conn, code, base, cfg, lo, end) + S._report_events(conn, code, base, cfg, lo, end)
    evs = [e for e in evs if e["tone"] in ("good", "bad")]
    if not evs:
        return []
    closes = {b["date"]: b["close"] for b in bars}
    dates = [b["date"] for b in bars]
    out = []
    for e in sorted(evs, key=lambda e: (e.get("rank", 99), e["date"]))[:3]:
        d0 = next((d for d in dates if d >= e["date"]), None)     # 사건 날(주말이면 다음 거래일)
        if not d0 or d0 == end:
            continue
        i0 = dates.index(d0)
        p_before = bars[i0 - 1]["close"] if i0 > 0 else closes[d0]
        now = bars[-1]["close"]
        ch = (now / p_before - 1) * 100
        first = e["basis"].split("\n")[0]
        if e["key"].startswith("disc"):
            what = f"공시 '{first[:40]}'"
        else:                                   # 리포트: '증권사 · 제목 · 목표가 a → b' → 증권사 + 목표가 변화
            seg = [x.strip() for x in first.split("·")]
            tp = seg[-1].replace("목표가 ", "") if len(seg) > 2 and "목표가" in seg[-1] else ""
            what = f"{seg[0]} 리포트 {e['chip']}" + (f"({tp})" if tp else "")
        good = e["tone"] == "good"
        if good:
            sense = "아직 그 위에서 버티고 있습니다" if ch > 0 else "오른 몫을 다 돌려줘 재료가 힘을 잃은 모양입니다"
        else:
            sense = "그 뒤 더 밀렸습니다" if ch < 0 else "오히려 그 위로 올라와 악재를 소화한 모양입니다"
        out.append({"key": f"ev{len(out)}", "text": f"{_md(e['date'])} {what}{'(좋은 쪽)' if good else '(나쁜 쪽)'} — "
                                                  f"그 전날 종가보다 지금 {abs(ch):.1f}% {'높아' if ch >= 0 else '낮아'}, {sense}."})
    return out


def facts(conn, code: str, base: str | None) -> list[dict]:
    """차트 사실 목록 (중요한 순: 큰 봉·교차·방향 전환·이평 위아래·배열·누가 올렸나·재료 반응·거래)."""
    q = ("SELECT date, open, high, low, close, volume FROM daily_bars WHERE code=? AND is_final=1 "
         + ("AND date<=? " if base else "") + "ORDER BY date DESC LIMIT 260")
    bars = [dict(r) for r in conn.execute(q, (code, base) if base else (code,)).fetchall()][::-1]
    if len(bars) < 30:
        return []
    dates = [b["date"] for b in bars]
    cl = [b["close"] for b in bars]
    out = []
    out += _big_candle(bars)
    out += _cross_facts(dates, cl, 20, 60, "일", LOOK_CROSS, "d")
    out += _cross_facts(dates, cl, 5, 20, "일", 3, "d")
    out += _ma_facts(dates, cl, "일", (60, 120), "d")
    # 주봉 (period_bars W, 확정 주 + 진행 중 주)
    wq = ("SELECT date, close FROM period_bars WHERE code=? AND tf='W' " + ("AND date<=? " if base else "")
          + "ORDER BY date DESC LIMIT 130")
    w = conn.execute(wq, (code, base) if base else (code,)).fetchall()[::-1]
    if len(w) >= 30:
        wd, wc = [r["date"] for r in w], [r["close"] for r in w]
        out += _cross_facts(wd, wc, 20, 60, "주", 3, "w")
        out += [f for f in _ma_facts(wd, wc, "주", (20, 60), "w") if "turn" in f["key"]]
    a = _arrangement(cl)
    if a:
        out.append(a)
    try:
        out += _who_lifted(conn, code, bars)
    except Exception:          # noqa: BLE001 — 수급 표 없음 등
        pass
    try:
        out += _event_reaction(conn, code, bars, base)
    except Exception:          # noqa: BLE001
        pass
    out += _volume_state(bars)
    return out[:10]


def facts_text(fs: list[dict]) -> str:
    """매일 점검 {오늘데이터}에 넣는 줄."""
    if not fs:
        return ""
    return "\n".join(["\n## 차트 사실 (서버 계산 — chart_note 의 재료, 여기 없는 차트 이야기는 지어내지 않는다)"]
                     + [f"- {f['text']}" for f in fs])
