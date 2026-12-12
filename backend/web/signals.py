"""신호 — 대기 종목에 어떤 일이 났는지 (2026-12-12, 첫 신호 = 추세 4단계).

저장하지 않고 일봉으로 그때그때 계산한다(화면·새벽 매일 점검이 같은 함수). 저장하는 건 설정뿐:
`signal_settings` 한 줄 = 신호(또는 묶음) 하나 — 켜기(enabled)·기준 숫자(params JSON)·설명(note, 사람이 씀).
설정에 줄이 없으면 아래 DEFAULTS 를 쓴다.

추세 4단계 (와인스타인 단계 분석을 일봉·한국식 이평선으로):
  2단계 상승 = 종가 > 20일 > 60일 > 120일선 (정배열)
  4단계 하락 = 종가 < 20일 < 60일 < 120일선 (역배열)
  그 밖(혼조) = 52주(250일) 구간 위치가 50% 아래면 1단계 바닥, 이상이면 3단계 천장
  흔들림 방지: 새 단계가 2거래일 연속 나와야 바뀐 걸로 인정. 최근 5거래일 안에 바뀌었으면 '전환'으로 표시.
  대기 종목이 기준일에 단계가 바뀌면(전환 켜기) 매일 점검 대상이 된다 (daily.signal_targets).
  칩 색: 2단계 좋음(빨강) · 4단계 나쁨(파랑) · 1·3단계 중간(회색). 전환 칩은 바뀐 뒤 단계의 색.
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from .. import db

router = APIRouter()

STAGE_NAMES = {1: "1단계 바닥", 2: "2단계 상승", 3: "3단계 천장", 4: "4단계 하락"}
# 칩 색은 셋: good 좋음(빨강) · bad 나쁨(파랑) · mid 중간(회색)
STAGE_TONE = {1: "mid", 2: "good", 3: "mid", 4: "bad"}

# 묶음 → 기준 숫자 기본값
GROUP_PARAMS = {"trend": {"ma": [20, 60, 120], "confirm": 2, "split": 50, "range": 250, "recent": 5}}
PARAM_LABELS = {"ma": "이평선 (짧은·중간·긴)", "confirm": "바뀐 걸로 인정하는 연속 일수",
                "split": "1·3단계를 나누는 52주 구간 위치(%)", "range": "52주 구간 (거래일)",
                "recent": "전환을 표시하는 기간 (거래일)"}

# 신호 한 줄: key, 묶음, 칩 글자, 기준 글(숫자는 params 로 채움), 점검 대상 켜기가 있는지, 처음 설명
SIGNALS = [
    {"key": "stage1", "group": "trend", "tone": "mid", "chip": "1단계 바닥", "switch": False,
     "rule": "혼조(아래 2·4단계가 아님) + 52주 구간 위치 {split}% 아래",
     "note": "하락이 멈추고 바닥을 다지는 중. 2단계로 넘어가는지 지켜볼 구간."},
    {"key": "stage2", "group": "trend", "tone": "good", "chip": "2단계 상승", "switch": False,
     "rule": "종가 > {m1}일선 > {m2}일선 > {m3}일선 (정배열)",
     "note": "이평선이 위로 가지런한 상승 추세. 추세를 따라가기 좋은 구간."},
    {"key": "stage3", "group": "trend", "tone": "mid", "chip": "3단계 천장", "switch": False,
     "rule": "혼조(아래 2·4단계가 아님) + 52주 구간 위치 {split}% 이상",
     "note": "오르던 추세가 꺾이고 엉킴. 고점 근처에서 물량이 넘어가는지 볼 구간."},
    {"key": "stage4", "group": "trend", "tone": "bad", "chip": "4단계 하락", "switch": False,
     "rule": "종가 < {m1}일선 < {m2}일선 < {m3}일선 (역배열)",
     "note": "이평선이 아래로 가지런한 하락 추세. 바닥 신호 전까지는 기다리는 구간."},
    {"key": "stage_change", "group": "trend", "tone": "good", "chip": "1단계 → 2단계 · 12-10", "switch": True,
     "rule": "새 단계가 {confirm}거래일 연속 나오면 바뀐 걸로 인정, 최근 {recent}거래일 안의 전환을 표시. "
             "켜 두면 대기 종목은 바뀐 날 새벽 매일 점검 대상",
     "note": "단계가 바뀐 순간. 대기 종목에서 특히 1단계 → 2단계는 기다리던 전환."},
]
GROUPS = {"trend": "추세 4단계"}
_BY_KEY = {s["key"]: s for s in SIGNALS}


# ==================== 설정 ====================

def settings(conn) -> dict:
    """{key: {enabled, params, note, updated_by, updated_at}} — DB 줄 위에 기본값을 깐다."""
    out = {}
    for g, p in GROUP_PARAMS.items():
        out[g] = {"enabled": True, "params": json.loads(json.dumps(p)), "note": "", "updated_by": None, "updated_at": None}
    for s in SIGNALS:
        out[s["key"]] = {"enabled": True, "params": {}, "note": s["note"], "updated_by": None, "updated_at": None}
    try:
        rows = conn.execute("SELECT key, enabled, params, note, updated_by, updated_at FROM signal_settings").fetchall()
    except Exception:        # initdb 전 (표 없음)
        rows = []
    for r in rows:
        if r["key"] not in out:
            continue
        o = out[r["key"]]
        o["enabled"] = bool(r["enabled"])
        if r["params"]:
            try:
                o["params"].update(json.loads(r["params"]))
            except ValueError:
                pass
        if r["note"] is not None:
            o["note"] = r["note"]
        o["updated_by"], o["updated_at"] = r["updated_by"], r["updated_at"]
    return out


def _rule_text(sig: dict, params: dict) -> str:
    m = params["ma"]
    return sig["rule"].format(m1=m[0], m2=m[1], m3=m[2], **params)


def _check_params(group: str, p: dict) -> dict:
    base = dict(GROUP_PARAMS[group])
    out = {}
    for k, v in p.items():
        if k not in base:
            raise HTTPException(400, f"모르는 기준: {k}")
        out[k] = v
    if "ma" in out:
        ma = out["ma"]
        if not (isinstance(ma, list) and len(ma) == 3 and all(isinstance(x, int) for x in ma)
                and 2 <= ma[0] < ma[1] < ma[2] <= 240):
            raise HTTPException(400, "이평선은 짧은 < 중간 < 긴 순서의 정수 셋 (2~240)")
    lim = {"confirm": (1, 5), "split": (10, 90), "range": (60, 500), "recent": (1, 20)}
    for k, (lo, hi) in lim.items():
        if k in out and not (isinstance(out[k], int) and lo <= out[k] <= hi):
            raise HTTPException(400, f"{PARAM_LABELS[k]}: {lo}~{hi} 사이 정수")
    return out


# ==================== 추세 4단계 계산 ====================

def _raw_stage(c, m1, m2, m3, pos, split) -> int:
    if c > m1 > m2 > m3:
        return 2
    if c < m1 < m2 < m3:
        return 4
    return 1 if pos < split else 3


def stage(conn, code: str, base: str | None = None, cfg: dict | None = None) -> dict | None:
    """지금 단계와 최근 전환. 일봉이 모자라면(긴 이평선 + 여유) None.
    {stage, label, since(YYYY-MM-DD), changed: {from, from_label, date} | None, basis}"""
    p = (cfg or settings(conn))["trend"]["params"]
    m1n, m2n, m3n = p["ma"]
    conf, split, rng, recent = p["confirm"], p["split"], p["range"], p["recent"]
    look = 60                                   # 이만큼 거슬러 올라가 단계를 따라온다 (시작점 영향 줄이기)
    need = max(m3n, rng) + look
    q = ("SELECT date, high, low, close FROM daily_bars WHERE code=? AND is_final=1 "
         + ("AND date<=? " if base else "") + "ORDER BY date DESC LIMIT ?")
    bars = conn.execute(q, (code, base, need) if base else (code, need)).fetchall()[::-1]
    n = len(bars)
    if n < m3n + conf:
        return None
    closes = [b["close"] for b in bars]
    pre = [0]
    for c in closes:
        pre.append(pre[-1] + c)
    ma = lambda i, k: (pre[i + 1] - pre[i + 1 - k]) / k       # i 날까지 k 일 평균

    start = max(m3n - 1, n - look)
    cur, since, prev, changed_at, raws = None, None, None, None, []
    info = None
    for i in range(start, n):
        lo_i = max(0, i + 1 - rng)
        hi = max(b["high"] for b in bars[lo_i:i + 1])
        lo = min(b["low"] for b in bars[lo_i:i + 1])
        pos = (closes[i] - lo) / (hi - lo) * 100 if hi > lo else 50
        a, b_, c_ = ma(i, m1n), ma(i, m2n), ma(i, m3n)
        r = _raw_stage(closes[i], a, b_, c_, pos, split)
        raws.append(r)
        if cur is None:
            cur, since = r, bars[i]["date"]
        elif r != cur and len(raws) >= conf and all(x == r for x in raws[-conf:]):
            prev, cur, since, changed_at = cur, r, bars[i]["date"], i
        info = (closes[i], a, b_, c_, pos, r)
    c, a, b_, c_, pos, r = info
    rel = ">" if cur == 2 else "<" if cur == 4 else "·"
    basis = (f"종가 {c:,} {rel} {m1n}일선 {a:,.0f} {rel} {m2n}일선 {b_:,.0f} {rel} {m3n}일선 {c_:,.0f} · "
             f"52주 구간 {pos:.0f}%")
    if r != cur:
        basis += f" · 오늘만 보면 {STAGE_NAMES[r]} (아직 {conf}일 연속 아님)"
    changed = None
    if changed_at is not None and n - 1 - changed_at < recent:
        changed = {"from": prev, "from_label": STAGE_NAMES[prev], "date": _d(bars[changed_at]["date"])}
    return {"stage": cur, "label": STAGE_NAMES[cur], "since": _d(since), "changed": changed,
            "basis": basis, "as_of": _d(bars[-1]["date"])}


def _d(s):
    return f"{s[:4]}-{s[4:6]}-{s[6:]}" if s and len(s) == 8 else s


def chip_text(st: dict) -> str:
    if st["changed"]:
        return f"{st['changed']['from_label'][:3]} → {st['label']} · {st['changed']['date'][5:]}"
    return st["label"]


def stock_signals(conn, code: str, base: str | None = None, cfg: dict | None = None) -> dict:
    """화면용: 종목 하나의 신호 칩들 [{key, chip, note, basis}]."""
    cfg = cfg or settings(conn)
    st = stage(conn, code, base, cfg)
    if not st:
        return {"code": code, "stage": None, "chips": []}
    key = f"stage{st['stage']}"
    note = cfg[key]["note"]
    if st["changed"]:
        note = (cfg["stage_change"]["note"] + "\n" + note).strip()
    return {"code": code, "stage": st,
            "chips": [{"key": "stage_change" if st["changed"] else key, "chip": chip_text(st),
                       "tone": STAGE_TONE[st["stage"]], "note": note, "basis": st["basis"]}]}


def wait_targets(conn, base: str | None) -> list[dict]:
    """매일 점검에 넣을 대기 종목: 기준일에 단계가 바뀐 종목 (전환 켜기일 때만)."""
    cfg = settings(conn)
    if not cfg["stage_change"]["enabled"] or not base:
        return []
    out = []
    for r in conn.execute("SELECT code FROM stock_tier WHERE tier='wait'"):
        st = stage(conn, r["code"], base, cfg)
        if st and st["changed"] and st["changed"]["date"] == _d(base):
            out.append({"code": r["code"],
                        "reason": f"신호: 단계 전환 {st['changed']['from_label']} → {st['label']}"})
    return out


# ==================== API ====================

@router.get("/api/signals/settings")
def get_settings():
    conn = db.connect()
    try:
        cfg = settings(conn)
    finally:
        conn.close()
    groups = []
    for g, title in GROUPS.items():
        p = cfg[g]["params"]
        groups.append({
            "key": g, "title": title, "params": p,
            "param_labels": {k: PARAM_LABELS[k] for k in p},
            "updated_by": cfg[g]["updated_by"], "updated_at": cfg[g]["updated_at"],
            "signals": [{"key": s["key"], "chip": s["chip"], "tone": s["tone"], "rule": _rule_text(s, p), "switch": s["switch"],
                         "enabled": cfg[s["key"]]["enabled"], "note": cfg[s["key"]]["note"],
                         "updated_by": cfg[s["key"]]["updated_by"], "updated_at": cfg[s["key"]]["updated_at"]}
                        for s in SIGNALS if s["group"] == g]})
    return {"groups": groups}


@router.put("/api/signals/settings/{key}")
async def put_setting(key: str, request: Request):
    if key not in GROUP_PARAMS and key not in _BY_KEY:
        raise HTTPException(404, "모르는 신호")
    body = await request.json()
    from .app import _current_user
    user = (_current_user(request) or {}).get("username")
    conn = db.connect()
    try:
        cur = conn.execute("SELECT enabled, params, note FROM signal_settings WHERE key=?", (key,)).fetchone()
        enabled = cur["enabled"] if cur else 1
        params = json.loads(cur["params"]) if cur and cur["params"] else {}
        note = cur["note"] if cur else None
        if "enabled" in body:
            enabled = 1 if body["enabled"] else 0
        if "params" in body:
            if key not in GROUP_PARAMS:
                raise HTTPException(400, "기준 숫자는 묶음에서 바꿉니다")
            params.update(_check_params(key, body["params"] or {}))
        if "note" in body:
            note = str(body["note"] or "").strip()[:1000]
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        conn.execute("INSERT INTO signal_settings(key, enabled, params, note, updated_by, updated_at) "
                     "VALUES(?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET enabled=excluded.enabled, "
                     "params=excluded.params, note=excluded.note, updated_by=excluded.updated_by, "
                     "updated_at=excluded.updated_at",
                     (key, enabled, json.dumps(params, ensure_ascii=False) if params else None, note, user, now))
        conn.commit()
    finally:
        conn.close()
    return {"saved": True}


@router.get("/api/signals/tiers")
def tier_signals():
    """관심·대기 종목 전부의 신호 칩 {code: {chips, stage}}."""
    conn = db.connect()
    try:
        cfg = settings(conn)
        return {"items": {r["code"]: stock_signals(conn, r["code"], None, cfg)
                          for r in conn.execute("SELECT code FROM stock_tier")}}
    finally:
        conn.close()


@router.get("/api/stocks/{code}/signals")
def one_signals(code: str):
    conn = db.connect()
    try:
        return stock_signals(conn, code)
    finally:
        conn.close()
