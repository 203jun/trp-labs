"""장부 붙여넣기 파서 점검 (API 키·DB 불필요).  python -m tests.test_ledger_parse"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.web.ledger import parse, to_markdown  # noqa: E402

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
- 새항목: 모르는 항목도 잃지 않는다
- 숫자:
  - (해당 없음)

## 장부
- 대상: 가상회사 (123456)
- 종류: 종목

### Q. 회사 질문
- 결론: 회사 결론
"""


def check(cond, msg):
    print(("  OK  " if cond else "  FAIL ") + msg)
    return cond


def main():
    ok = True
    lgs = parse(SAMPLE)
    ok &= check(len(lgs) == 2, "장부 2개")
    a, b = lgs
    ok &= check(a["kind"] == "섹터" and a["target"] == "가상 섹터 (테스트)", "머리 항목")
    ok &= check(a["codes"] == [] and b["codes"] == ["123456"], "종목 장부만 코드 자동 연결")
    ok &= check(len(a["items"]) == 2, "질문 2개")
    q1, q2 = a["items"]
    ok &= check(q1["detail"].split("\n") == ["- 첫 설명: 콜론이 있어도 하위 목록이다.", "- 둘째 설명",
                                             "  - 더 깊은 목록"], "설명 하위 목록·들여쓰기 유지")
    ok &= check(len(q1["numbers"]) == 2 and q1["numbers"][0]["verify"] == "미검증", "숫자 6칸")
    ok &= check(q1["numbers"][1]["value"] == "2억 | 3억", "값 안의 | 는 값에 남김")
    ok &= check(q2["revision"] == "갱신: 예전 둘째 질문" and q2["track"].startswith("★"), "구분·추적")
    ok &= check(q2["extra"] == {"새항목": "모르는 항목도 잃지 않는다"} and q2["numbers"] == [], "모르는 항목 보존")
    ok &= check(a["raw"].startswith("## 장부") and "회사 질문" not in a["raw"], "장부별 원문 분리")
    # 내보내기 → 다시 읽기 하면 같은 내용
    items = [{**it, "extra": it["extra"]} for it in a["items"]]
    again = parse(to_markdown(a, items))[0]
    same = [{k: v for k, v in it.items()} for it in again["items"]] == a["items"]
    ok &= check(same, "마크다운 내보내기 → 다시 읽기 왕복 일치")
    print("\n전부 통과" if ok else "\n실패 있음")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
