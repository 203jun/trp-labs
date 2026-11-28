# TRP Labs

매일 보는 투자 정보를 모은 웹사이트. 사양: `개발사양.docx`, 계획: `개발계획.md`

## 구성

- `backend/kiwoom/` — 키움 REST API 클라이언트 (토큰, 유량제한, 연속조회)
- `backend/collector/` — 데이터 수집기 (종목마스터, 일봉 배치·주봉/월봉 계산, 지표 증분계산)
- `backend/web/` — FastAPI 웹서버 (읽기 전용)
- `db/schema.sql` — SQLite 스키마
- `frontend/` — 정적 프론트엔드 (M2에서 작성)

## 처음 시작하기

```bash
pip install -r requirements.txt
copy .env.example .env      # 열어서 키움 앱키/시크릿키 입력

python -m backend.collector.cli initdb    # DB 생성
python -m backend.collector.cli token     # 인증 테스트
python -m backend.collector.cli master-batch   # 종목 마스터 수집
python -m backend.collector.cli daily-batch --limit 5 --from 20160101   # 일봉 테스트 (5종목, 10년치)
python -m backend.collector.cli daily-batch --from 20160101   # 전 종목 10년치 (수 시간, 다시 돌리면 이어받음)
python -m backend.collector.cli daily-batch   # 매일 증분 (주봉·월봉도 같이 계산)

uvicorn backend.web.app:app --reload      # 웹서버 → http://127.0.0.1:8000
```

## 키움 API 필드 검증

첫 실호출 때는 응답 필드명이 코드의 가정과 다를 수 있다.
`.env` 에 `TRP_DEBUG_DUMP=1` 을 넣고 실행하면 `debug_dumps/` 에 원본 응답이
저장된다. 필드명이 다르면 `backend/kiwoom/tr.py` 만 수정하면 된다.

## 데이터 원칙 (사양)

- 한 번 저장/계산한 데이터는 삭제하지 않고, 신규분만 증분 수집·계산
- ATR14, 110봉 추세 판정은 `indicators_daily` / `indicators_minute` 에 저장
