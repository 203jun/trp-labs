"""신호 — 관심·대기 종목에 어떤 일이 났는지 (2026-12-12).

저장하지 않고 DB(일봉·투자자동향·공시·리포트)로 그때그때 계산한다(화면·새벽 매일 점검이 같은 함수).
저장하는 건 설정뿐: `signal_settings` 한 줄 = 신호(또는 묶음) 하나 — 켜기(enabled = 대기 종목 점검 대상)·
기준 숫자(params JSON, 묶음 줄)·설명(note, 사람이 씀). 줄이 없으면 아래 기본값.

칩 색은 셋: good 좋음(빨강) · bad 나쁨(파랑) · mid 중간(회색).
색·순위는 사건 백테스트 #3(2026-12-30, 시총 1,000억+ · 2018~2026, 20일 뒤 평균 대비)로 맞춤 — 20일이 평균보다 나았던 것만 빨강,
못했던 것은 파랑, 차이 없거나 믿기 어려운 것은 회색. ☀ = 다음 날 시가가 9년 모두 평균보다 높았던 신호(종가 매수 → 시가 매도용, 칩 글자 끝).

묶음
- 추세 (상태, 와인스타인 4단계를 이름만): 정배열 상승 · 역배열 하락 · 혼조는 52주 구간 50% 아래 바닥 / 이상 천장.
  새 단계가 2거래일 연속이어야 전환. 전환은 사건(stage_change).
- 가격·거래 (사건): 60일 최대 거래량(양봉 +3%↑ 좋음 / 음봉 -3%↓ 나쁨 / 그 사이 중간), 20일·52주 신고가·신저가
  (종가가 직전 N일 고가·저가를 넘음, 같은 날 52주가 뜨면 20일은 생략).
- 수급 (사건): 외국인·기관 동반 순매수(매도)가 3일째 되는 날 + 그 기간 합이 거래대금의 3% 이상. 칩 숫자 = 지금까지 이어진 날.
- 공시 (사건): 제목 단어로 색(나쁨 → 좋음 → 중간 순서로 찾음, 정정 공시·목록에 없는 공시는 무시). 내용 판단은 매일 점검 AI.
- 리포트 (사건): 같은 증권사 바로 전 리포트와 목표가·투자의견 비교.
사건 칩은 최근 N거래일(공통 '표시 기간') 동안 날짜와 함께 보인다.
대기 종목은 기준일에 켜진 사건이 나면 새벽 매일 점검 대상 (daily.signal_targets → wait_targets, 하루 상한 20).
  강한 신호(대표 순위 ≤ 공통 strong, 기본 6) 또는 추세 전환은 하나만 나도, 약한 신호는 같은 날 둘 이상이어야 점검.
  상한을 넘으면 가장 강한 신호 순위 → 사건 수 순으로 고른다.
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from .. import db

router = APIRouter()

STAGE_NAMES = {1: "바닥", 2: "상승", 3: "천장", 4: "하락"}   # 1~4 = 와인스타인 단계 (화면엔 이름만)
STAGE_TONE = {1: "mid", 2: "good", 3: "mid", 4: "bad"}

GROUPS = {"common": "공통", "trend": "추세", "price": "가격 · 거래", "pb": "눌림목", "flow": "수급",
          "disc": "공시", "report": "리포트"}

# 묶음 → 기준 숫자 기본값
GROUP_PARAMS = {
    "common": {"recent": 5, "max": 20, "strong": 6},
    "trend": {"ma": [20, 60, 120], "confirm": 2, "split": 50, "range": 250},
    "price": {"vol_days": 60, "move": 3, "short": 20, "long": 250, "near": 5},
    "pb": {"pb_trend": 60, "pb_ma": 20, "pb_high": 20, "pb_min": 5, "pb_max": 15, "pb_band": 3, "pb_vol": 70},
    "flow": {"days": 3, "ratio": 3},
    "disc": {
        "kw_bad": ["유상증자", "전환사채", "신주인수권부사채", "교환사채", "최대주주변경", "감자", "횡령", "배임",
                   "공급계약해지", "소송", "감사의견", "관리종목", "불성실공시", "상장폐지", "매매거래정지"],
        "kw_good": ["공급계약", "자기주식취득", "주식소각", "무상증자"],
        "kw_mid": ["잠정실적", "손익구조", "타법인주식", "합병", "분할", "대량보유"],
    },
    "report": {},
}
PARAM_LABELS = {
    "recent": "사건 칩을 보여주는 기간 (거래일)", "max": "관심(☆) 종목 하루 점검 상한 (0 = 제한 없음)", "strong": "혼자서도 점검하는 대표 순위 (이 숫자 이하)",
    "ma": "이평선 (짧은·중간·긴)", "confirm": "바뀐 걸로 인정하는 연속 일수",
    "split": "바닥·천장을 나누는 52주 구간 위치(%)", "range": "52주 구간 (거래일)",
    "vol_days": "최대 거래량을 보는 기간 (거래일)", "move": "양봉·음봉으로 치는 등락 (%)",
    "short": "단기 신고가·신저가 기간 (거래일)", "long": "52주 신고가·신저가 기간 (거래일)",
    "near": "52주 고점 근접: 1년 최고가 아래 (%) 안",
    "pb_trend": "상승 추세로 보는 이평선 (거래일)", "pb_ma": "내려와 닿는 이평선 (거래일)", "pb_high": "고점을 보는 기간 (거래일)",
    "pb_min": "고점 대비 최소 하락 (%)", "pb_max": "고점 대비 최대 하락 (%)", "pb_band": "이평선 위아래 (%)",
    "pb_vol": "최근 5일 평균 거래량 ÷ 20일 평균 (%, 이 아래)",
    "days": "동반 매매 연속 일수", "ratio": "그 기간 순매수 합 ÷ 거래대금 (%)",
    "kw_bad": "나쁨 단어 (쉼표로 구분)", "kw_good": "좋음 단어", "kw_mid": "중간 단어",
}
_INT_LIMITS = {"recent": (1, 20), "max": (0, 500), "strong": (0, 99), "confirm": (1, 5), "split": (10, 90), "range": (60, 500),
               "vol_days": (20, 250), "move": (1, 15), "short": (5, 120), "long": (60, 500), "near": (1, 15),
               "days": (2, 10), "ratio": (0, 20),
               "pb_trend": (20, 240), "pb_ma": (5, 120), "pb_high": (5, 120), "pb_min": (1, 50), "pb_max": (2, 60),
               "pb_band": (1, 10), "pb_vol": (10, 150)}

# 신호 한 줄: key, 묶음, 색, 칩 글자(예), 기준 글(params 로 채움), 점검 켜기가 있는지·기본값, 처음 설명
SIGNALS = [
    {"key": "stage1", "group": "trend", "tone": "mid", "chip": "바닥", "switch": False,
     "rule": "혼조(상승·하락이 아님) + 52주 구간 위치 {split}% 아래",
     "note": "하락이 멈추고 바닥을 다지는 중. 상승으로 넘어가는지 지켜볼 구간."},
    {"key": "stage2", "group": "trend", "tone": "good", "chip": "상승", "switch": False,
     "rule": "종가 > {m1}일선 > {m2}일선 > {m3}일선 (정배열)",
     "note": "이평선이 위로 가지런한 상승 추세. 추세를 따라가기 좋은 구간."},
    {"key": "stage3", "group": "trend", "tone": "mid", "chip": "천장", "switch": False,
     "rule": "혼조(상승·하락이 아님) + 52주 구간 위치 {split}% 이상",
     "note": "오르던 추세가 꺾이고 엉킴. 고점 근처에서 물량이 넘어가는지 볼 구간."},
    {"key": "stage4", "group": "trend", "tone": "bad", "chip": "하락", "switch": False,
     "rule": "종가 < {m1}일선 < {m2}일선 < {m3}일선 (역배열)",
     "note": "이평선이 아래로 가지런한 하락 추세. 바닥 신호 전까지는 기다리는 구간."},
    {"key": "stage_change", "group": "trend", "tone": "mid", "chip": "바닥 → 상승", "switch": True,
     "rule": "새 추세가 {confirm}거래일 연속 나오면 바뀐 걸로 인정. 색 = 바뀐 뒤 추세(바닥 → 상승만 회색), 작은 글자 = 바뀐 날",
     "note": "추세가 바뀐 순간. 백테스트: 바닥 → 상승은 20일 뒤 평균보다 −1.25%p로 약해 회색으로 두고 혼자서는 점검을 부르지 않음."},

    {"key": "vol_up", "group": "price", "tone": "mid", "chip": "{vol_days}일 최대거래 양봉", "switch": True, "night": True,
     "rule": "거래량이 최근 {vol_days}거래일 중 최대 + 등락 +{move}% 이상",
     "note": "큰 손바뀜과 함께 올랐다. 백테스트: 다음 날 시가는 평균보다 +0.6%p(☀)지만 20일 뒤는 −1.2%p — "
             "1년 범위 고점(80%+)에서 난 것은 0 근처, 그 아래에서 난 것은 −2%p 안팎."},
    {"key": "vol_down", "group": "price", "tone": "bad", "chip": "{vol_days}일 최대거래 음봉", "switch": True,
     "rule": "거래량이 최근 {vol_days}거래일 중 최대 + 등락 -{move}% 이하",
     "note": "큰 손바뀜과 함께 내렸다. 백테스트: 20일 뒤 평균보다 −0.75%p."},
    {"key": "vol_mid", "group": "price", "tone": "mid", "chip": "{vol_days}일 최대거래", "switch": True,
     "rule": "거래량이 최근 {vol_days}거래일 중 최대 + 등락 ±{move}% 안",
     "note": "큰 손바뀜은 있었는데 방향은 아직 모름."},
    {"key": "high_short", "group": "price", "tone": "mid", "chip": "{short}일 신고가", "switch": True,
     "rule": "종가가 직전 {short}거래일 최고가를 넘음",
     "note": "단기 박스 위로 올라섰다. 백테스트: 20일 뒤 평균과 비슷(−0.5%p) — 1년 범위 위쪽에서 난 것은 +1.1%p, 아래쪽은 −1.4%p."},
    {"key": "low_short", "group": "price", "tone": "mid", "chip": "{short}일 신저가", "switch": True,
     "rule": "종가가 직전 {short}거래일 최저가 아래",
     "note": "단기 박스 아래로 내려갔다. 백테스트: 20일 뒤 평균과 비슷(+0.3%p)."},
    {"key": "high_long", "group": "price", "tone": "good", "chip": "52주 신고가", "switch": True, "night": True,
     "rule": "종가가 직전 {long}거래일 최고가를 넘음 (같은 날 {short}일 신고가는 생략)",
     "note": "1년 동안 산 사람이 모두 수익. 위에 물량 부담이 없다. 백테스트: 다음 날 시가 +0.6%p(☀), 20일 뒤 +0.8%p."},
    {"key": "near_high", "group": "price", "tone": "good", "chip": "52주 고점 근접", "switch": True,
     "rule": "종가가 1년 최고가 아래 {near}% 안으로 처음 들어옴 (아직 안 넘음)",
     "note": "1년 최고가 바로 아래까지 올라왔다. 백테스트: 20일 뒤 평균보다 +1.0%p, 60일 뒤 +1.7%p — 신호 중 가장 나았다."},
    {"key": "low_long", "group": "price", "tone": "mid", "chip": "52주 신저가", "switch": True,
     "rule": "종가가 직전 {long}거래일 최저가 아래 (같은 날 {short}일 신저가는 생략)",
     "note": "1년 동안 산 사람이 모두 손실. 백테스트: 다음 날 시가 −0.3%p, 20일 뒤는 +로 나왔지만 "
             "상장폐지 종목이 빠진 치우침일 수 있어 좋다고 보지 않음."},

    {"key": "pullback", "group": "pb", "tone": "mid", "chip": "눌림목", "switch": True,
     "rule": "종가 > {pb_trend}일선 · {pb_ma}일선 > {pb_trend}일선 (상승 중) + 최근 {pb_high}일 최고가보다 {pb_min}~{pb_max}% 내려옴 "
             "+ 종가가 {pb_ma}일선 ±{pb_band}% 안 + 최근 5일 평균 거래량이 20일 평균의 {pb_vol}% 미만 (넷을 처음 채운 날)",
     "note": "오르던 종목이 거래가 줄면서 이평선까지 쉬어 내려왔다. 백테스트: 20일 뒤 평균과 비슷(0 근처), 정배열 뒤 첫 번째·두 번째도 차이 없음."},

    {"key": "duo_buy", "group": "flow", "tone": "good", "chip": "동반 매수 3일", "switch": True,
     "rule": "외국인·기관이 {days}일 연속 동반 순매수 + 그 기간 합이 거래대금의 {ratio}% 이상 (그날 한 번, 숫자 = 이어진 날)",
     "note": "큰손 둘이 같은 방향으로 산다."},
    {"key": "duo_sell", "group": "flow", "tone": "bad", "chip": "동반 매도 3일", "switch": True,
     "rule": "외국인·기관이 {days}일 연속 동반 순매도 + 그 기간 합이 거래대금의 {ratio}% 이상",
     "note": "큰손 둘이 같이 판다."},

    {"key": "disc_good", "group": "disc", "tone": "good", "chip": "공시: 공급계약", "switch": True,
     "rule": "공시 제목에 좋음 단어 ({kw_good})",
     "note": "제목으로 본 좋은 쪽 공시. 크기(매출 대비 등)는 매일 점검 AI 가 본문으로 판단."},
    {"key": "disc_bad", "group": "disc", "tone": "bad", "chip": "공시: 유상증자", "switch": True,
     "rule": "공시 제목에 나쁨 단어 ({kw_bad}) — 나쁨부터 찾음 (예: 공급계약해지는 나쁨)",
     "note": "제목으로 본 나쁜 쪽 공시. 희석·지배구조·신뢰 문제."},
    {"key": "disc_mid", "group": "disc", "tone": "mid", "chip": "공시: 잠정실적", "switch": True,
     "rule": "공시 제목에 중간 단어 ({kw_mid}). 정정 공시와 목록에 없는 공시는 칩 없음",
     "note": "좋은지 나쁜지는 내용을 봐야 아는 공시. 매일 점검 AI 가 판단."},

    {"key": "tp_up", "group": "report", "tone": "good", "chip": "목표가 상향", "switch": True,
     "rule": "같은 증권사 바로 전 리포트보다 목표가가 높음",
     "note": "애널리스트가 눈높이를 올렸다."},
    {"key": "tp_down", "group": "report", "tone": "bad", "chip": "목표가 하향", "switch": True,
     "rule": "같은 증권사 바로 전 리포트보다 목표가가 낮음",
     "note": "애널리스트가 눈높이를 낮췄다."},
    {"key": "op_up", "group": "report", "tone": "good", "chip": "의견 상향", "switch": True,
     "rule": "투자의견이 올라감 (예: Hold → Buy)", "note": "의견 자체를 바꾼 건 목표가보다 무겁다."},
    {"key": "op_down", "group": "report", "tone": "bad", "chip": "의견 하향", "switch": True,
     "rule": "투자의견이 내려감 (예: Buy → Hold)", "note": "국내에선 하향이 드물어 나오면 무겁다."},
    {"key": "rp_new", "group": "report", "tone": "mid", "chip": "신규 리포트", "switch": True,
     "rule": "그 증권사의 첫 리포트(최근 20건 안에서), 또는 목표가 없음",
     "note": "새로 다루기 시작했거나 목표가 없는 리포트."},
    {"key": "tp_keep", "group": "report", "tone": "mid", "chip": "목표가 유지", "switch": True, "default_on": False,
     "rule": "같은 증권사 바로 전 리포트와 목표가 같음 (기본: 표시만, 점검 안 함)",
     "note": "의견 유지. 내용은 리포트 요약을 볼 것."},
]
_BY_KEY = {s["key"]: s for s in SIGNALS}

# 대표 칩 우선순위 기본값 (작을수록 먼저). 목록에는 추세 + 이 순위로 고른 사건 하나만, 나머지는 +N.
# 같은 순위면 최근 날짜가 먼저. 설정 '신호' 탭에서 고칠 수 있다 (신호 줄의 params.rank).
# 2026-12-30 백테스트로 고침: 52주 신저가 5→8, 최대거래 양봉 6→9·음봉 6→8, 눌림목 7→10, 20일 신저가 9→10, 52주 고점 근접 6(새로)
RANK = {"disc_bad": 1, "disc_good": 2, "disc_mid": 3, "op_up": 4, "op_down": 4, "high_long": 5, "near_high": 6,
        "tp_up": 7, "tp_down": 7, "low_long": 8, "vol_down": 8, "duo_buy": 8, "duo_sell": 8,
        "vol_up": 9, "high_short": 9, "pullback": 10, "low_short": 10, "vol_mid": 10, "rp_new": 10, "tp_keep": 10}
# 위 순위·설명을 바꾼 신호: 설정에 저장된 순위는 지우고, 설명이 예전 기본값 그대로면 새 기본값으로 (db 마이그레이션 한 번)
RETUNED = {
    "stage_change": "추세가 바뀐 순간. 관심(☆) 종목에서 특히 바닥 → 상승은 기다리던 전환.",
    "vol_up": "큰 손바뀜과 함께 올랐다. 누군가 크게 샀다.",
    "vol_down": "큰 손바뀜과 함께 내렸다. 누군가 크게 팔았다.",
    "high_short": "단기 박스 위로 올라섰다.",
    "low_short": "단기 박스 아래로 내려갔다.",
    "high_long": "1년 동안 산 사람이 모두 수익. 위에 물량 부담이 없다.",
    "low_long": "1년 동안 산 사람이 모두 손실. 같은 날 최대거래가 뜨면 바닥 투매일 수도.",
    "pullback": "오르던 종목이 거래가 줄면서 이평선까지 쉬어 내려왔다. 추세가 '상승'인데 눌림목이면 쉬는 자리.",
}


# ==================== 설정 ====================

def settings(conn) -> dict:
    """{key: {enabled, params, note, updated_by, updated_at}} — DB 줄 위에 기본값을 깐다."""
    out = {}
    for g, p in GROUP_PARAMS.items():
        out[g] = {"enabled": True, "params": json.loads(json.dumps(p)), "note": "", "updated_by": None, "updated_at": None}
    for s in SIGNALS:
        out[s["key"]] = {"enabled": s.get("default_on", True),
                         "params": {"rank": RANK[s["key"]]} if s["key"] in RANK else {}, "note": s["note"],
                         "updated_by": None, "updated_at": None}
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
                saved = json.loads(r["params"])
                o["params"].update({k: v for k, v in saved.items() if k in o["params"]})
            except ValueError:
                pass
        if r["note"] is not None:
            o["note"] = r["note"]
        o["updated_by"], o["updated_at"] = r["updated_by"], r["updated_at"]
    return out


def _fmt(text: str, params: dict) -> str:
    v = {k: (", ".join(x) if isinstance(x, list) and x and isinstance(x[0], str) else x) for k, x in params.items()}
    if "ma" in params:
        v.update(m1=params["ma"][0], m2=params["ma"][1], m3=params["ma"][2])
    try:
        return text.format(**v)
    except (KeyError, IndexError):
        return text


def _check_params(group: str, p: dict) -> dict:
    base = GROUP_PARAMS[group]
    out = {}
    for k, v in p.items():
        if k not in base:
            raise HTTPException(400, f"모르는 기준: {k}")
        if k == "ma":
            if not (isinstance(v, list) and len(v) == 3 and all(isinstance(x, int) for x in v)
                    and 2 <= v[0] < v[1] < v[2] <= 240):
                raise HTTPException(400, "이평선은 짧은 < 중간 < 긴 순서의 정수 셋 (2~240)")
        elif k.startswith("kw_"):
            if isinstance(v, str):
                v = v.replace("，", ",").split(",")
            if not isinstance(v, list):
                raise HTTPException(400, f"{PARAM_LABELS[k]}: 쉼표로 구분한 단어")
            v = [str(x).strip() for x in v if str(x).strip()][:50]
        else:
            lo, hi = _INT_LIMITS[k]
            if not (isinstance(v, int) and lo <= v <= hi):
                raise HTTPException(400, f"{PARAM_LABELS[k]}: {lo}~{hi} 사이 정수")
        out[k] = v
    return out


def _d(s):
    return f"{s[:4]}-{s[4:6]}-{s[6:]}" if s and len(s) == 8 else s


# ==================== 추세 4단계 ====================

def _raw_stage(c, m1, m2, m3, pos, split) -> int:
    if c > m1 > m2 > m3:
        return 2
    if c < m1 < m2 < m3:
        return 4
    return 1 if pos < split else 3


def stage(conn, code: str, base: str | None = None, cfg: dict | None = None) -> dict | None:
    """지금 단계와 최근 전환. 일봉이 모자라면 None.
    {stage, label, since, changed: {from, from_label, date} | None, basis, as_of}"""
    cfg = cfg or settings(conn)
    p = cfg["trend"]["params"]
    recent = cfg["common"]["params"]["recent"]
    m1n, m2n, m3n = p["ma"]
    conf, split, rng = p["confirm"], p["split"], p["range"]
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
        changed = {"from": prev, "from_label": STAGE_NAMES[prev], "date": _d(bars[changed_at]["date"]),
                   "ymd": bars[changed_at]["date"]}
    return {"stage": cur, "label": STAGE_NAMES[cur], "since": _d(since), "changed": changed,
            "basis": basis, "as_of": _d(bars[-1]["date"]),
            "nums": {"close": c, "m": [(m1n, a), (m2n, b_), (m3n, c_)], "pos": pos, "raw": r, "split": split, "since": _d(since)}}


# ==================== 사건 (가격·거래, 수급, 공시, 리포트) ====================

def _ev(cfg, key, date, basis, chip=None):
    s = _BY_KEY[key]
    p = cfg[s["group"]]["params"]
    return {"key": key, "tone": s["tone"], "chip": chip or _fmt(s["chip"], p), "date": date, "basis": basis,
            "rank": cfg[key]["params"].get("rank", 99)}


def _price_events(conn, code, base, cfg, window):
    p = cfg["price"]["params"]
    vd, mv, sh, lg = p["vol_days"], p["move"], p["short"], p["long"]
    nr = p.get("near", 5)
    need = max(vd, lg) + len(window) + 2
    q = ("SELECT date, high, low, close, volume, trade_value FROM daily_bars WHERE code=? AND is_final=1 "
         + ("AND date<=? " if base else "") + "ORDER BY date DESC LIMIT ?")
    bars = conn.execute(q, (code, base, need) if base else (code, need)).fetchall()[::-1]
    out = []
    for i in range(1, len(bars)):
        b = bars[i]
        if b["date"] not in window:
            continue
        chg = (b["close"] / bars[i - 1]["close"] - 1) * 100 if bars[i - 1]["close"] else 0
        if i >= vd - 1:
            prev_max = max(x["volume"] for x in bars[i - vd + 1:i]) if vd > 1 else 0
            if b["volume"] > prev_max and b["volume"] > 0:
                key = "vol_up" if chg >= mv else "vol_down" if chg <= -mv else "vol_mid"
                v20 = [x["volume"] for x in bars[max(0, i - 20):i] if x["volume"]]
                avg = sum(v20) / len(v20) if v20 else 0
                way = f"{chg:.1f}% 올랐습니다" if chg > 0 else f"{-chg:.1f}% 내렸습니다" if chg < 0 else "보합이었습니다"
                out.append(_ev(cfg, key, b["date"],
                               f"최근 {vd}일 중 거래가 가장 많은 날이었고"
                               + (f"(평소의 {b['volume'] / avg:.1f}배)" if avg else "") + f", 그날 {way}."))
        hit_long = {}
        if i >= lg:
            hi, lo = max(x["high"] for x in bars[i - lg:i]), min(x["low"] for x in bars[i - lg:i])
            if b["close"] > hi:
                hit_long["high"] = 1
                out.append(_ev(cfg, "high_long", b["date"], f"1년 중 가장 높은 종가입니다(이전 최고보다 {(b['close'] / hi - 1) * 100:.1f}% 위)."))
            elif b["close"] < lo:
                hit_long["low"] = 1
                out.append(_ev(cfg, "low_long", b["date"], f"1년 중 가장 낮은 종가입니다(이전 최저보다 {(1 - b['close'] / lo) * 100:.1f}% 아래)."))
            # 52주 고점 근접: 1년 최고가(그날 포함) 아래 nr% 안으로 처음 들어온 날, 아직 안 넘음
            if i >= lg + 1 and "high" not in hit_long:
                near = lambda k: (lambda h: h and h * (1 - nr / 100) <= bars[k]["close"] <= h)(
                    max(x["high"] for x in bars[k - lg + 1:k + 1]))
                if near(i) and not near(i - 1):
                    h = max(x["high"] for x in bars[i - lg + 1:i + 1])
                    out.append(_ev(cfg, "near_high", b["date"],
                                   f"1년 최고가 {h:,}원 아래 {(1 - b['close'] / h) * 100:.1f}%까지 올라왔습니다(아직 안 넘음)."))
        if i >= sh:
            hi, lo = max(x["high"] for x in bars[i - sh:i]), min(x["low"] for x in bars[i - sh:i])
            if b["close"] > hi and "high" not in hit_long:
                out.append(_ev(cfg, "high_short", b["date"], f"최근 {sh}거래일 중 가장 높은 종가입니다(이전 최고보다 {(b['close'] / hi - 1) * 100:.1f}% 위)."))
            elif b["close"] < lo and "low" not in hit_long:
                out.append(_ev(cfg, "low_short", b["date"], f"최근 {sh}거래일 중 가장 낮은 종가입니다(이전 최저보다 {(1 - b['close'] / lo) * 100:.1f}% 아래)."))
    return out


def _pullback_events(conn, code, base, cfg, window):
    """눌림목: 네 조건(상승 중 · 고점 대비 조정 · 이평선 근처 · 거래 줄어듦)을 처음 채운 날 한 번."""
    p = cfg["pb"]["params"]
    lt, ms, hd = p["pb_trend"], p["pb_ma"], p["pb_high"]
    need = max(lt, ms, hd, 20) + len(window) + 2
    q = ("SELECT date, high, close, volume FROM daily_bars WHERE code=? AND is_final=1 "
         + ("AND date<=? " if base else "") + "ORDER BY date DESC LIMIT ?")
    bars = conn.execute(q, (code, base, need) if base else (code, need)).fetchall()[::-1]
    n = len(bars)
    cl = [b["close"] or 0 for b in bars]
    pre = [0.0]
    for c in cl:
        pre.append(pre[-1] + c)
    vpre = [0.0]
    for b in bars:
        vpre.append(vpre[-1] + (b["volume"] or 0))
    ma = lambda i, k: (pre[i + 1] - pre[i + 1 - k]) / k
    vma = lambda i, k: (vpre[i + 1] - vpre[i + 1 - k]) / k

    def cond(i):
        if i + 1 < max(lt, ms, hd, 20) or not cl[i]:
            return None
        a, l_ = ma(i, ms), ma(i, lt)
        hh = max(b["high"] for b in bars[i - hd + 1:i + 1])
        drop = (1 - cl[i] / hh) * 100 if hh else 0
        near = abs(cl[i] / a - 1) * 100 if a else 99
        v20 = vma(i, 20)
        vr = vma(i, 5) / v20 * 100 if v20 else 999
        ok = cl[i] > l_ and a > l_ and p["pb_min"] <= drop <= p["pb_max"] and near <= p["pb_band"] and vr < p["pb_vol"]
        g = (cl[i] / a - 1) * 100 if a else 0
        where = f"{ms}일선 바로 위({g:.1f}%)" if g >= 0.5 else f"{ms}일선 바로 아래({-g:.1f}%)" if g <= -0.5 else f"{ms}일선 바로 위"
        return ok, (f"최근 {hd}일 고점보다 {drop:.0f}% 내려와 {where}에서 멈췄습니다. "
                    f"쉬는 동안 거래량은 평소의 {vr:.0f}% 수준으로 줄었고, {lt}일선 위라 오르던 흐름은 아직 살아 있습니다.")
    out = []
    for i in range(1, n):
        if bars[i]["date"] not in window:
            continue
        c = cond(i)
        if c and c[0]:
            prev = cond(i - 1)
            if not (prev and prev[0]):
                out.append(_ev(cfg, "pullback", bars[i]["date"], c[1]))
    return out


def _flow_events(conn, code, base, cfg, window):
    """동반 순매수(매도)가 days 일째 되고 그 기간 합이 거래대금의 ratio% 이상인 날 한 번. 칩 숫자 = 그 뒤로 이어진 날까지."""
    p = cfg["flow"]["params"]
    days, ratio = p["days"], p["ratio"]
    q = ("SELECT f.date, f.foreign_, f.institution, b.trade_value FROM investor_flows f "
         "LEFT JOIN daily_bars b ON b.code=f.code AND b.date=f.date WHERE f.code=? "
         + ("AND f.date<=? " if base else "") + "ORDER BY f.date DESC LIMIT 60")
    rows = conn.execute(q, (code, base) if base else (code,)).fetchall()[::-1]
    out = []
    for side, key, word, verb in ((1, "duo_buy", "동반 매수", "순매수"), (-1, "duo_sell", "동반 매도", "순매도")):
        runs, run = [], []
        for r in rows:                                   # 연속 구간 나누기
            if (r["foreign_"] or 0) * side > 0 and (r["institution"] or 0) * side > 0:
                run.append(r)
            elif run:
                runs.append(run)
                run = []
        if run:
            runs.append(run)
        for run in runs:
            for k in range(days, len(run) + 1):         # 조건을 처음 채운 날
                part = run[:k]
                net = sum((x["foreign_"] or 0) + (x["institution"] or 0) for x in part)   # 백만원
                tv = sum((x["trade_value"] or 0) for x in part) / 1e6                       # 원 → 백만원
                pct = net / tv * 100 if tv else 0
                if pct * side >= ratio:
                    d = run[k - 1]["date"]
                    if d in window:
                        fo = sum((x["foreign_"] or 0) for x in run)
                        ins = sum((x["institution"] or 0) for x in run)
                        v = "사고" if side > 0 else "팔고"
                        out.append(_ev(cfg, key, d,
                                       f"외국인과 기관이 {len(run)}일째 함께 {v} 있습니다. 그동안 외국인 {_eok(abs(fo)).lstrip('+')}, "
                                       f"기관 {_eok(abs(ins)).lstrip('+')}으로, 거래대금의 {abs(pct):.0f}% 정도입니다.", chip=f"{word} {len(run)}일"))
                    break
    return out


def _norm(s: str) -> str:
    return "".join(ch for ch in (s or "") if ch not in " ·ㆍ・.,()[]")


def classify_disclosure(title: str, cfg: dict) -> tuple[str, str] | None:
    """(key, 맞은 단어) 또는 None. 정정 공시는 무시. 나쁨 → 좋음 → 중간 순서."""
    if "정정" in (title or "")[:8]:
        return None
    t = _norm(title)
    p = cfg["disc"]["params"]
    for key, kws in (("disc_bad", p["kw_bad"]), ("disc_good", p["kw_good"]), ("disc_mid", p["kw_mid"])):
        for kw in kws:
            if _norm(kw) and _norm(kw) in t:
                return key, kw
    return None


def _disc_events(conn, code, base, cfg, lo, hi):
    out = []
    for r in conn.execute("SELECT rcept_no, rcept_dt, title FROM disclosures WHERE code=? AND rcept_dt>=? "
                          "AND rcept_dt<=? ORDER BY rcept_dt, rcept_no", (code, lo, hi)):
        c = classify_disclosure(r["title"], cfg)
        if c:
            out.append(_ev(cfg, c[0], r["rcept_dt"], r["title"], chip=f"공시: {c[1]}"))
    return out


def _op_rank(op: str | None) -> int | None:
    o = (op or "").upper().replace(" ", "")
    if not o or o in ("NR", "N/R", "NOTRATED", "-"):
        return None
    if "STRONG" in o or "적극" in o:
        return 4
    if any(k in o for k in ("SELL", "매도", "UNDERPERFORM", "REDUCE", "UNDERWEIGHT")):
        return 1
    if any(k in o for k in ("BUY", "매수", "OUTPERFORM", "OVERWEIGHT", "TRADINGBUY")):
        return 3
    if any(k in o for k in ("HOLD", "중립", "NEUTRAL", "MARKETPERFORM", "보유")):
        return 2
    return None


def _report_events(conn, code, base, cfg, lo, hi):
    rows = conn.execute("SELECT id, date, broker, title, opinion, target_price FROM reports WHERE code=? "
                        "AND date<=? ORDER BY date, id", (code, hi)).fetchall()
    last = {}
    raw = []
    for r in rows:
        prev = last.get(r["broker"])
        last[r["broker"]] = r
        if r["date"] < lo:
            continue
        tp, ptp = r["target_price"], prev["target_price"] if prev else None
        head = f"{r['broker']} · {r['title']}"
        if prev is None or not tp or not ptp:
            raw.append(("rp_new", r["date"], f"{head} · 목표가 {tp:,}" if tp else f"{head} · 목표가 없음"))
        elif tp > ptp:
            raw.append(("tp_up", r["date"], f"{head} · 목표가 {ptp:,} → {tp:,} ({(tp / ptp - 1) * 100:+.0f}%)"))
        elif tp < ptp:
            raw.append(("tp_down", r["date"], f"{head} · 목표가 {ptp:,} → {tp:,} ({(tp / ptp - 1) * 100:+.0f}%)"))
        else:
            raw.append(("tp_keep", r["date"], f"{head} · 목표가 {tp:,} 유지"))
        if prev is not None:
            a, b = _op_rank(prev["opinion"]), _op_rank(r["opinion"])
            if a and b and a != b:
                raw.append(("op_up" if b > a else "op_down", r["date"],
                            f"{r['broker']} · 의견 {prev['opinion']} → {r['opinion']}"))
    # 같은 날 같은 종류는 하나로 묶는다 (칩 = '목표가 상향 2')
    grouped = {}
    for key, d, basis in raw:
        grouped.setdefault((key, d), []).append(basis)
    out = []
    for (key, d), bs in grouped.items():
        name = _BY_KEY[key]["chip"]
        out.append(_ev(cfg, key, d, "\n".join(bs), chip=f"{name} {len(bs)}" if len(bs) > 1 else name))
    return out


def _window(conn, code, base, recent):
    """사건을 볼 거래일(최근 recent 개, 오래된 것부터)과 그 앞 거래일."""
    q = ("SELECT date FROM daily_bars WHERE code=? AND is_final=1 " + ("AND date<=? " if base else "")
         + "ORDER BY date DESC LIMIT ?")
    ds = [r["date"] for r in conn.execute(q, (code, base, recent + 1) if base else (code, recent + 1))][::-1]
    if not ds:
        return [], None
    return (ds[1:] if len(ds) > recent else ds), (ds[0] if len(ds) > recent else None)


def events(conn, code: str, base: str | None = None, cfg: dict | None = None) -> list[dict]:
    """최근 N거래일 사건 [{key, tone, chip, date(YYYYMMDD), basis, rank}] — 순위 높은(작은) 것 먼저, 같으면 새 날짜."""
    cfg = cfg or settings(conn)
    recent = cfg["common"]["params"]["recent"]
    win, before = _window(conn, code, base, recent)
    if not win:
        return []
    lo = (before or win[0])
    lo = str(int(lo) + 1) if before else win[0]       # 공시·리포트: 앞 거래일 다음 날(주말 포함)부터
    hi = base or "99999999"
    ws = set(win)
    out = (_price_events(conn, code, base, cfg, ws) + _pullback_events(conn, code, base, cfg, ws)
           + _flow_events(conn, code, base, cfg, ws)
           + _disc_events(conn, code, base, cfg, lo, hi) + _report_events(conn, code, base, cfg, lo, hi))
    out.sort(key=lambda e: e["date"], reverse=True)
    out.sort(key=lambda e: e["rank"])          # 순위 → 같은 순위 안에서는 새 날짜 (안정 정렬)
    return out


# ==================== 모아서 ====================

def stage_tone(st: dict) -> str:
    """추세 칩 색 = 지금 추세. 다만 막 바닥 → 상승으로 바뀐 것은 회색 (백테스트 20일 −1.25%p, 2026-12-30)."""
    if st.get("changed") and st["changed"]["from"] == 1 and st["stage"] == 2:
        return "mid"
    return STAGE_TONE[st["stage"]]


def chip_text(st: dict) -> str:
    return f"{st['changed']['from_label']} → {st['label']}" if st["changed"] else st["label"]


def _when(ymd: str | None) -> str | None:
    """칩 옆 작은 날짜: 20261210 → 12.10"""
    return f"{int(ymd[4:6])}.{ymd[6:8]}" if ymd else None


def stock_signals(conn, code: str, base: str | None = None, cfg: dict | None = None) -> dict:
    """화면용: 종목 하나의 칩들 [{key, chip, tone, note, basis, date, when}] — 추세가 맨 앞, 그다음 순위 순 (첫 사건 = 대표)."""
    cfg = cfg or settings(conn)
    st = stage(conn, code, base, cfg)
    chips = []
    if st:
        key = f"stage{st['stage']}"
        note = cfg[key]["note"]
        if st["changed"]:
            note = (cfg["stage_change"]["note"] + "\n" + note).strip()
        chips.append({"key": "stage_change" if st["changed"] else key, "chip": chip_text(st),
                      "tone": stage_tone(st), "note": note, "basis": st["basis"],
                      "date": st["changed"]["ymd"] if st["changed"] else None,
                      "when": _when(st["changed"]["ymd"]) if st["changed"] else None})
    # 같은 신호가 며칠 사이 여러 번 났으면 하나로 (2026-12-26 — '20일 신고가'가 12.18·12.21·12.24 세 번 따로 나오던 것):
    # 가장 최근 날짜 하나 + '3번', 설명에 날짜들. events() 는 순위 → 새 날짜 순이라 처음 것이 최근
    seen = {}
    for e in events(conn, code, base, cfg):
        if e["key"] in seen:
            seen[e["key"]]["_dates"].append(e["date"])
            continue
        c = {**e, "when": _when(e["date"]), "note": cfg[e["key"]]["note"], "_dates": [e["date"]]}
        seen[e["key"]] = c
        chips.append(c)
    for c in chips:
        ds = c.pop("_dates", None)
        if ds and len(ds) > 1:
            u = sorted(set(ds))
            c["chip"] = f"{c['chip']} {len(ds)}{'건' if len(u) == 1 else '번'}"
            c["basis"] = (f"같은 날 {len(ds)}건. " if len(u) == 1 else
                          f"최근 {len(ds)}번 ({' · '.join(_when(d) for d in u)}). 가장 최근: ") + c["basis"]
        if _BY_KEY.get(c["key"], {}).get("night"):        # ☀ = 다음 날 시가가 강했던 신호 (백테스트 9년 모두 +)
            c["chip"] += " ☀"
    return {"code": code, "stage": st, "chips": chips}


def _eok(v_mil: float) -> str:
    """백만원 → '+123억' (1억 미만은 '+3,400만원')."""
    return f"{v_mil / 100:+,.0f}억" if abs(v_mil) >= 100 else f"{v_mil * 100:+,.0f}만원"


def _stage_text(st: dict) -> str:
    """추세를 평문으로: 이평선 위·아래 + 1년 범위 어디쯤 + 언제 바뀌었나."""
    n = st.get("nums")
    if not n:
        return st["basis"]
    c = n["close"]
    (k1, a), (k2, b), (k3, c3) = n["m"]
    above = [k for k, v in n["m"] if c > v]
    below = [k for k, v in n["m"] if c <= v]
    if st["stage"] == 2:
        t = f"종가가 {k1}·{k2}·{k3}일선 위에 있고 이평선도 위로 가지런합니다(정배열)."
    elif st["stage"] == 4:
        t = f"종가가 {k1}·{k2}·{k3}일선 아래에 있고 이평선도 아래로 가지런합니다(역배열)."
    elif above and below:
        t = f"{'·'.join(map(str, above))}일선 위로는 올라왔지만 {'·'.join(map(str, below))}일선은 아직 위에 있습니다."
    elif above:
        t = "종가는 이평선 위지만 이평선끼리는 엉켜 있습니다."
    else:
        t = "종가가 이평선 아래고 이평선끼리는 엉켜 있습니다."
    pos = n["pos"]
    zone = "꼭대기 근처" if pos >= 85 else "위쪽" if pos >= 60 else "가운데쯤" if pos >= 40 else "아래쪽" if pos >= 15 else "바닥 근처"
    t += f" 1년 가격 범위에서는 {zone}({pos:.0f}%)입니다."
    if st.get("changed"):
        d = st["changed"]["date"]
        t += f" {int(d[5:7])}월 {int(d[8:10])}일에 {st['changed']['from_label']}에서 {st['label']}으로 바뀌었습니다."
    else:
        d = n["since"]
        t += f" {int(d[5:7])}월 {int(d[8:10])}일부터 {st['label']}입니다."
    if n["raw"] != st["stage"]:
        t += f" 오늘만 보면 {STAGE_NAMES[n['raw']]}이라, 하루 더 이어지면 바뀝니다."
    return t


def flow_streak(conn, code: str, base: str | None) -> str:
    """수급을 평문으로: 외국인·기관 각각 며칠째 사는지(파는지)와 그동안 금액 (투자자동향 배치)."""
    q = ("SELECT date, foreign_, institution FROM investor_flows WHERE code=? " + ("AND date<=? " if base else "")
         + "ORDER BY date DESC LIMIT 60")
    rows = conn.execute(q, (code, base) if base else (code,)).fetchall()
    if not rows:
        return ""
    parts = []
    for col, name in (("foreign_", "외국인"), ("institution", "기관")):
        first = rows[0][col] or 0
        if not first:
            parts.append((f"{name}은 마지막 날 거의 사고팔지 않았고", f"{name}은 마지막 날 거의 사고팔지 않았습니다"))
            continue
        sgn = 1 if first > 0 else -1
        n, tot = 0, 0
        for r in rows:
            v = r[col] or 0
            if v * sgn <= 0:
                break
            n += 1
            tot += v
        amt = _eok(abs(tot)).lstrip("+")
        if n > 1:
            v = "사고" if sgn > 0 else "팔고"
            parts.append((f"{name}은 {n}일째 {v} 있고({amt})", f"{name}은 {n}일째 {v} 있습니다({amt})"))
        else:
            v = ("샀고", "샀습니다") if sgn > 0 else ("팔았고", "팔았습니다")
            parts.append((f"{name}은 하루 {v[0]}({amt})", f"{name}은 하루 {v[1]}({amt})"))
    return ", ".join(x[0] for x in parts[:-1]) + (", " if len(parts) > 1 else "") + parts[-1][1] + "."


def daily_signals(conn, code: str, base: str | None, extra: list | None = None) -> dict:
    """매일 점검 '신호' 칸 (2026-12-25): 칩(추세 + 최근 사건 + 일정 등 extra) + 칩마다 자세한 설명 + 수급 현황. 저장 때 붙임."""
    s = stock_signals(conn, code, base)
    chips, details = [], []
    for i, c in enumerate(s["chips"]):
        chips.append({"label": c["chip"], "tone": c["tone"], "when": c.get("when")})
        text = _stage_text(s["stage"]) if i == 0 and s["stage"] and c["key"].startswith("stage") else c["basis"].replace("\n", " / ")
        details.append({"label": ("추세 " if i == 0 and c["key"].startswith("stage") else "") + c["chip"]
                        + (f" {c['when']}" if c.get("when") else ""), "tone": c["tone"], "text": text})
    for c in extra or []:
        chips.append({"label": c["label"], "tone": "mid", "when": None})
        details.append({"label": c["label"], "tone": "mid", "text": c.get("basis") or ""})
    fl = flow_streak(conn, code, base)
    if fl:
        details.append({"label": "수급", "tone": "mid", "text": fl})
    return {"chips": chips, "details": details}


def signal_text(conn, code: str, base: str | None) -> str:
    """매일 점검 {오늘데이터}에 넣을 신호 목록."""
    s = stock_signals(conn, code, base)
    if not s["chips"]:
        return ""
    lines = ["\n## 신호 (서버 계산, 설정 '신호' 탭 기준)"]
    for c in s["chips"]:
        tone = {"good": "좋음", "bad": "나쁨", "mid": "중간"}[c["tone"]]
        when = f" ({c['when']})" if c.get("when") else ""
        lines.append(f"- {c['chip']}{when} [{tone}] — {c['basis'].replace(chr(10), ' / ')}")
    fl = flow_streak(conn, code, base)
    if fl:
        lines.append(f"- 수급 현황: {fl}")
    return "\n".join(lines)


def wait_targets(conn, base: str | None) -> list[dict]:
    """매일 점검에 넣을 대기 종목 (관심 종목은 따로 전부): 기준일(앞 거래일 다음 날 ~ 기준일)에 켜진 사건이 난 종목 중
    강한 신호(대표 순위 ≤ strong)나 추세 전환이 하나라도 있거나, 약한 신호가 둘 이상인 종목.
    상한(max, 0 = 제한 없음)을 넘으면 가장 강한 신호의 순위 → 사건 수 순으로 자른다."""
    if not base:
        return []
    cfg = settings(conn)
    cap = cfg["common"]["params"]["max"]
    strong = cfg["common"]["params"]["strong"]
    out = []
    for r in conn.execute("SELECT code FROM stock_tier WHERE tier='wait'"):
        code = r["code"]
        win, before = _window(conn, code, base, 1)
        if not win or win[-1] != base:
            continue
        hits = []                     # (순위, 글)
        st = stage(conn, code, base, cfg)
        if st and st["changed"] and st["changed"]["ymd"] == base and cfg["stage_change"]["enabled"]:
            # 추세 전환 = 강한 신호. 바닥 → 상승만 약한 신호 (백테스트 20일 −1.25%p, 2026-12-30)
            weak = st["changed"]["from"] == 1 and st["stage"] == 2
            hits.append((strong + 1 if weak else 0, f"추세 전환 {st['changed']['from_label']} → {st['label']}"))
        lo = str(int(before) + 1) if before else base
        for e in events(conn, code, base, cfg):
            if cfg[e["key"]]["enabled"] and lo <= e["date"] <= base:
                hits.append((e["rank"], e["chip"]))
        if not hits:
            continue
        best = min(h[0] for h in hits)
        if best > strong and len(hits) < 2:          # 약한 신호 하나뿐 → 칩만, 점검 안 함
            continue
        out.append({"code": code, "reason": "신호: " + ", ".join(h[1] for h in sorted(hits)),
                    "best": best, "n": len(hits)})
    out.sort(key=lambda x: (x["best"], -x["n"]))
    return [{"code": x["code"], "reason": x["reason"]} for x in (out[:cap] if cap else out)]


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
            "signals": [{"key": s["key"], "chip": _fmt(s["chip"], p) + (" ☀" if s.get("night") else ""), "tone": s["tone"],
                         "when": None if s["key"] in ("stage1", "stage2", "stage3", "stage4") else "12.10", "rule": _fmt(s["rule"], p),
                         "switch": s["switch"], "enabled": cfg[s["key"]]["enabled"], "note": cfg[s["key"]]["note"],
                         "rank": cfg[s["key"]]["params"].get("rank"),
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
        enabled = cur["enabled"] if cur else (1 if _BY_KEY.get(key, {}).get("default_on", True) else 0)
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
        if "rank" in body:
            if key not in RANK:
                raise HTTPException(400, "순위는 사건 신호에만 있습니다")
            r = body["rank"]
            if not (isinstance(r, int) and 1 <= r <= 99):
                raise HTTPException(400, "순위: 1~99 사이 정수 (작을수록 먼저)")
            params["rank"] = r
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
    """초관심·관심·체크 종목 전부의 신호 칩 {code: {chips, stage}} — 보기만, 체크는 점검 대상 아님."""
    conn = db.connect()
    try:
        cfg = settings(conn)
        return {"items": {r["code"]: stock_signals(conn, r["code"], None, cfg)
                          for r in conn.execute("SELECT code FROM stock_tier")}}   # 체크도 칩은 보여 줌 (점검 대상은 signal_targets = 관심만)
    finally:
        conn.close()


@router.get("/api/stocks/{code}/signals")
def one_signals(code: str):
    conn = db.connect()
    try:
        return stock_signals(conn, code)
    finally:
        conn.close()
