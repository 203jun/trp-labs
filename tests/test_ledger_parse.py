"""장부 붙여넣기 파서 점검 (API 키·DB 불필요).  python -m tests.test_ledger_parse"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.web.ledger import (parse, to_markdown, extract_card, parse_card,  # noqa: E402
                                card_checks, _date_key)

SAMPLE = """앞에 붙은 잡담은 무시된다

## 장부
- 대상: 가상 섹터 (테스트)
- 종류: 섹터
- 작성자: 갑, 을
- 정리일: 2026-11-21

### Q. 첫 질문은 무엇인가?
- 날짜: 2026-11-21
- 구분: 신규
- 주제: 사업·제품
- 중요도: 참고
- 상태: 해결
- 추적: -
- 의미: 의미 한 줄.
- 결론: 결론 한 줄.
- 설명:
  - 첫 설명: 콜론이 있어도 하위 목록이다.
  - 둘째 설명
    - 더 깊은 목록
- 숫자:
  - 항목A | 5배 | 2025-09-22 | 보도자료 | 2급 | 미검증
  - 값에 파이프 | 2억 | 3억 | 2026-04-10 | 리포트 | 2급 | -

### Q. 둘째 질문
- 구분: 갱신: 예전 둘째 질문
- 중요도: 핵심
- 추적: ★ (볼 것: 무엇)
- 결론: 끝.
- 새항목: 모르는 이름은 직전 항목(결론)에 이어 붙는다
- 숫자:
  - (해당 없음)

## 장부
- 대상: 가상회사 (123456)
- 종류: 종목

### Q. 회사 질문
- 결론: 회사 결론

## 장부
- 형식: 2
- 대상: 형식이회사
- 종류: 종목
- 작성자: 갑
- 정리일: 2026-11-29

### Q. 형식 2 질문
- 날짜: 2026-11-29
- 구분: 신규
- 결론: 결론 먼저
- 의미: 의미 다음
- 설명: 첫 문단이다.
  둘째 문단이다.
- 가격: 들여쓰기 없이 써도 설명에 남는다
- 확인 안 됨: 출처가 갈린다
- 숫자:
  - 항목B | 1조 원 | 2026-09-30 | 공시 | 1급 | 미검증
