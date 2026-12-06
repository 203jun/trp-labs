"""사용자 매도 원칙: 고점 대비 -10% 트레일링 (명세서 8.2). ★ 사용자가 직접 작성·관리하는 파일 ★

명세서 15장 4): "hard_rules.py 는 8.2 의 방식 1·2 를 함수 틀과 주석으로만. 상수와 최종 내용은 내가 확정."
→ 아래 상수는 명세서 본문의 초기값을 그대로 옮겨 둔 것이다. 화면이 동작하도록 넣어 두었을 뿐
  확정값이 아니다. 바꾸려면 이 파일만 고치면 된다 (config.json 에는 두지 않는다).

- 방식 1 (live, 절대 우선): 종가 < H × (1 − TRAIL_PCT) 이면 무조건 매도. 어떤 신호도 막거나 늦출 수 없음.
- 방식 2 (shadow, 검토선): 종가 < -10% 선인 날 하락 진단(8.4) → B 면 보유 허용
  (B 가 하루라도 깨지면 매도), 그 외(A·불명·D 켜짐·테마 이탈) 매도.
  절대선: 종가 < H × (1 − ABS_PCT) → 무조건 매도.
  시간 제한: B 보유 허용 첫날부터 REVIEW_DAYS 거래일 안에 -10% 선 위로 회복 못 하면 매도.
H = 첫 매수일 이후 최고 종가(수정주가). 매수가·H·선은 매일 수정주가 시계열로 다시 계산.
"""

TRAIL_PCT = 0.10     # 고점 대비 -10%   (사용자 확정 필요)
ABS_PCT = 0.18       # 방식 2 절대선 -18% (사용자 확정 필요)
REVIEW_DAYS = 15     # 방식 2 시간 제한  (사용자 확정 필요)


def trail_line(h: float) -> float:
    return h * (1 - TRAIL_PCT)


def abs_line(h: float) -> float:
    return h * (1 - ABS_PCT)


def check_mode1(close: float, h: float) -> str | None:
    """방식 1: 매도면 이유 문자열, 아니면 None."""
    if close < trail_line(h):
        return f"고점 대비 -{TRAIL_PCT:.0%} 이탈 (방식 1)"
    return None


def check_mode2(close: float, h: float, diagnosis: str | None, d_on: bool,
                theme_exit: bool, review: dict) -> tuple:
    """방식 2 (검토선). review = {'allowed_since_idx': int|None, 'days': int} 를 이어서 쓴다.
    반환: (매도 이유 또는 None, 새 review)."""
    review = dict(review or {})
    if close < abs_line(h):
        return f"절대선 -{ABS_PCT:.0%} 이탈 (방식 2)", {}
    if close >= trail_line(h):
        return None, {}          # -10% 선 위로 회복 → 검토 끝
    days = review.get("days", 0)
    if days == 0:                 # 오늘 처음 -10% 선 아래
        if diagnosis == "B" and not d_on and not theme_exit:
            return None, {"days": 1}
        return f"-10% 선 아래 + 진단 {diagnosis or '없음'} (방식 2)", {}
    if diagnosis != "B" or d_on or theme_exit:
        return "B 조건 깨짐 (방식 2)", {}
    if days >= REVIEW_DAYS:
        return f"B 보유 {REVIEW_DAYS}거래일 안에 회복 못 함 (방식 2)", {}
    return None, {"days": days + 1}