"""


CARD = """설명 글은 무시된다
```
## 카드
- 형식: 1
- 대상: 효성중공업
- 종목코드: 298040
- 기준일: 2026-11-29
- 한 줄: 수주잔고는 그대로지만
  이연 매출은 아직 확인 전이다.

### 보는 이유 1
- 왜 보나: 밀린 물량이 4분기에 잡히면 최대 이익.
- 근거: 3분기 이연 약 2,600억 원 | 2026년 3분기 | 유안타·신한 11/02
- 근거: 3분기 영업이익 2,435억 원 | 2026-10-30 | 잠정실적 공시
- 언제 접나: 4분기 영업이익이 2,990억 원을 밑돌 때.
- 다음 확인: 2026-11-30 | 파업 종료 여부
- 다음 확인: 2027-01 말 | 4분기 잠정실적

### 리스크
- 파업 장기화 | 1,300여 명 전면파업 | 뉴스웨이 11/20 | 2026-11-30
- 하루 등락이 큰 수급 | 11/06 9.99% 하락 | 다음 금융 | 수시

### 장부와 달라진 것
- 종가 167만9,000원 | 종가 172만4,000원 | 구글 금융

### 변경 기록
- 2026-11-29 | 카드 만듦
```
뒤에 붙은 말도 무시
"""


def check(cond, msg):
    print(("  OK  " if cond else "  FAIL ") + msg)
    return cond


def main():
    ok = True
    lgs = parse(SAMPLE)
    ok &= check(len(lgs) == 3, "장부 3개")
    a, b, c = lgs
    ok &= check(a["kind"] == "섹터" and a["target"] == "가상 섹터 (테스트)", "머리 항목")
    ok &= check(a["codes"] == [] and b["codes"] == ["123456"], "종목 장부만 코드 자동 연결")
    ok &= check(len(a["items"]) == 2, "질문 2개")
    q1, q2 = a["items"]
    ok &= check(q1["detail"].split("\n") == ["- 첫 설명: 콜론이 있어도 하위 목록이다.", "- 둘째 설명",
                                             "  - 더 깊은 목록"], "설명 하위 목록·들여쓰기 유지")
    ok &= check(len(q1["numbers"]) == 2 and q1["numbers"][0]["verify"] == "미검증", "숫자 6칸")
    ok &= check(q1["numbers"][1]["value"] == "2억 | 3억", "값 안의 | 는 값에 남김")
    ok &= check(q2["revision"] == "갱신: 예전 둘째 질문" and q2["track"].startswith("★"), "구분·추적")
    ok &= check(q2["conclusion"].endswith("- 새항목: 모르는 이름은 직전 항목(결론)에 이어 붙는다")
                and q2["numbers"] == [], "모르는 이름은 직전 항목에 이어 붙음")
    ok &= check(a["raw"].startswith("## 장부") and "회사 질문" not in a["raw"], "장부별 원문 분리")
    # 형식 2
    q3 = c["items"][0]
    ok &= check(c["target"] == "형식이회사" and c["codes"] == [], "형식 2 머리 (대상 = 이름만, 코드는 DB 이름으로 연결)")
    ok &= check(q3["detail"].split("\n") == ["첫 문단이다.", "둘째 문단이다.",
                                             "- 가격: 들여쓰기 없이 써도 설명에 남는다"], "설명 문단 + 엉뚱한 '이름:' 줄은 설명에 남음")
    ok &= check(q3["unverified"] == "출처가 갈린다" and len(q3["numbers"]) == 1, "확인 안 됨 칸")
    # 내보내기 → 다시 읽기 하면 같은 내용 (형식 1·2 모두)
    for lg, label in ((a, "형식 1"), (c, "형식 2")):
        md = to_markdown(lg, lg["items"])
        again = parse(md)[0]
        ok &= check(md.startswith("## 장부\n- 형식: 2\n") and again["items"] == lg["items"],
                    f"{label} → 형식 2 내보내기 → 다시 읽기 왕복 일치")
    # 코드 블록 두 개로 나눠 받은 장부 (블록 사이 말은 버림)
    split = ("앞말\n```\n## 장부\n- 형식: 2\n- 대상: 나눔\n- 종류: 종목\n\n### Q. 하나\n- 결론: 끝1\n```\n"
             "계속하려면 '이어서'라고 입력\n\n이어서\n\n```\n### Q. 둘\n- 결론: 끝2\n```\n뒷말")
    sp = parse(split)
    ok &= check(len(sp) == 1 and [(i["question"], i["conclusion"]) for i in sp[0]["items"]]
                == [("하나", "끝1"), ("둘", "끝2")], "``` 블록 두 개로 나눈 장부 이어 붙이기")
    # 카드
    raw = extract_card(CARD)
    ok &= check(raw.startswith("## 카드") and raw.endswith("카드 만듦"), "카드만 꺼냄 (앞뒤 글·``` 제거)")
    cd = parse_card(raw)
    ok &= check(cd["head"]["as_of"] == "2026-11-29" and cd["head"]["oneline"].endswith("확인 전이다."),
                "카드 머리 + 한 줄 이어진 줄")
    r1 = cd["sections"][0]
    ok &= check(r1["reason"] and [x["key"] for x in r1["rows"]].count("다음 확인") == 2
                and r1["rows"][1]["cells"][2] == "유안타·신한 11/02", "보는 이유 칸·근거 셀")
    ok &= check([s["title"] for s in cd["sections"]] == ["보는 이유 1", "리스크", "장부와 달라진 것", "변경 기록"],
                "절 순서")
    chk = card_checks(cd)
    ok &= check([c["key"] for c in chk] == ["2026-11-30", "2027-01-28", "2026-11-30", ""], "다음 확인 날짜 뽑기")
    ok &= check(_date_key("분기 실적") == "" and _date_key("2027-02 초") == "2027-02-05", "날짜 정렬 키")
    print("\n전부 통과" if ok else "\n실패 있음")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
