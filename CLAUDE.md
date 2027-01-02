# TRP Labs — 프로젝트 안내 (Claude 자동 로드)

투자자용 주식정보 웹사이트. 키움 REST/WebSocket API + 네이버 공개데이터로 시세·차트·
투자자동향·재무·뉴스를 수집·저장하고, FastAPI + 순수 JS(lightweight-charts)로 보여준다.
로컬 개발 → 카페24 VPS(`/opt/trp-labs`, https://cantoluna3.cafe24.com) 운영. 방문자는 로그인 후 이용(서버가 앱키로 조회).
코드 저장소: https://github.com/203jun/trp-labs (로컬 push → 서버 `git pull`).
서버는 전용 계정 **trp** 로 웹서버·배치 실행(data/·logs/ 만 trp 쓰기). 서버 CLI 는 `deploy/cli.sh` (root 로 실행해도 trp 로 전환).
DB 백업 매일 05:00(`trp-backup.timer`, data/backups 최근 2개), 맥으로 내려받기 `deploy/pull_db.sh`.

## ⚠️ 절대 규칙 (실계좌 연결)
- `.env`에는 **키움 모의투자 앱키만** 쓴다(`KIWOOM_USE_MOCK=1`, 실계좌 키 미사용 — 2026-11-21 사용자 결정). 그래도 **매매/주문/계좌변경 TR은 어떤 경우에도 호출 금지.**
- 조회성(읽기 전용) TR만 사용: 종목리스트·차트·기본정보·투자자동향·외국인·조건검색.
- 키 값은 사용자가 직접 `.env`에 넣는다. Claude가 키를 요청하거나 코드에 하드코딩하지 말 것.

## 기술 스택
- 백엔드: Python 3.10+ / FastAPI / uvicorn / httpx / websockets (requirements.txt)
- DB: **SQLite 단일 파일**(`data/trp.db`, WAL). 이전 = 파일 복사.
- 프론트: 빌드 없는 순수 JS(ES Modules) + lightweight-charts v5(`frontend/vendor/`)
- DB서버·Node·웹서버(Nginx 등) 불필요.

## 구조
- `backend/kiwoom/` — 키움 클라이언트(client.py: 토큰/유량제한/연속조회), tr.py(TR 정의), ws.py(조건검색 WS)
- `backend/collector/` — 수집기. cli.py(진입점), daily_batch.py(일봉 배치)·period.py(주봉·월봉 계산)·daily.py, fundamentals/investor/foreign/master/conditions.py, indicators.py, runner.py
- `backend/web/app.py` — FastAPI: 로그인 게이트 + 종목 API + 시장분석 API + 정적 서빙
- `backend/web/ledger.py` — 장부 API(/api/ledgers…): 목록·보기(?v=이전 판)·삭제·연결 종목·HTML 자료. 장부는 스터디(study.py)로만 만든다 — 예전 붙여넣기 형식 2(질문 카드·합치기, ledger_items)는 2026-12-09 삭제
- `backend/web/mcp.py` — claude.ai 커넥터용 MCP. 주소 `/mcp/<개인 토큰>`(로그인 게이트 대신 토큰),
  발급 `cli mcp-token 아이디`(재발급 = 이전 주소 무효, `--revoke` 끊기, `--list` 발급·마지막 사용 현황). 조회: 종목 찾기·일봉·투자자동향·리포트공시·장부 목록/읽기·터틀 목록(get_turtle_captures, 날짜별), 터틀 섹터 이유: turtle_reason_start·save_turtle_reason,
  장부 생성: study_start·study_finish·save_ledger, 기업정보: profile_start·save_profile, HTML 자료: html_start·save_html,
  카드: card_start·save_card(계획 칸 포함), 가격대 후보: get_levels(all=true 전부 + 밸류 재료), 매일 점검: daily_list·daily_start·save_daily, 카드 주간 갱신: refresh_list·refresh_start·save_refresh, 아침 시황: market_start·save_market, 마감 점검: market_close_start·save_market_close (쓰기는 save_*, DB만 — 키움 호출 없음). 프롬프트 변수 {기업정보}(source profile) = 섹션별 최신 판,
  없으면 '없음', {가격위치}(source price_pos) = card.price_position(끝에 '가까운 가격대' 한 줄 = 가격대 후보의 바로 위·지금·아래 구간), {가격후보}(source levels) = levels.to_text.
  커넥터 지시(INSTRUCTIONS, 2026-12-31): 숫자는 TRP 도구 값이나 출처 밝힌 웹 자료만·숫자마다 출처·계산은 식과 함께·모르면 모른다.
  study_start·card_start 는 프롬프트 뒤에 **코드에 고정한 지시**(plan.py STUDY_GUIDE·GUIDE + 가격대 후보)를 붙인다 — 사람이 고치는 프롬프트가 아님. MCP 가 채울 때 {리포트공시목록}·{가격위치}는 본문에 있을 때만 계산
- `backend/web/study.py` — **장부 생성(스터디, 형식 3)**: 종목상세 [스터디] → claude.ai 가 MCP study_start(프롬프트 '시작'에
  {카드}·{카드이후변동}·{장부} 채움) → 문답 → "장부 마감"(study_finish = 프롬프트 '끝') → "저장"(save_ledger).
  종목 하나 = 장부 하나, `ledgers.fmt='3'`·raw 통째 교체, 이전 본문은 ledger_versions. 이슈 수 줄면 force 없이 저장 거부.
  카드 이후 변동 = `card_changes()`(카드 저장일 이후 주가·수급·리포트·공시, 나중에 매일 카드 점검도 이걸 쓸 것).
  **프롬프트는 코드** `backend/prompts/<key>.md`(2026-12-19 DB에서 옮김 — 고치려면 파일 수정·커밋·서버 trp-update, 변수 {이름} 목록 = `backend/prompts/__init__.py` VARS,
  서버가 뒤에 붙이는 고정 지시 = plan.GUIDE·STUDY_GUIDE·daily.GUIDE·NO_LEDGER_GUIDE). DB prompts·prompt_vars·prompt_versions 표는 남겨만 둠(안 읽음)
- `backend/web/profile.py` — **기업정보**(종목별 기본 정보 7섹션: 회사 개요·사업 구조·매출 구성·고객·공급망·산업 현황·경쟁 구도·실적 흐름·성장 동력·전망).
  `stock_profiles`(저장마다 새 판), 종목상세 '종목 요약' 카드 안 섹션 버튼으로 보기·판 선택·삭제, [만들기] = claude.ai 새 대화(`TRP 기업정보: 섹션 — 종목(코드)`).
  프롬프트 = '기업정보' 묶음(공통 + 섹션 7개, 본문 backend/prompts/profile_*.md). MCP profile_start = 공통 + 섹션 지시({섹션}은 섹션 이름) + 최신 판(참고용),
  "저장" → save_profile(코드 블록으로 감쌌으면 그 안만, 인사말 앞부분 제거)
- `backend/web/card.py` — **카드**(이 종목의 결론, 장부 = 증거·카드 = 판단). [카드 만들기](장부 화면·종목상세 핵심사항) = claude.ai
  새 대화 `TRP 카드 만들기: 종목(코드)` → MCP card_start(프롬프트 '카드 만들기'에 장부·기업정보·리포트공시·가격위치·이전 카드·카드 이후 변동)
  → 초안·장부 밖 대조·자체 점검 → "저장" → save_card(칸별 JSON 6칸: 한 줄(처음 보는 사람도 이해하는 완결 문장)·투자포인트(= drivers, 화면·프롬프트 이름 2026-12-19, '무엇' = 8~20자 이름표 — 매일 점검이 이 이름으로 부름, 근거 = '이슈 n · 짧은 제목')(≤3, 포기 조건)·리스크(≤3)·섹터(이름·업황 지금 + 호재·악재 각 ≤4, 항목 = 무엇·자세히·이 종목·출처,
  종목 아닌 섹터 전체 이야기 — 장부 중심, 더 중요·최근 것은 기업정보·리포트·웹 검색으로 보태고 출처에 '장부에 없음')·일정·장부 밖 점검). 동인·리스크 '지금 상태'는 문장(숫자 하나만).
  행동 조건(살·접을)은 2026-12-11 뺌(포기 조건의 반복).
  **계획 칸**(2026-12-18, 2026-12-25 다시 짬, `backend/web/plan.py`, data.plan): 가격선 넷 위 2·위 1(현재가 위 — 먼저·그다음 막힐 곳)·아래 1(먼저 받칠 곳)·아래 2(무너지면 계획 다시 볼 곳) + 기다리는 것(≤3) + 한 줄(note) + mode(auto|manual).
  **선은 AI 가 고름(2026-12-31, mode ai)**: 카드 만들기(card_start 뒤 plan.guide_text = GUIDE + 서버 자동 선(참고) + `levels.to_text(all_zones=True)` 후보 전체 + `levels.valuation_text` 해마다 EPS·BPS·연말 PER·PBR)에서 AI 가 카드 판단에 맞춰 선 넷 + 선마다 reason + **알림 선**(alert ≤ 2, watch = 닿으면 볼 것 필수)을 save_card plan.levels 로.
  서버 검사 `_check_ai`: 후보 구간 ±2% 밖·쪽 틀림·리포트 목표가만 있는 구간 = 그 칸만 빼고 `_fill`(서버 자동 선, src auto)로 채움 + plan.notes(save_card 응답 plan_notes) · 순서 틀림·알림 넘침·watch 없음 = 저장 거부. 선마다 src ai|auto|manual, 화면 'AI 선택'·선 옆 AI/서버 배지·◆ 닿으면.
  서버 자동 선(`auto_pick`, levels 안 보낼 때·빈 칸 채우기): 가격대 후보 구간(지금 걸친 구간은 가운데가 현재가 위/아래로) 중 가까운 3개에서 점수(겹침 + 구간 안 최근 사건 60일 +1·120일 +0.5, levels.zones 의 recent) 최고와 1 안이면 더 가까운 것, 모자라면 참고 고저 구간. why 도 서버가 근거로 씀. plan.GUIDE·STUDY_GUIDE 에 사건 백테스트 결과(2026-12-30): 선은 아무 선과 같음 = '다시 볼 자리'로만, 돌파·거래 폭발·최대거래 양봉·눌림목은 카드 근거·waiting 으로 쓰지 않음, 차트로는 52주 고점 근접·신고가만. 관점(단기·스윙)은 안 씀. 화면 [직접 고르기]([서버로 다시 고르기] 버튼은 2026-12-31 뺌 — API POST /api/stocks/{code}/plan/auto 만 남음)(stock/cards.js, plan-zones 목록에서 칸마다 선, PUT /api/stocks/{code}/plan = manual — 후보 ±2%·순서 검사).
  재정렬 = `realign()`: 주간 갱신 저장 때마다(자동 선은 다시 고름, 직접 고른 선은 가격이 넘었거나 후보에서 빠졌을 때만, **AI 선은 저녁 배치(--crossed)가 안 바꿈** — 주간 갱신에서 AI 가 plan.levels 를 다시 보내거나(넘음·빠짐·판단 바뀜 때), 안 보내면 넘었거나 빠진 AI 칸 + 서버가 채운 칸만 서버 자동 선), `cli plan-realign [--code] [--dry]`(예전 관심·조심·저항·과열 계획 → 새 선, 바뀐 것만 새 판, 기준일·판단 시각 유지).
  매일 점검 plan_position 은 아래 1 = 예전 관심, 아래 2 = 예전 조심, 위 1·위 2 = 예전 저항으로 계산(예전 계획도 읽음). 보기 = card_view.js planHtml.
  가격 위치는 재료로만(저장 안 함 — 매일 바뀌는 숫자는 매일 점검 몫). `ledger_cards` 한 줄 = 한 판(data JSON + raw 마크다운 =
  {카드} 변수, checks = 일정 날짜). 2026-12-10 이전 붙여넣기 카드는 data 없음 → 화면은 raw 를 글로. 보기 `common/card_view.js`·`card.css`.
  프롬프트 '카드' 묶음 = 카드 만들기(card) + 매일 점검(card_daily, daily.py)
- `backend/web/daily.py` — **매일 점검**(2026-12-12): claude.ai 예약 작업(평일 배치 뒤 새벽)이 MCP daily_list(기준일 =
  meta daily_final_through, 배치 상태, 대상 = 관심(★) 종목 + 신호 난 대기 종목 `signal_targets()` + 알림 선에 닿은 종목(등급 셋)) → 종목마다 daily_start
  (프롬프트 '매일 점검'에 {카드}·{오늘데이터}(최근 10거래일 주가·거래대금·수급·공매도, 지난 점검 이후 리포트·공시, 카드 일정)·
  {가격위치}·{점검기록}·{장부}) → 웹 검색으로 뉴스 → save_daily(사용자 확인 없이, 종목·기준일당 한 줄 덮어씀). 뉴스는 서버가 안 모음.
  **◆ 알림 선 도달(2026-12-31)** `plan_touch()`: 카드 알림 선 구간에 그날 고가·저가가 닿음(같은 선은 계획 정한 날부터 TOUCH_GAP 20거래일 안에 닿은 적 있으면 다시 안 알림) → daily_list 대상(초관심·관심·체크 모두, 상한 없이, reason '선 도달: 아래 2 41만 도달') · 조용한 날 아님 · plan_pos.touch 로 저장 · {오늘데이터} 계획 자리에 '◆ 알림 선 도달 … 닿으면 볼 것' → AI 가 summary 첫머리에 답 · 아침 판·텔레그램 아침 맨 위 '◆ 아래 2 41만 도달 — 볼 것'(체크 종목은 도달한 날만 아침 판에) · 점검 상세 맨 위(daily_view.touchHtml). 알림(verdict)은 안 바꿈.
  ◆ 더 보이는 곳: 관심종목 목록 점검 칸 '◆ 아래 2 41만 도달'(tiers.js tc-touch) · 아침 시황 {내종목}에 기준일 도달 줄 · 마감 점검 {내종목장중}·화면·텔레그램 내 종목에 장중 ◆(daily.alert_near: 오늘 고가·저가가 닿음 또는 3% 안, 20거래일 규칙 없음, mine[].alert).
  **◆ 기록·채점** `backend/web/touches.py`: 점검 저장(_store) 때 도달을 `line_touches`(종목·날·선, src·이유·볼 것·그날 한 줄)에 → 채점은 읽을 때 5·20거래일 뒤(아래 선 = 종가가 하단 −2% 아래 안 감 '지킴'/'깨짐', 위 선 = 상단 +2% 위 안 감 '막음'/'돌파', 등락·시장 대비), 묶음 전체·아래/위·AI/직접. 화면 = 설정 '알림 선 기록' 탭(touches/touches.js, /api/line-touches[?code=]) · 텔레그램 주간에 한 줄
  **알림(2026-12-25, 예전 '판정' — 화면 이름 알림·신호·소식)** 재점검 review > 이탈 care > 돌파 brk > 근접 near > 관망 wait, 화면 이름은 선까지(plan_pos.label '아래 1 이탈', _row verdict_label).
  가격 알림 = 서버 `plan_position()`: 아래 1(더 내려가면 아래 2) 구간 아래 마감 = 이탈 · 위 1(위 2) 위 마감 = 돌파 · 아래 1 구간 안·위 3% 안 / 위 1 구간 안·아래 3% 안 = 근접(둘 다면 가까운 쪽) · 선 사이 = 관망.
  선 다시 맞춤 = 저녁 배치 마지막 단계 `deploy/run_plan_realign_batch.sh|.ps1`(`cli plan-realign --crossed`, 카드 있는 모든 종목, 종가가 넘은 선만, DB만) — 바꾸기 전 선은 plan.before{base_date, levels}에 남겨 그날 점검(plan_position)은 그 선으로 이탈·돌파를 알림. 그날도 사다리·위치 줄은 카드의 지금 선(카드와 같은 숫자), 깨진 옛 선은 '이전 선 45만 이탈'(label·line·crossed role)로만. 선 이름은 위치로 다시 붙임(daily._numbered: 위는 낮은 것부터 위 1·2, 아래는 높은 것부터 아래 1·2 — 예전 관심·조심이 뒤집힌 카드 때문). 점검 저장(_store) 뒤에도 같은 것(apply_realign) 한 번.
  가격 자리(2026-12-25 다시): 설명 없이 사다리(위 선 · 오늘 종가(전일비) · 아래 선, 넘은 선 '돌파'·'이탈') + 넘거나 깨진 날만 '넘은/깨진 자리' 뜻 = AI level_note(서버 근거 why 를 쉬운 말로, 없으면 why). 위치 한 줄 plan_pos.line = '위 50만 +6.2% · 아래 45만~48만 안' / '위 1 51만 돌파'.
  신호 칸(2026-12-25): 저장 때 data.signals = signals.daily_signals() — 칩(추세 + 최근 사건 + 일정) + 칩마다 자세한 설명(숫자 — 눌림목 20일선 거리·최대거래 몇 배·동반 매매 외국인/기관 금액 등) + 수급 현황(flow_streak: 외국인·기관 각각 며칠째 순매수/순매도·금액). 화면 순서 한 줄 → 가격 자리 → 신호 → 오늘 일…, 신호 칸 없는 예전 기록은 흐름 줄.
  재점검은 AI 가 review_effect(호재·악재, review 면 필수)를 함께 → 화면 배지 둘 [재점검][악재] (daily_view.verdictChip·effectChip, _row verdict_effect), 같은 재점검끼리 악재 먼저.
  색(2026-12-25, 2026-12-30 돌파는 무색 — 사건 백테스트: 선 돌파 뒤 20일 약함, 텔레그램 ⬆️): 빨강 = 호재, 파랑 = 이탈·악재만 — 재점검 무색, 근접·관망·점수 점은 무색. 카드 계획 선은 위(위 2·위 1) 빨강·아래(아래 1·아래 2) 파랑, 매일 점검 사다리 선은 무색. 카드 일정 D-3 = 신호 칩(알림 안 바꿈). 예전 도달 zone → 근접, 예전 역할 관심·조심·저항·과열 → 아래 1·아래 2·위 1·위 2 로 읽음.
  (이하 예전 설명) 판정(2026-12-18 3단계) 재점검 review > 이탈 care > 도달 zone > 근접 near > 관망 wait.
  계산(PLAN_RULES: 이탈 = 조심 구간 아래 마감 · 도달 = 관심 구간 안 또는 관심 아래·조심 위 · 근접 = 관심·조심 위 3% 안·조심 구간 안·날짜 정해진 카드 일정 D-3 · 저항 돌파·과열은 칩만),
  AI 는 verdict 를 review/normal 둘로만. 최종 = 무거운 쪽(data.final·plan_pos·ai_verdict, verdict 칸 = 최종).
  **결과 5칸(2026-12-19 정리)**: 한 줄 summary · 가격 자리(서버 plan_pos, levels[] = 계획 가격대 + 종가 대비 % + focus → 화면 사다리 daily_view.ladderHtml) ·
  오늘 일(happened + items[] 근거: effect 호재/악재/중립·kind·text·part·source·date·url, 최대 8) · 투자포인트·리스크와 연결(hits[]: 닿은 것만, 번호 말고 이름) · 다음에 볼 것 next
  + 한 줄 바로 아래 흐름 한 줄(data.pos). 화면 순서 = 한 줄 → 흐름 → 가격 자리 → 오늘 일 → 연결 → 다음에 볼 것. 소식 칩 alerts 는 서버가 items 앞쪽 호재·악재 2개로 뽑아 저장(목록·아침 판·텔레그램).
  예전 칸(alerts·news·card_links·conditions)으로 오면 normalize 가 items·hits 로 바꿔 받고, 예전 기록은 화면이 예전 모양 그대로 그림.
  {오늘데이터} 앞에 '계획 자리', daily_start 프롬프트 뒤에 고정 지시 daily.GUIDE. 예전 판정(none·info→관망, watch→근접, hit→이탈)은 읽을 때 새 이름(vcode).
  장부 없는 종목(대개 신호 대기 종목)은 daily_start 가 NO_LEDGER_GUIDE 를 더 붙임 — 카드 대조·매매 체크 없이 신호 원인·공시 원문·리포트·뉴스·업황을 리서치한 만큼, 재점검 = 관심으로 올려 볼 만한 큰 일, 저장 때 data.no_ledger → 화면 '장부 없음' 칩.
  관심·대기 목록 점검 칸(2026-12-26) = 알림 + 재점검 호재·악재 배지 + '어제' + 한 줄 요약(넘치면 …) + ⚑ 행동 규칙(위치 줄·조용·소식 수는 뺌 — 누르면 상세). 매수·매도 권하지 않음. 카드와 대조·매매 체크 표시는 **호재·악재·무관 셋 고정**(2026-12-12,
  화면은 무관을 '변화 없음 N개'로 접음). 자리는 AI 가 안 쓰고 서버 `position_tags()`가 고정 기준(POS_RULES: 가격 250일 구간·
  추세 종가/20일/60일선·수급 외국인+기관 20일 순매수÷거래대금 ±3%·거래 5일/20일 1.5·0.7배)으로 계산해 저장 때 data.pos 로 붙임.
  한 줄(summary) 최대 80자. daily_list 의 new_data=false(지난 점검 뒤 새 일봉 없음)는 건너뜀.
  **조용한 날**(2026-12-19): daily_list 가 먼저 `auto_quiet()` — 가격 판정 관망·칩 없음·하루 ±3% 안·거래대금 20일 평균 1.5배 미만·그날 신호 사건 없음·지난 점검 뒤 공시·리포트 없음·직전 재점검 아님이면
  AI 없이 서버가 저장(data.quiet, 화면 '조용'). 조용한 날 3일 연속이면 다음 날은 AI(뉴스 확인). 기준 QUIET_* (daily.py), 설정 매일 점검 탭에 설명
  `daily_checks` 테이블. 보기: 종목분석 관심·대기 목록에서 종목 아래 판정 + 한 줄(종목 왼쪽 판정 색 띠, 목록 위 판정 요약 줄 = 누르면 그 판정 종목만, 제목 옆 종목 수, 누르면 상세 — 높이 280px 고정·안에서 스크롤, 판정 무거운 순 정렬, 오늘(최신 기준일) 점검만 그대로·전 거래일 점검은 흐리게 '어제'·그 전은 목록에서 숨김(기록은 안 지움 — 종목상세·{점검기록}에 남음) — stock/tiers.js,
  /api/daily-checks/latest), 종목상세 '매일 점검'(stock/daily.js, 최근 20건), 공용 common/daily_view.js·daily.css
- `backend/web/chart_read.py` — **차트 풀이 재료**(2026-12-26): 서버가 차트 사실을 평문으로 계산(`facts()`, 저장 없이 그때그때, 최대 10개) — 장대양봉 뒤 숨고르기(+5%·거래 2배, 뒤 거래 ≤60%·몸통 절반 위)·골든/데드크로스(20/60일 10일 안, 5/20일 3일 안, 주봉 20/60주)·60·120일선 방향 전환(5일 기울기)·이평 위로 올라섬/깨짐·정배열/역배열·주봉 20·60주선 전환·저점 뒤 오른 동안 누가 샀나(투자자동향 합)·최근 30일 좋은/나쁜 공시·리포트 뒤 지금 위치·거래 마름/폭발.
  매일 점검 {오늘데이터}에 '## 차트 사실' → AI 가 chart_note(차트 풀이 3~6문장, 예측·권유 없이) 저장, 저장 때 data.chart_facts. 화면 = 신호 칸 아래 '차트 풀이'(AI 글 + 접힌 사실 목록, 조용한 날은 사실 목록만). 제목 옆 [차트 보기] 배지 = 창 안에 종목상세 차트(iframe /stock?code=…&view=chart — detail_main 이 body.chart-only, 머리·검색·다른 섹션 숨김). 외국인 지분율은 저장 안 해 순매수 합만
- `backend/web/signals.py` — **신호 칩**(2026-12-12): 저장 없이 DB(일봉·투자자동향·공시·리포트)로 그때그때 계산(화면·새벽 점검 같은 함수).
  **색·순위 = 사건 백테스트 #3(2026-12-30, 시총 1,000억+, 20일 뒤 평균 대비)로 맞춤**: 빨강 = 평균보다 나았던 것(52주 신고가·52주 고점 근접·추세 상승), 파랑 = 못했던 것, 회색 = 차이 없음·믿기 어려움(60일 최대거래 양봉·20일 신고가·20일/52주 신저가·눌림목·추세 바닥 → 상승). 새 신호 '52주 고점 근접'(near_high, 1년 최고가 아래 price.near 5% 안에 처음, 순위 6). 바닥 → 상승 전환은 혼자서 점검을 안 부름(wait_targets 약한 신호). 기존 설정의 바뀐 신호 순위·예전 기본 설명은 db._signals_retune 이 한 번 지움(signals.RETUNED). 공시·리포트·수급은 데이터가 몇 달치라 그대로.
  `signal_settings` = 설정만(켜기 = 대기 종목 점검 대상·기준 숫자 params(묶음 줄)·설명 note, 줄 없으면 코드 기본값). 칩 색 셋 = 좋음 빨강·나쁨 파랑·중간 회색.
  묶음: 공통(사건 칩 표시 5거래일·대기 점검 하루 상한 20(관심 종목은 상한 없이 전부)·혼자서도 점검하는 대표 순위 6) · 추세(상태, 칩은 이름만 — 정배열 상승·역배열 하락·혼조는 52주 구간 50%로 바닥/천장,
  새 추세 2거래일 연속이어야 전환, 전환 칩 '바닥 → 상승' + 작은 날짜 12.10 — 사건 칩도 날짜는 작게) · 가격·거래(60일 최대거래 양봉/음봉/중간 ±3%, 20일·52주 신고가·신저가 — 같은 날 52주면 20일 생략) ·
  눌림목(2026-12-25, 2026-12-30 회색·순위 10, 묶음 pb: 종가 > 60일선·20일선 > 60일선 + 20일 최고가 대비 5~15% 하락 + 종가 20일선 ±3% + 5일 거래량 < 20일 평균의 70%, 처음 채운 날) · 수급(동반 매수·동반 매도: 외국인·기관 동반 순매수/매도 3일째 + 합 ≥ 거래대금 3%, 칩 숫자 = 이어진 날) · 공시(제목 단어로 나쁨→좋음→중간 순 분류, 정정·목록 밖은 무시,
  단어 목록은 설정에서 고침, 내용 판단은 매일 점검 AI) · 리포트(같은 증권사 바로 전 리포트와 목표가·의견 비교, 목표가 유지는 기본 점검 꺼짐).
  대기 종목은 기준일에 켜진 사건이 나면 daily.signal_targets → 매일 점검(reason '신호: …') — 강한 신호(순위 ≤ 6)·추세 전환은 하나로, 약한 신호는 같은 날 둘 이상일 때만, 상한 넘으면 가장 강한 순위 → 사건 수 순. {오늘데이터}에 신호 목록도 들어감.
  보기: 종목상세 머리 = 기본·추세·신호 세 줄(stock/hero.js) · 관심·대기 목록(추세·신호 없으면 '-', PC 는 추세·신호 한 줄, 좁은 화면은 두 줄) 가격 옆 최근 20거래일 종가 선 그래프(20일 전보다 오르면 빨강·내리면 파랑, 점선 = 20일 전 종가, 빈 점 = 10일 전, 마우스 = 10·20일 등락, /api/tiers spark·chg10·chg20)·이름 아래 추세 줄·신호 줄(신호 줄은 대표 사건 1개 = 대표 순위(RANK, 설정에서 고침 = 신호 줄 params.rank) 가장 높은 것, 같으면 최근, 나머지 +N, /api/signals/tiers)·종목상세 신호 줄은 전부(/api/stocks/{code}/signals)·설정 '신호' 탭(signals/signals.js, 로그인 사용자 모두 — 위 '대표 순위 · 점검 기준'에서 순위(짝은 함께)·혼자서도 점검 기준선을 바꾸고, 신호별 '대기 종목 점검' 스위치는 누르면 바로 저장. 기준 숫자·설명은 보기만).
  같은 신호가 표시 기간 안에 여러 번 나면 stock_signals 가 하나로 묶음(가장 최근 날짜 + '3번'·같은 날 '2건', 설명에 날짜들 — 2026-12-26).
  매일 점검 자리 칩 '추세'도 이 단계를 씀
- `backend/web/actions.py` — **행동 규칙**(2026-12-25): 모든 종목에 똑같이 적용하는 '이런 일이 나면 이렇게 한다'. 규칙 = 조건 몇 개(모두 맞아야 — 신호(그날 난 사건)·가격 알림·추세·1년 범위 위치(종가·그날 고가)·그날 등락·거래량÷20일 평균·20일 고점 대비) + 문구(가지고 있다면 / 없다면).
  표 `action_rules`(규칙 '고점 장대 음봉' = 60일 최대거래 음봉 + 등락 −5% 이하 + 그날 고가 1년 범위 85% 이상 → 비중 50% 축소). 매일 점검 저장(_store) 때 맞는 규칙을 data.actions 로 → 화면 알림 아래 '⚑ 이름 — 가지고 있다면: …'(daily_view.actionsHtml)·관심 목록 칩·아침 판(관망이어도 오늘 볼 종목)·텔레그램, {오늘데이터}에도, 규칙이 맞으면 조용한 날 아님.
  규칙은 코드 `DEFAULT_RULES`(웹서버 시작 때 이름으로 맞춰 넣고·고치고·빠진 건 지움, 켜기/끄기만 DB 유지). 설정 '행동 규칙' 탭(actions/actions.js, /api/action-rules GET · PUT {enabled})은 켜기/끄기만. 예측 아님 — 미리 정한 대로 하는지 확인용
- `backend/web/classify.py` — **종목 분류**(2026-12-16, 만드는 중): 섹터 1 · 세부 업종 1 · 테마 최대 3(핵심 core·관련 related, 관련 매출 비중 pct 대략) + 한 줄 근거.
  재료 = 네이버 기업개요(`stock_summaries`, `cli overview-batch` 매달 첫 토요일 `trp-overview.timer` — 처음 한 번 enable 필요) + 키움 업종(stocks.sector, 그대로 둠) + 키움 테마(sector_kw_members).
  이름 사전 `class_terms`(sector·industry(parent=섹터)·theme, status active·off, 초안 = backend/class_defaults.py, 비었을 때만 initdb 가 넣음).
  **사전은 AI 가 스스로 관리(사람 승인 없음)**: save_class 의 new_terms 로 업종·테마 추가(비슷한 이름 있으면 거부 — 섹터는 추가 불가), 다 돈 뒤 class_review(작은·큰 테마, 비슷한 쌍) → class_terms_edit(rename·merge·remove), 전부 `class_terms_log`.
  테마 = 시장에서 함께 움직이는 묶음만(기술수출 같은 사업 방식·한두 종목짜리 좁은 기술은 빼고 근거에). MCP class_list(40개씩, part/parts 로 나눠 돌리기)·save_class(사전 밖 이름 거부).
  사람 수정 = 종목상세 머리 '분류' 줄 [고치기](stock/classbox.js, PUT /api/stocks/{code}/class): 목록에서 고르거나 새 이름 입력(비슷한 이름 있으면 409 → 확인 후 추가), 'AI 분류로 되돌리기' = manual 해제.
  우선주는 따로 분류 안 함 = 보통주 분류를 읽어 보여 줌(저장 안 함, `pref_map` — 끝자리 0 코드가 있고 이름이 보통주 이름으로 시작, 보통주 거래정지면 따로 분류). 화면 '보통주(…) 따름', 고치면 보통주가 바뀜, 테마 구성 종목엔 보통주만.
  `stock_class`(manual=1 = 사람이 고침 → 자동 분류가 안 덮음, 그 뒤 기업개요 바뀌면 '다시 보기')·`stock_class_themes`·`stock_class_log`(바뀐 것만).
  다시 분류 = 분류 없음·재료 지문(기업개요 숫자 뺀 글 + 키움 테마, v2) 바뀜·180일 지남. 지시문: 키움 테마가 사전 테마와 맞으면 related, '지배구조·상법개정'은 경영권 분쟁·지배구조 개편·자사주 소각 의무화 대상만(지주라서 붙이지 않음), 밸류업은 주주환원을 실제로 발표·실행한 종목만(저PBR·금융·지주라서 붙이지 않음) (2026-12-16).
  사전 초안에 나중에 더한 테마는 db._CLASS_TERMS_ADD 로 기존 DB 에 한 번 넣음.
  보기 = 종목찾기 '분류 둘러보기' 탭(sector/classview.js, 주소 #class:…): 왼쪽 섹터 › 세부 업종 / 테마(핵심+관련 수) 목록(/api/class/tree), 오른쪽 고른 묶음 하나의 종목 + 시세(현재가·전일비·20일 선 그래프·10·20일 등락·시총, 근거는 종목 아래 둘째 줄, /api/class/group — 한 묶음씩이라 가벼움), 테마 칩·업종 누르면 그 묶음으로 이동.
  직접 고친 분류 되돌리기 = `cli class-undo-manual [--code …] [--yes]`(2026-12-27, --yes 없으면 '지금 → 되돌림'만 보여 줌): manual=1 종목을 마지막 AI 저장(stock_class_log actor ai…) 분류로 + manual 해제, 관련 비중 pct 는 같은 테마면 유지, 사람이 추가한 업종·테마 이름 중 쓰는 종목 없는 것은 끔(class_terms status off·class_terms_log remove).
  분류 지우기(다시 분류하게) = `cli class-reset --since YYYY-MM-DD|--code …|--all [--manual] --yes`(--yes 없으면 대상만 보여 줌, 사전은 그대로, 기록 stock_class_log after=NULL). 예약: 매달 첫 일요일 새벽 claude.ai 예약 작업 'TRP 종목 분류'. 예정: 관심 목록 표시, 설정 '분류' 탭, 주도섹터 E3·구성 종목 초안
- `backend/web/levels.py` — **가격대 후보**(2026-12-17, 카드 '계획' 칸 재료 — 1단계): 저장 없이 DB 로 그때그때 계산, AI 는 가격을 만들지 않고 이 후보에서 고르기만(2단계 save_card 가 ±2% 검사 예정).
  후보 묶음 = 차트(3% 안 2번 이상 닿은 스윙 고점·저점 — 현재가 위·아래 2개씩, 120일 최대 거래일(평소 2배+)의 저가·고가·시가·몸통 절반) · 매물대(250일 가격대별 거래대금 상위 마디) ·
  평균단가(실적 잠정 공시·250일 저점·고점·최대 거래일 다음 날부터 거래대금÷거래량, 최대 3) · 이평(120·240일) · 참고(겹침에 안 세고 혼자서는 구간을 못 만듦: 심리 = 딱 떨어지는 가격 위·아래 1개) ·
  수급(외국인·기관 60일 순매수 합이 + 일 때 순매수한 날 평균가) · 밸류(지금 BPS × 과거 연말 PBR 최저·중간·최고, 다음 해 예상 EPS × 과거 연말 PER — 연말 3년 이상, 재무 = consensus 먼저 없으면 stock_financials) ·
  리포트(90일 증권사별 최신 목표가 최저·중간, 목표가 하향) · 참고 고저(2026-12-20, 배지 '고저': 1년·3년·가진 데이터 전체(약 10년) 최고가·최저가 — 긴 기간은 더 높거나 낮을 때만, 겹침에 안 세고 혼자면 약한 구간 ●○○(z.ref_only, 지킴 % 없음, 먼저 볼 구간에 안 듦), 예전 '돌파 감시' 줄 대신). 현재가 0.5~2배 밖은 버림, 2.5% 안이거나 겹치면 한 구간, 겹침 = 서로 다른 묶음 수. 계산 가격은 유효숫자 3자리.
  성적표(150종목 5년)로 뺀 것(2026-12-18): 250일·3년 고저(정식 묶음에서 빼 참고 '고저'로), 안 메운 갭, 기준봉 규칙(직전 20일 2.5배·몸통 4%).
  구간마다 prob = 성적표 json 의 prob 표(방향|겹침|폭 0~1·1~3·3~6·6+% → 20일 지킴 %·같은 폭 기준선 %, 칸 표본 100 미만이면 폭 합친 값, 파일 바뀌면 다시 읽음) → 화면 '지킴 N%'(기준선보다 10%p+ 이면 주황, 마우스 = 설명), {가격후보}에도.
  먼저 볼 구간(z.key, `key_zones()`) = 겹침 2+·지금 걸친 구간·현재가 바로 위·아래 하나씩 — 화면 처음과 `to_text()`(프롬프트 {가격후보}용)는 이것만. `compute(conn, code, asof)` = 그날까지 데이터로.
  보기 = 종목상세 '가격대 후보'(매일 점검 아래, stock/levels.js, /api/stocks/{code}/levels — 먼저 볼 구간, [약한·먼 구간 N개 더 보기], 누르면 근거). 체크박스 = 위 차트에 그리기(일·주·월·분봉 모두 유지, 종목 바뀌면 지움): 구간 = 가로 띠(stock/level_bands.js 프리미티브, 위 빨강·아래 파랑·지금 주황, 겹침 3+ 진하게) + 위·아래 점선(이름표 ●●● 54.5만~56.3만), 후보 하나 = 근거 묶음 색 점선(chart.setLevels). [강한 구간(●●●)]·[보이는 구간 모두]·[모두 지우기]·[차트 보기 ↑].
  **가격선 재료 점검**(2026-12-30, tools/levels_check.py, `cli levels-check [--code] [--no-kiwoom] [--days 750] [--max-kiwoom 40]`, 저장 안 함 → DB 폴더 levels_check.txt): 1) 전 종목 일봉 하루 ±31% 넘는 변화(수정주가 안 된 분할·무상증자 의심 — 일봉 배치는 확정일 뒤만 다시 받음) 2) 등급 종목 + 1)에 걸린 종목을 키움 ka10081(수정주가, 읽기 전용, kiwoom_batch 잠금)로 받아 DB 종가와 비교 3) 등급 종목 카드 선·오늘 자동 선 거리·폭·겹침, 넓은 구간(≥5%), 밸류·리포트 후보 4) 재무 출처·결산월·실적 연수·예상 EPS·적자 + 요약.
  **가격대 성적표**(2026-12-18, backend/collector/levels_backtest.py, `cli levels-backtest [--code|--sample 150] [--years 5] [--step 5]`, DB 읽기만 → DB 폴더 levels_backtest.json):
  과거 기준일마다 그날까지 데이터로 구간 계산(밸류 제외) → ±20% 안 구간에 20거래일 안 처음 닿으면 시험 → 5·20일 지킴(구간 밖 2% 넘게 마감 안 함)·튕김(깨지기 전 반대로 3%),
  기준선 = 같은 날 같은 거리 아무 가격(±3·6·10·15%, 폭 0.5·2·4.5·8%) — '나음' = 거리×폭 칸을 맞춘 지킴 % 차이(넓은 구간이 저절로 잘 지켜지는 착시 제거). 겹침별·지지/저항·묶음별·종류(kind)별·거리별·폭별 표. 결과로 기준 숫자·묶음 무게를 고칠 예정.
  **계획 백테스트**(2026-12-25, backend/collector/plan_backtest.py, `cli plan-backtest [--code|--sample 150] [--years 5] [--step 5]`, DB 읽기만 → DB 폴더 plan_backtest.json):
  기준일마다 후보 구간으로 위 1·위 2·아래 1·아래 2 → 다음 날 시가 매수, 목표(위 1|위 2 하단 지정가)·손절(아래 1|아래 2 하단 −2% 종가)·관점 기간(10·40·120일) 끝, 비용 0.25%.
  비교 = 같은 손절·목표 거리로 무작위 종목·날짜, 나음 = 평균 − 비교, 손익비·겹침별, 앞/뒤(마지막 1년) 나눔. 첫 결과(로컬 150종목): 나음 ±0.2%p 안팎 = 선만으로는 기댓값 없음.
  **효과 백테스트**(2026-12-25, backend/collector/factor_backtest.py, `cli factor-backtest [--years 9]`, DB 읽기만 → factor_backtest.json): 5일마다 전 종목(우선주·20일 평균 거래대금 5억 미만·1,000원 미만 제외)을
  모멘텀 12-1·3개월·52주 고점 근접·5일 반전·거래 폭발·RSI·볼린저 %B 로 5등분 → 다음 날 시가 매수 5·20·60일 뒤 시장 평균 대비 초과 수익, 위−아래·t(겹침 보정)·해마다·앞/뒤. 상장폐지 종목 없음(생존 편향).
  첫 결과(로컬): 최근 급등·거래 폭발·과매수(상위 20%)는 5일 뒤 −0.3~−0.45%p(t −3.5~−4.8, 해마다 대체로 같은 방향), 3개월 모멘텀도 반대(t −2.4), 52주 고점 근접은 60일 +2.9%p(t 2.1, 2021년부터만), 12-1 모멘텀은 약함.
  **선 백테스트**(2026-12-25, backend/collector/line_backtest.py, `cli line-backtest [--sample 150] [--years 5]` → line_backtest.json): 매일 점검 판정 후보 비교 — 계획 선(auto_pick, 5일마다) vs 이평 20·60·120일의 돌파·이탈·위 근접·아래 근접(3%) 뒤 5·20일 초과 수익·이어짐.
  첫 결과(로컬): 둘 다 대부분 ±0.5%p 안. 돌파 뒤 5일은 오히려 약함(계획 위 1 −0.36·이평 120일 −0.39, t≈−2.8), 계획 위 1·위 2 근접 뒤도 약함(−0.3~−0.55, t −3~−4 — 저항이 막는 쪽). 돌파 뒤 이어짐 5일 57~60%·20일 약 50%.
  **신호 백테스트**(2026-12-25, backend/collector/signal_backtest.py, `cli signal-backtest [--years 5]` → signal_backtest.json): 신호 탭 신호(지금 설정 규칙 그대로)가 난 뒤 5·20·60일 초과 수익(전 종목, 거래대금 5억+).
  첫 결과(로컬 5년): 60일 최대거래 양봉 20일 −1.6%p(t −11, 앞·뒤 같음) · 20일 신고가 −0.7 · 20일·52주 신저가 +0.5·+1.5(생존 편향 주의) · 52주 신고가 +1.6(t 6.8) · 바닥→상승 전환 −1.5 · 천장→상승 +0.7 · 유상증자 공시 −4.4(4개월).
  **사건 백테스트 엔진**(2026-12-30, backend/collector/event_backtest.py — 앞으로 백테스트는 여기에 사건만 끼움, 기존 다섯 개는 차차 옮김): `cli backtest [--sample N] [--years 10] [--jobs 1] [--min-cap 억] [--only lines,hl,signals,actions,pullback] [--split-all]`(서버 1GB → 작업 1개, --min-cap = 그날 시총(지금 상장주식수 × 그날 종가) 이상인 날만 — 과거 시총은 DB 에 없음, stock_info 는 2026-11 부터), 다시 보기 `cli backtest-show [--id|--list|--split-all|--key 글자,…]`(key = 그 사건은 판정과 상관없이 나눔별로). DB 읽기만 → 끝에 `backtest_runs`(한 줄 = 한 실행, summary = 사건마다 통계·판정) + DB 폴더 backtests/<id>.json(나눔까지), 지난 실행 대비 판정 바뀐 것 출력.
  사건 = 가격선(A 지금 auto_pick · B 강한 곳 ±20% 점수순 · C 이름 있는 자리 최대거래일 고가·저가·스윙 고점·저점·120일선 · F 아무 선 3·6·10%) 위 선 돌파·근접 / 아래 선 진입·이탈 + 1년 최고가 돌파·최저가 이탈 — 유지 0·1·3·5일(사건 날 선 고정, 같은 선·사건 20일 안 다시 안 셈) · 신호 탭 신호 전부(눌림목·추세 전환·상태 포함) · 행동 규칙(가격 알림 조건 있는 규칙은 건너뜀) · 기준봉 눌림(2026-12-30: 60일 최대거래 양봉 뒤 20일 안 처음 저가·몸통 절반까지 내려왔다가 그 위에서 마감한 날, 기준봉 저가 아래 마감이면 끝, 유지 0·1·3일, 나눔 + 기준봉 위치 — 기준봉·60일 최대거래 양봉은 기준봉 날 갈래마다 따로 사건으로 — 위치 저점(1년 범위 20% 미만)·중간·고점(80%+, HIGH_POS)·고점 아님, 배열 큰 정배열(20>60>120)·작은 정배열(5>10>20, 큰 정배열 아님)·역배열(20<60<120)·혼조). 추세 상태(5일마다)는 2026-12-30 뺌(사건 아님 — 전환만). 눌림목은 + 정배열(20일선 > 60일선) 시작 뒤 첫 번째·두 번째·세 번째 이상(20일선이 60일선 아래로 가면 다시 셈), 큰 정배열(60일선 > 120일선)·120일선 아래 따로. 돌파 묶음(breakout): 전고점 돌파(최근 120일 확정 스윙 고점 중 어제 종가 위 가장 가까운 것 위로 마감, 막힘 1·2·3번+(3% 안에 닿은 번, 5일 넘게 떨어져야 다른 번)·거래 2배+/보통·막힘 2번+ & 거래 2배+) · 박스권 돌파(60일 고저 폭 25% 이하 → 박스 위 마감, 거래 2배+/보통) · 52주 고점 근접(1년 최고가 아래 5% 안에 처음 들어온 날, 유지 없음).
  결과 = 하룻밤(종가 → 다음 날 시가)·5·20·60일 초과(같은 날 대상 평균 대비), 중앙값·이긴 %·20일 안 빠진 폭·유지 실패 %·변동성 대비, t = 달로 묶은 강건 t. 나눔 = 위치(그날 종가가 1년 고저 범위 아래⅓·가운데·위⅓)·앞 흐름(60일 등락 −10%·+10%)·시장·크기·변동성(그해 3등분)·섹터(지금 분류)·장 분위기(코스피 20일 변동성)·그룹 A/B(코드 해시)·해마다·2026 뺀 값, 가격선은 + 선·겹침·근거·거리.
  판정(JUDGE, 20일) = ±1%p · |t|≥3 · 그룹 A·B 같은 방향 · 해마다 2/3 넘게 · 2026 빼도 같은 방향 · 300건+ → 매수 검토 후보 / 조심 후보 / 알림용 / 표본 적음 + 밤 판정(같은 기준을 하룻밤에, ±0.3%p — 종가 매수 → 다음 날 시가 매도용).
  첫 서버 결과(#2, 2,575종목 2018-02~2026-12): 가격선 A·B·C 모두 아무 선(F)과 같음 → 알림용(위 선 근접만 0.2%p 더 막음, 돌파 뒤 20·60일 약함 — 선 아닌 되돌림) · 60일 최대거래 양봉 20일 −1.37·60일 −2.63(조심 후보, 하룻밤 +0.61) · 52주 신저가·1년 최저가 이탈 유지 1~5일 +1.1~1.35(매수 검토 후보지만 중앙값 −, 상장폐지 빠진 치우침 의심) · 1년 최고가 돌파 유지 3·5일 +1.1(t 2.3, 하룻밤 +0.92) · 추세 바닥→상승 −1.05(t −3.7). 할 일: 서버 첫 실행 → 결과로 매수 검토 조건·알림 나누기 → 카드 → 실전 기록(신호 저장·자동 채점) → 매달 정기 실행·판정 바뀜 텔레그램
  2 카드 '계획' 칸 = 완료(card.py·plan.py). 3 매일 점검 판정 = 완료(daily.py plan_position). 4 관심·대기 아침 판 = 완료(daily.py `morning()`, /api/morning, stock/morning.js — 종목분석 관심·대기 목록 위: 오늘 볼 종목(재점검·이탈·도달·근접, 관망은 숫자) · 판정 옆 '▲ 어제 관망'·'▼ 어제 이탈'·'n일째'(전 거래일 대비, 예전 '판정 바뀜' 칸 대신 — /api/morning item.prev·streak, changes 는 텔레그램용으로 남음) · 종목 줄(2026-12-26) = 알림·어제 대비·이름·'추세 … 신호 …'(item sig = 저장된 신호 칸, 예전 기록은 다시 계산 — 가격 위치 줄은 뺌) → 한 줄 요약 → '호재: …'(빨강, 없으면 -) → '악재: …'(파랑) → ⚑ 행동 규칙 (item goods·bads = 그날 근거 호재·악재 각 최대 3, 소식 칩 대신) · 다가오는 일정(카드 일정 중 날짜 정해진 것 14일 안, 최대 8 — 2026-12-26 부터 오늘 볼 종목 아래 날짜별(D-day·날짜(요일)·그날 종목 일정들 — 종목마다 한 줄·사이 얇은 선(2026-12-30), 넓은 화면 두 단), 오늘 볼 종목은 전체 폭) · 맨 아래 카드 손볼 관심 종목(card_todo) — 텔레그램 아침 요약도 같은 함수로 바뀜·일정을 붙임)
- **카드 없음 표시**(2026-12-18): 관심 종목 중 장부·카드·계획 칸(가격대)이 없어 가격 판정(이탈·도달·근접)이 안 나오는 종목 = `daily.card_state()`(장부 없음 → 카드 없음 → 계획 없음 순, 있으면 None).
  관심종목 목록 이름 옆 작은 회색 ✎(2026-12-27, 모든 등급 — 장부·카드 없음만, 계획만 빠진 건 표시 안 함, 마우스 = 이유; /api/tiers card) · 아침 판 맨 아래 '카드 손볼 관심 종목' · 텔레그램 아침 요약 끝 한 줄
- `backend/notify.py` — **텔레그램 알림**(2026-12-18, 보내기만): .env `TRP_TELE_TOKEN`·`TRP_TELE_CHAT_ID`(또는 TRP_TELEGRAM_*, 사람이 넣음). `cli telegram-test`(시험 한 줄) ·
  **아침 시황(2026-12-26, 하나씩 만드는 중 — 1번째)**: save_market 저장 때 바로 한 통(market_brief.telegram_once — 기준일마다 한 번, meta tele_market_<기준일>, 실패해도 저장은 됨, 결과는 저장 메시지 끝에).
  내용 = notify.market_text: 예상·확신·한 줄 · 어제 예상 채점 · 밤사이 세계(숫자 칩 8 + 지역별 한 줄) · 오늘 판단·대응·틀렸다고 볼 조건·일정 · 밖의 이슈(제목: 한 줄 최대 4) · 내 종목. 미리 보기·다시 보내기 `cli telegram-market [--dry]`(가장 최근 시황).
  아래 아침 묶음에서는 시황을 뺌.
  **메시지 셋 — 아래는 아직 다듬는 중(2026-12-26 다시 짬, 짧게 — 자세한 건 사이트)**: `cli telegram-morning|telegram-close|telegram-weekly [--dry]`.
  **매일 점검 아침(2026-12-26, 4번째)** `trp-telegram.timer` **월~금 08:00**(run_telegram_morning — 새벽 01시 점검 = 전날 마감분, 월요일 = 금요일분) — 마감 기준일마다 한 번만(meta tele_daily_<기준일>, 새 점검 없으면 안 보냄, 최근 거래일 점검이 없으면 경고 줄과 함께 보냄). 내용 = notify.morning_text: 웹 아침 판 모양에서 신호 줄만 뺌 — 볼 종목(돌파·이탈·재점검 묶음, 묶음 안은 stock_tier.pos 목록 순서, 최대 DAILY_MAX 6 + '외 n종목') = 알림·어제 대비·이름(추세) / 한 줄 요약 / 호재·악재 각 2 · 근접 = 이름만 · 관망 = 수 · ⚑ 행동 규칙(가지고 있다면) · 카드 다시 볼 종목 수·D-3 일정·카드 손볼 종목. 볼 종목 없는 날도 보냄.
  마감 점검(2026-12-26, 2번째) = save_market_close 저장 때 바로 한 통(market_close.telegram_once, 장 날짜마다 한 번 — meta tele_close_<날짜>, 타이머 없음). 내용 = notify.close_text: 내일 시가 예상·확신·종가 매수 태도·한 줄 · 어제 예상 채점(오늘 시가) · 오늘 시장(facts2) · 오늘 장 + 아침 판단 확인 · 오늘 밤(칩·위험·일정) · 내 종목(가격·등락·알림 + 한 줄) · 다음에 볼 것. 미리 보기 `cli telegram-close [--dry]`.
  **배치 에러 알림(2026-12-26, 3번째)**: 저녁 배치가 다 끝난 뒤 **문제 있을 때만** 한 통(완료 알림 없음) — run_evening_batch.sh|.ps1 처음 `cli batch-begin`(meta evening_started), 끝에 `cli telegram-batch --failed 단계,…`(종료 코드 ≠ 0 단계, meta evening_done). 문제 = 종료 코드 오류·이번 실행 오류·중간에 멈춤·'실패 N'(로그에서 종목명 최대 5)·기준일 누락(일봉·지수·시장 수급·공시·매매동향·공매도, notify.BATCH_MISS_JOBS). 내용 = notify.batch_text, 로그 logs/telegram_날짜.log.
  아침 메시지 맨 위 notify.batch_warn = 직전 평일 저녁 배치가 안 돌았거나(evening_started 날짜) 안 끝났으면(evening_done ≠ started) 한 줄. 하나짜리 작업(마감 뒤 시장 저장·DB 백업)은 실패하면 스크립트가 바로 `cli telegram-alert 이름 --rc --log`(로그 마지막 실패 줄). 설정 [다시 받기]는 안 보냄.
  리포트 사이트가 종목 화면을 에러 화면으로 넘기면(ISC 095340 c1080001 → ConsiderErrorPage) reports.ReportSiteMissing = '사이트 문제 N'(실패 아님 — 배지 완료·알림 없음, 0건으로 받은 것 기록 → 누락 아님).
  **주간 점검(2026-12-26, 5번째, 요약형)** `trp-telegram-weekly.timer` 일 11:00(run_telegram_weekly, 카드 주간 갱신 일 08:00 뒤, 주 마지막 거래일마다 한 번 — meta tele_weekly_<날짜>) = notify.weekly_text: 주간 갱신 기록이 6일 넘게 없으면 ⚠️ 줄 · 카드 다시 볼 종목(칸마다 한 줄) · [이번 주 한눈에] · [이번 주 바뀐 것] 종목마다 한 줄(알림(날짜)·추세 전환·신호 이름 2·호재/악재 개수, 목록 순서, 최대 WEEK_CH_MAX 8) + 조용 수 · [다음 주] 선 근처 이름 + 일정 6. 웹 주간 판의 항목 문장은 사이트에서. 주간 타이머는 처음 한 번 enable 필요
- `backend/web/refresh.py` — **카드 주간 갱신**(2026-12-19): claude.ai 예약 작업 'TRP 카드 주간 갱신'(일 08:00)이 MCP refresh_list(관심 종목 중
  최근 6일 안에 만들거나 갱신 안 한 칸별 카드, 한 번에 10개 + remaining, parts·part 로 나눠 돌리기 가능) → refresh_start(프롬프트 '주간 갱신' card_refresh +
  계획 칸 고정 지시·오늘 가격대 후보) → save_refresh(일정 events·계획 plan 만, 안 보낸 칸은 그대로 / unchanged = 새 판 없이 기록만).
  **선 고르기(2026-12-31)** 'TRP 카드 선 고르기'(사람이 claude.ai 에 입력) = refresh_list(lines=true) → `line_targets()`(초관심·관심·체크 카드 중 plan.mode ≠ ai, 기간 상관없이) → refresh_start(lines=true, 선만 — 일정·판단 대조·웹 검색 없음) → save_refresh(plan.levels). 주간 갱신도 AI 선 없는 카드면 '이번에 넷을 꼭 고른다'.
  **판단 칸 대조(2026-12-26)**: 주간 갱신이 투자포인트·리스크·섹터·한 줄을 하나씩 보고 바뀐 것만 save_refresh judge[{part, name(카드 이름표 그대로 — 아니면 거부, 카드에 없던 것은 change '새로'), change(투자포인트 흔들림·현실화·새로 / 리스크 커짐·줄어듦·새로 / 섹터 나빠짐·좋아짐 / 한 줄 낡음), why, date, source}] → card_refresh_log.judge(JSON), judge 가 있으면 alert=1.
  **카드 다시 볼 종목** = refresh.review_items/review_list: 카드(판단 판, judged_at) 뒤 쌓인 judge(같은 칸은 최근 것) + 예전 판단 확인 메모 + 매일 점검 재점검(카드 기준일 뒤) — 카드를 새로 만들면 비워짐.
  보기 = 관심종목 화면 맨 위 따로 한 카드(stock/review.js, /api/card-review = refresh.review_state — 아침·주간 판과 따로, 주황 굵은 테두리, 비면 흐린 한 줄: 아직 대조 전(JUDGE_SINCE 뒤 갱신 기록 없음) / 흔들린 카드 없음 · 마지막 갱신) · 종목상세 카드 위(/api/stocks/{code}/card-review), 공용 common/card_review.js·CSS stock.css .cr-*·.review-section.
  새 판은 기준일 as_of 유지 + data.refreshed{at,by,judged_at,note} (화면 기준일 옆 '일정·계획 갱신 MM.DD'), judged_at = 판단 판의 저장 시각 →
  study {카드이후변동}이 갱신마다 끊기지 않음. 기록 `card_refresh_log`(alert=1 = 판단 흔들 일 → 주간 판 '⚠ 판단 확인').
  아침 판 '오늘 볼 종목'·주간 판(바뀐 것·조용했던 종목·선 근처)의 종목 순서 = 관심종목 목록에 보이는 순서(2026-12-26, tiers.js 가 window.__trpOrder + 'trp-order' 이벤트로 알림, 목록이 아직 안 그려졌으면 서버 순서).
  관심종목 맨 위 카드 = 탭 [아침 판 | 주간 판](평일 기본 아침, 토·일 기본 주간, 둘 다 늘 최근 것). 주간 판 = /api/weekly(daily.weekly(), stock/weekly.js — 2026-12-26 다시 짬: ① 이번 주 한눈에(관심 종목 평균 등락 vs 코스피·코스닥 sector_bench, 많이 오른·내린 3) ② 이번 주 바뀐 것(_week_changes: 묶음 제목 알림·추세·신호·호재·악재, 여럿이면 제목 아래 들여 써서 하나씩 — 이탈·돌파·재점검 그날 한 줄 · 추세 전환 · 강한 신호(순위 ≤ strong) · 그 주 점검 근거 호재·악재 각 3 · 판단 확인 메모 — 없는 종목은 '조용했던 종목' 한 줄) ③ 다음 주 볼 것(카드 일정 7일 · 선 근처 = 마지막 점검 근접)) 판단 칸(한 줄·투자포인트·리스크·섹터)은 안 바꿈 — 흔들릴 일은 note 로 알림
- **지수 가격대 후보**(2026-12-20): 코스피·코스닥도 종목과 같은 방식 — `levels.index_compute()`(sector_bench 지수 일봉 + index_tv 거래대금 → 평균단가 = 거래대금 가중 평균 지수, 수급 = index_flows 60일, 고저 = 지수 전체 기간, 밸류·리포트 없음, prob 없음, 후보 가격 정수),
  /api/market/index-levels?code=KOSPI|KOSDAQ. 화면 = 시장분석 지수 차트 아래 접힌 '가격대 후보'(details.ix-lv, 기본 접힘), stock/levels.js 를 옵션(url·marksUrl·unit·nowLabel)으로 같이 씀,
  체크 저장 = level_marks(code KOSPI·KOSDAQ). .lv-* CSS 는 common/levels.css(종목상세·시장분석 공용). 나중: 시장 상황 AI 점검(아침·저녁)의 재료
- `backend/web/market_brief.py` — **아침 시황**(2026-12-20): 오늘 국장을 어떻게 대할지 판단하는 아침 글. claude.ai 예약 작업 'TRP 아침 시황'(평일 07시 전후) → MCP market_start
  (프롬프트 market_morning.md + {시장재료}(서버 계산: 코스피·코스닥 연속 등락·20/60/120일선 이격·과거 같은 상황 다음 날 통계(연속 등락·20일선 이격 구간·둘 다·기준선)·시장 수급 연속·누적·외국인 연속 뒤 통계·시장 폭(상승·하락·52주 신고가·신저가 종목 수 — 화면·텔레그램 '상승·하락', 예전 기록은 market_brief.words_fix 로 읽을 때 바꿈)·옵션 만기(둘째 목요일, 3·6·9·12월 동시 만기)·가까운 지수 가격대 후보)
  · {지난시황}(최근 10일 + 채점 요약 20) · {내종목}(관심·대기, 분류·등락·카드 한 줄) + 고정 지시 GUIDE) → AI 가 웹 검색으로 밤사이 세계 시장(미국·일본·대만·중국·환율·금리·유가·코인)·일정 → save_market(확인 없이, 국장 기준일당 한 줄 덮어씀).
  섹터 데이터는 따로 안 만듦(글에 녹임), 해외 숫자 칩 = AI 웹 검색(출처·기준 시각, 못 찾으면 뺌). 칸: pred(up·down·flat)·conf(high·mid·low)·summary·world{chips, points[{area,text}](지역별 한 줄)}·korea·judge{review(어제 판단 돌아보기), text(2~3문장), plan[{if,then}](오늘 대응), wrong_if, schedule}·mine[](내 종목 목록 이름만, 아니면 뺌)·outside[]·watch + 서버가 저장 때 facts(국장 상태 줄). 칸마다 글자 수 상한(market_brief.SUM_MAX 등) 넘으면 저장 거부 → AI 가 줄여 다시 저장(2026-12-20, 읽기 쉽게). 예전 world.text 기록도 화면이 그대로 그림. 화면 글자·칸 제목은 관심종목 아침 판과 같게(본문 13px). 국장 상태 화면 = facts2(facts_view: 이름표·숫자 한 줄·쉬운 풀이 — 20일선 자리 말로, 과거 통계 '오른 비율'·모든 날 평균, 수급 'n일째 파는 중', 오른·내린·신고가·신저가 뜻, 만기 영향), 예전 기록은 읽을 때 다시 계산. 한 줄 summary = '~습니다' 문장 2개(최대 110자), 화면은 '확신'(예전 자신)
  채점 = 저장 안 하고 읽을 때 다음 거래일 코스피 종가(±0.3% 안 = 보합). `market_briefs` 표. 화면 = 시장분석 맨 위 '아침 시황'(market/brief.js, /api/market/brief[?id=], 최근 10일 ○×·지난 시황 고르기·어제 예상 채점). 예정: 텔레그램, 저녁 점검
- `backend/web/market_close.py` — **마감 점검**(2026-12-20): '오늘 종가에 살까, 내일 시초에 어떨까'(두 사람은 대체로 종가 근처 매수·다음 날 시초 매도). 평일 15:50 서버 `cli market-snap`
  (`backend/collector/market_snap.py`, systemd `trp-snap.timer` — 처음 한 번 enable 필요, 키움 ka10095 전 종목 현재가·ka10051 시장 수급 지금까지(읽기 전용) + 네이버 지수 → `market_snaps`(date, kind 'close', data JSON),
  **일봉은 안 건드림**, 응답 날짜가 오늘이 아니면(휴장) 저장 안 함) → claude.ai 예약 작업 'TRP 마감 점검'(평일 15:57) → MCP market_close_start(프롬프트 market_close.md + {장중재료}(지수·수급·상승·하락·1년 최고·최저 종목 수·업종·테마 평균 등락 위·아래 8·코스피·코스닥 '종가 매수 → 다음 날 시가' 기록 10년(모든 날 + 오늘 같은 등락 구간))
  · {아침시황}(오늘 아침 예상·판단·대응·틀렸다고 볼 조건) · {내종목장중}(관심·대기 지금 가격, `daily.plan_position(price=)`로 계획 자리, 종목별 '종가 매수 → 다음 날 시가' 3년 기록) · {지난점검} + 고정 지시 GUIDE)
  → 웹 검색(오늘 장 이유·미국 선물·오늘 밤 일정·내 종목 소식) → save_market_close(확인 없이, 오늘 장 날짜당 한 줄). 저장 = market_briefs kind='close'(base_date = 오늘 장).
  칸: pred = 내일 코스피 **시가** 방향(오늘 종가 대비, ±0.2% = 보합 — 다음 날 지수 시가로 채점)·conf·stance(buy 종가 매수 괜찮음·pick 골라서만·skip 쉬기)·summary('~습니다' 2문장 ≤110)·review(아침 판단 확인)·today.points·night{chips,schedule,risk}·mine[](서버가 가격·자리·기록을 붙임)·watch + 서버 facts2(지금 시장 줄).
  종목을 사라·팔라 하지 않음. 화면 = 시장분석 맨 위 카드 탭 [아침 시황 | 마감 점검](평일 15:55 뒤엔 마감 점검 먼저, market/brief.js, /api/market/close-brief[?id=]). 예정: 텔레그램
- 가격대 후보 체크 저장(2026-12-19): 종목상세 '가격대 후보' 체크(구간 띠·후보 선)를 바로 저장 — `level_marks`(종목당 한 줄, 두 사람 공용, 값으로 저장), /api/stocks/{code}/level-marks (levels.py).
  다시 열면 오늘 후보 중 겹치는 구간·같은 이름 후보를 다시 체크해 차트에 그림, 사라진 것은 '풀었음' 알림 (stock/levels.js)
- `backend/web/auth.py` — 세션 로그인(pbkdf2). 계정은 `cli user-list/user-set/user-del`(시드는 빈 DB일 때만),
  비밀번호 변경·삭제 시 기존 세션 무효(sv), 로그인 5회 실패 10분 차단, 서버는 `TRP_COOKIE_SECURE=1`
- `frontend/` — 메뉴: 시장분석 · 종목찾기(/sector, 탭: 키움 조건식(기본, stock/conditions.js·conditions.css) · 분류 둘러보기(#class:…) · 주도섹터(#rank — 2026-12-19 부터 사용 안 함 표시, 배치 중지)) · 관심종목(/) · 설정 (2026-12-19 이름 정리). login/index(관심종목=검색+아침 판+관심·대기를 첫 번째 핵심 테마로 묶어 보임(2026-12-25, 예전 섹터 → 업종 — 분류 classify.py, /api/tiers cls_theme = **내 묶음**(my_group 표, 2026-12-27 — 종목상세 분류 [고치기]의 '관심종목 묶음' 칸, PUT /api/stocks/{code}/my-group, 분류는 안 건드림·분류 칸이 그대로면 분류 저장 안 함, 머리 '묶음 …' 점선 태그) → 없으면 stock_class_themes core 중 rowid 첫째 → 없으면 related 첫째 → 없으면 '테마 없음', 순서 = [순서 바꾸기]로 묶음·종목을 끌어서(stock_tier.pos·tier_groups, PUT /api/tiers/order, 정하지 않은 건 뒤에 판정 순), 관심 ★ 진하게·대기 ☆ 흐리게))/stock(종목상세 ?code=, 핵심사항 카드 = 연결 장부 최신 카드, 그 오른쪽 위 [스터디] = claude.ai 새 대화를 시작 문구 채워 열기(MCP), 그 아래 장부 패널(stock/ledger_panel.js = 장부 본문·HTML 자료, 본문 그리기는 ledger/render.js 공용))/market/ledger(메뉴엔 없음 — 설정 장부 목록·종목상세 [장부 화면 →]에서 들어옴. 장부: 본문 마크다운을 현황·이슈 목차·이슈 카드(요약 + 접힌 문답)로 그림 — 형식이 어긋나면 일반 글로, 이전 판 보기, 연결 종목, 카드 탭(card.py, 판 선택·판 삭제)·HTML 자료(sandbox 격리, [HTML 만들기] = claude.ai 새 대화 `TRP HTML 만들기: 종목(코드)` → MCP html_start(프롬프트 'HTML 자료') → "저장" save_html — 붙여넣기·PUT 저장은 2026-12-10 삭제)·[카드 만들기](MCP card_start))/settings(로그인 사용자 모두 — 탭 순서: 배치·수집(관리자만·관리자의 첫 탭, API 도 관리자 전용) · 장부 목록(종목별 장부·카드·HTML ✓) · 신호(칩 기준·설명) · 행동 규칙 · 매일 점검(판정 5·칩·아침 판 설명, 숫자는 /api/daily/rules = daily.py 값) · 알림 선 기록(◆ 도달 + 5·20일 채점) · 프롬프트(읽기 전용 — 본문·고정 지시·변수 보기, 고치기는 코드; 예전 /prompts 주소는 이 탭으로)).html, stock/·market/·common/ JS·CSS
- **종목 등급(stock_tier, 2026-12-25 넷으로)**: 화면 이름 ★ 초관심(내부 `focus`, 예전 '관심') · ☆ 관심(`wait`, 예전 '대기') · ○ 체크(`check`, 새로) · 없음. **내부 값은 그대로라 이 문서의 '관심(★)·focus' = 지금의 초관심, '대기(☆)·wait' = 지금의 관심.**
  체크 = 관심종목 목록(내 테마 묶음·장중 현재가·순서)에만 보이고 점검은 안 함 — 매일 점검·신호 대상(추세·신호 칩은 목록에 보임)·주간 갱신·아침/주간 판·텔레그램·아침 시황/마감 점검 {내종목}·market-snap 에서 빠짐(쿼리 `tier IN ('focus','wait')`). 리포트·컨센서스는 체크도 받음(2026-12-26). 표 CHECK 바꾸려 db.init_db 가 한 번 표를 다시 만듦
- **종목명을 그리는 곳엔 `data-tc="종목코드"`를 붙인다** — `common/header.js`가 등급을 읽어 앞에 ★(초관심)·☆(관심)·○(체크)를 단다(`/api/tiers/codes`, CSS는 base.css `[data-tier]`)
- **화면의 삭제 버튼은 모두 `frontend/common/confirm_delete.js`(`confirmDelete`)를 쓴다** — 확인 단어 **바텍** 입력해야 삭제(연결 끊기 같은 가벼운 해제는 제외)
- `db/schema.sql` — 스키마. `deploy/` — run_web, run_*_batch·run_evening_batch·run_backup·clean_logs(.sh/.ps1), cli.sh, update.sh(서버 코드 갱신·재시작), pull_db.sh, systemd/, caddy/, journald/. `tools/` — 점검 스크립트

## 데이터 출처 (전부 키움은 아님)
- **키움 API**: 종목마스터(ka10099)·일봉(ka10081/증분은 다종목 ka10095)·분봉(ka10080)·
  기본정보(ka10001)·투자자동향(ka10059)·외국인(ka10008)·공매도(ka10014)·조건검색(WS)
- **네이버(공개, 키 불필요)**: 종목상세의 재무·뉴스·요약, 시장분석의 지수·투자자매매종합, 지수 일봉(코스피·코스닥, 저녁 배치 '지수' 단계)
- **리포트**: navercomp.wisereport.co.kr 「최근리포트」 화면(키 불필요, 종목당 최신 20건) → `reports` 테이블
- **공시**: DART 웹 공시검색 내부 주소 `POST /dsab001/search.ax`(키 불필요) → `disclosures`·`dart_corp` 테이블

## 실행 / 개발 명령
```
pip install -r requirements.txt
python -m backend.collector.cli initdb        # DB 생성/마이그레이션
python -m backend.collector.cli daily-batch [--code A,B] [--from YYYYMMDD] [--to YYYYMMDD] [--force]
                                              # 일봉 배치(이미 있으면 스킵) + 주봉·월봉 계산
python -m uvicorn backend.web.app:app --host 127.0.0.1 --port 8777   # 웹서버
```
- 수집은 **서버 배치 전용**(평일 20:05 `run_evening_batch.sh`). 로컬은 웹서버만: `웹서버시작.bat`/`.command`.
  서버 데이터로 로컬 시험: `deploy/pull_db.sh`. **윈도우·맥 공동작업** — 실행 스크립트는
  ps1/sh 양쪽을 함께 고치고, OS 전용 경로 금지. 상세는 `SETUP.md`「윈도우·맥 공동작업」
- 접속 http://127.0.0.1:8777 (계정: .env 의 TRP_SEED_USERS). 설정(관리자) /settings — 배치 현황(누락 칸 포함).
  단계별 [다시 받기] = 웹서버가 그 단계의 deploy/run_*_batch.sh|.ps1 을 백그라운드로 실행(같은 잠금·로그, 결과 마지막 줄 = logs/rerun_<단계>.out, 웹서버 재시작 시 함께 멈춤).
  `running` 기록이 남았는데 그 배치 잠금이 비어 있으면 = 중간에 멈춤(stale, 화면 「멈춤」) → 다시 받기 가능
  표의 '누락' 칸(2026-12-26, 예전 따로 있던 누락 점검 칸을 합침, app.py _missing_rows·MISSING_NOTE): 일봉·매매동향·공매도 = 기준일 줄 없는 종목 · 지수·시장 수급 = 빠진 지수 · 공시 = dart_last_date < 기준일이면 1 · 리포트·컨센서스 = 켠 종목 중 STALE_DAYS(3)일 넘게 못 받은 종목 · 기본정보 = INFO_STALE(7)거래일 넘게 안 받은 종목, 숫자 누르면 목록(/api/settings/missing?kind=단계)
  실패·오류·멈춤 배지를 누르면 그 단계 로그(logs/<단계>_batch_날짜.log 최근 파일)의 마지막 실행분('===== … 시작' 뒤)에서 실패·오류 줄 최대 50(종목코드면 이름도, 없으면 마지막 20줄) — /api/settings/step-log?job= (관리자, app.py STEP_LOG, 2026-12-26)
- 키움 응답 필드 검증: `.env`에 `TRP_DEBUG_DUMP=1` → `debug_dumps/`

## 수집 방식 요약 (하이브리드)
- 일봉: **확정 기준시각 20:05 KST**(정규장·시간외 20:00 마감 + 5분, 2026-11-28 변경). 마감 후엔 다종목 ka10095로 52초 확정,
  며칠 결손이면 종목별 ka10081 전종목 패스. 장중 값은 `is_final=0`(잠정)으로만 저장.
  상세는 `작업현황.md` §7-A — **일봉을 건드리기 전에 반드시 읽을 것.**
  일봉 수집 진입점은 **`cli daily-batch`(deploy/run_daily_batch.sh) 하나**(§7-C). 서버 초기 수집 = 10년치.
  **수정주가 자동 감지**(2026-12-30, daily.py `_base_of`·`fix_adjusted`): 증분은 새 날짜만 받아 감자·병합·분할·권리락 뒤 옛 봉이 안 고쳐졌음(levels-check 로 5종목 확인·수동 복구).
  ka10095 기준가(base_pric)는 정규장 종가라 DB 종가(시간외 포함)와 평소 0.3~1% 다름(probe-base 실측 60종목 중 35) → 기준가는 ±10.5% 넘게 다를 때만(병합·분할·큰 무상증자, 칸 없으면 ±31% 변화),
  작은 조정(권리락 등)은 `rotate_check`: 확정 때마다 전 종목 1/5(날짜 몫)을 ka10081 한 쪽으로 받아 어제까지 최근 40 확정 종가를 DB 와 비교(0.3%, 5거래일에 한 바퀴, 약 500콜 ≈ 2~3분) + 며칠 결손 때 종목별 응답의 겹치는 옛 날짜도 비교
  → 다르면 그 종목만 DB 가장 오래된 날부터 다시 받아 덮어씀 + 지표 다시 계산(주봉·월봉은 배치 끝 rebuild_all).
  한 번에 60종목(ADJ_MAX) 넘게 걸리면 칸을 잘못 읽은 것으로 보고 경고만. 결과 = 배치 로그 '[daily] 수정주가 다시 받음 …' + 설정 배치 현황 메시지. 응답 칸 확인 = `cli probe-base [코드,…]`(읽기 전용). 수동 복구 = `cli daily-batch --code … --from 20160101 --force`.
- 주봉·월봉: 별도 수집 없음. 배치가 일봉을 묶어 `period_bars`(tf=W/M)에 계산(거래량·거래대금 합계).
- 기본정보: **`cli info-batch`**(ka10001). 미수집 + 5일 지난 종목을 오래된 순으로 하루 최대 전체÷5 → 5일에 한 바퀴.
  헤더의 시총·PER·PBR 은 최신 종가로 화면에서 재계산.
- 공매도: **`cli short-batch`**(deploy/run_short_batch.sh, ka10014). 전종목, 신규 90일(`TRP_SHORT_HISTORY_DAYS`) + 증분. 화면 = 매매동향 패널 [공매도] 탭.
  ka10014 는 공매도가 있었던 날만 돌려줘 공매도 0 인 종목은 줄이 없음 → 조회 성공 때 `short_checked`(code, through = 그때 final_through)에 남김(2026-12-26): 같은 날 다시 조회 안 함 + 설정 누락 점검(공매도)에서 뺌
- 투자자동향: **`cli investor-batch`**(deploy/run_investor_batch.sh). 신규 종목 90일(`TRP_INVESTOR_HISTORY_DAYS`), 이후 매일 쌓음.
- 컨센서스: **`cli consensus-batch`**(WiseReport c1050001 JSON, 키 불필요). 초관심·관심·체크 종목만(2026-12-26 토글 → 등급, `consensus_watch` 는 등급과 맞춘 거울 — initdb·등급 설정 때 맞춤), 등급이 생기는 순간 1회 수집. 화면 = 재무상태 [실적]/[컨센서스] 탭.
- 리포트: **`cli reports-batch`**. 초관심·관심·체크 종목만(2026-12-26 토글·설정 '수집 대상 관리' 지움, `report_watch` 는 등급과 맞춘 거울). 등급이 생기는 순간 1회 즉시 수집, 등급을 빼면 다음 배치부터 안 받음(받은 것은 유지).
- 공시: **`cli disclosures-batch`**(deploy/run_disclosures_batch.sh). 시장 전체를 날짜로 조회(하루 5~10요청), 마지막 수집일부터 이어받기.
- 지수: **`cli index-batch`**(deploy/run_index_batch.sh, 2026-12-20, `backend/collector/index.py`). 코스피·코스닥 지수 일봉(네이버 m.stock.naver.com/api/index/…/price, 처음 2500일 ≈ 10년, 그 뒤 증분) → `sector_bench`
  (주도섹터가 쓰던 표·sector.data.update_bench 그대로 — 주도섹터 배치는 12-19 뺐으므로 이 단계가 받음) + 시장별 거래대금 합(우리 일봉 확정 봉을 stocks.market 별로 더함) → `index_tv`.
  화면 = 시장분석 '지수 차트'(market/index_chart.js, 코스피·코스닥 한 줄에 하나씩, 거래대금이 비면 '지수 배치 필요' 안내, /api/market/index-chart?code=KOSPI|KOSDAQ&tf=D|W|M — 캔들 + 이평 20·60·120 + 아래 거래대금 막대, 종목상세 차트와 같게: 처음 = 기본 봉 간격(넓은 화면 약 200개, 봉이 그보다 적으면(월봉 등) 있는 봉 전부를 화면 가득) · 차트마다 '캔들 개수' 칸(보이는 개수 표시, 넣으면 확대·축소) · 더블클릭 = 6개월(일 125·주 26·월 6) ↔ 원래 개수, 주·월봉은 일봉을 묶음, DB 마지막 날 뒤 오늘 장중은 네이버에서 그때 받아 흐린 잠정 봉)
- 터틀 목록 기록: **`cli turtle-watch`**(2027-01-02, `backend/collector/turtle.py`, deploy/run_turtle_watch.sh, systemd `trp-turtle.timer` 평일 09~20시 매분 — 처음 한 번 enable 필요, 키움 잠금 안 씀).
  **장중 = 평일 09:00~20:00**(NXT 포함, 사용자 결정). 조건검색식 이름이 정확히 **'터틀'** 인 것만. `turtle_captures`(date·code 당 한 줄) = **그 날 조건 안에 있는 종목만**(빠진 종목은 삭제).
  09:01~20:00 매분: 새 종목 추가(포착 시각)·빠진 종목 삭제·전 종목 상승률·거래대금·시총(ka10095 한 번). 5분마다: 프로그램 순매수 수량·금액(종목마다 ka90008) + 섹터 평균 등락(`turtle_sector_live`, 분류된 전 종목 ka10095 약 26콜).
  20:01~20:05 **마감 확정**(목록·값·섹터 평균을 20:00 기준으로, meta turtle_final_date) → 지난 날짜는 이 값만.
  MCP get_turtle_captures 가 **오늘 장중이면 부를 때마다** 사이트 카드와 같은 조회(app._fetch_conditions·_cond_lock·_cond_cache)로 다시 받아 apply_snapshot(refresh_program) — 20초 안 재호출은 재사용, 실패하면 warning + 저장된 기록. 결과에 '기준'.
  값: 포착 시각(처음 잡힌 스냅숏, 최대 1분 늦음)·포착 가격(결과 FID 10)·상승률(flu_rt)·거래대금(trde_prica 백만원→원)·프로그램 순매수 주/원(ka90008 /api/dostk/mrkcond 최신 행 prm_netprps_qty·amt(백만원), '--N'=음수)·시총(mac 억원→원). 시세 날짜 ≠ 오늘이면(휴장) 저장 안 함.
  키움은 같은 키의 새 WS 로그인 때 웹 실시간 시세 WS 를 닫음(실측 2027-01-02) → 매분 실시간이 1초 안쪽으로 끊겼다 다시 붙음, 스냅숏은 끊기면 한 번 재시도.
  `--force` 시간 확인 건너뜀, `--dry-run` 출력만, `--eod` 장 마감 뒤 보충(지금 결과를 마지막 장 날짜로, 새 줄은 captured_at=날짜만 → 비고 '마감 기준 보충', 09:00~20:05 거부).
- 터틀 분석 카드(2027-01-02, `backend/web/turtle_view.py` GET /api/turtle/analysis, `frontend/stock/turtle.js`): 종목찾기 > 키움 조건식 탭 실시간 포착 아래. 섹터 = stock_class.sector(우선주는 보통주, 분류 없음 = 'ETF·기타' 맨 뒤).
  종목 순서 = 수급(프로그램 순매수 금액)·상승률 백분위 평균, 섹터 순서 = 포착 수 → 최고 점수. 열 = 종목명·상승률·거래대금(마우스 올리면 포착 시각·프로그램). 섹터 옆 = 섹터 평균 등락·연속 상승일(섹터 평균 + 인 거래일, 지난 날 daily_bars 확정 종가(±30% 자름) / 오늘 확정 전 turtle_sector_live).
  '오늘 왜 올랐나' = `turtle_reasons` — claude.ai 가 MCP turtle_reason_start(분석 + 지시 REASON_GUIDE) → 웹 검색 → save_turtle_reason(섹터 이름은 stock_class 에 있는 것만). 화면 [이유 쓰기] = claude.ai 새 대화 `TRP 터틀 이유: 날짜`. 장중 오늘이면 60초마다 다시 불러옴, 날짜 선택(지난 날 20:00 기준).
  **'터틀' 은 조건식 선택에서 고정**: /api/conditions 가 locked=true·enabled=1 로 주고, /api/conditions/enable 로 끄기 = 400, 결과 카드에 항상 포함, conditions-batch·turtle-watch 가 enabled=1 로 되돌림(화면 체크박스 disabled + '고정').
- 마감 뒤 시장 저장: **`cli market-snap`**(deploy/run_market_snap.sh|.ps1, 평일 15:50 `trp-snap.timer`, 키움 잠금, 약 1분) — 마감 점검 재료. 위 market_close 참고
- 시장 수급: **`cli index-flow-batch`**(deploy/run_index_flow_batch.sh, 2026-12-20, `backend/collector/index_flow.py`, 키움 잠금). 키움 ka10051 업종별투자자순매수(/api/dostk/sect, 읽기 전용)를
  지수 일봉(sector_bench) 거래일마다 시장별 1회 → '종합(KOSPI)' 001·'종합(KOSDAQ)' 101 줄 → `index_flows`(억원, 외국인 = frgnr + 내국인대우외국인 — 네이버와 같음). 응답에 날짜가 없고 휴일이면 직전 거래일 값이 와서
  응답 지수(cur_prc/100)가 그날 종가와 0.3% 안이어야 저장. 처음 2500거래일(시장마다 → 약 5,000회, 20~30분), 그 뒤 빠진 날 + 마지막 날. 출처 점검 = `cli probe-market-flow`.
  화면 = 지수 차트 위 표(폭 100%, 날짜별 = API 최근 60거래일 중 폭에 들어가는 만큼(창 크기 바뀌면 다시 맞춤, 최근이 오른쪽) | 누적 5·20·60일, 늘 일 단위) + 맨 아래 칸 외국인·기관·개인 누적 순매수 선(화면 첫 봉부터, 밀면 다시 계산, 주·월봉은 합)
- 예약: systemd `trp-batch.timer` 평일 20:05 → `deploy/run_evening_batch.sh`(종목마스터 → 조건식 → 일봉 → 지수 → 시장 수급 → 공시 → 리포트 → 컨센서스 → 투자자동향 → 공매도 → 기본정보). 주도섹터·주체별 매수·매도 금액 배치는 2026-12-19 뺌(주도섹터 안 씀 — 배치 스크립트 삭제, 계산 로직 web/sector.py·cli 명령·화면은 남김). 종목마스터 = `cli master-batch`, 조건검색식 목록 = `cli conditions-batch`. 키움 배치는 잠금 하나로 동시 1개.
- 기본정보·투자자동향·외국인: **서버 배치 전용** — 웹 API는 DB만 읽고 화면에 기준일 표시,
  미수집 종목은 '데이터 수집 전'(2026-11-22 변경, 이전엔 조회 시 온디맨드)
- 분봉·네이버(재무·요약·뉴스)는 **조회 시 온디맨드**. 뉴스=6개월 내 최신 20건
- 리포트·공시: **서버 배치 전용**(`cli reports-batch`, `cli disclosures-batch`, `all`에 포함), 화면은 DB만 읽음.
  최신 20건 + 기준일 표시. 공시는 최초 1회 종목→회사코드 매핑(약 3,900건)이 오래 걸림
- 수집 대상 = **개별종목만**(코스피·코스닥, ETF·ETN·리츠·스팩 제외, 우선주 포함)
- 종목마스터(`master`) 응답에서 사라진 종목 = 상장폐지 → 종목·전 데이터 **삭제**
  (응답 비정상 시 삭제 생략 안전장치)
- 이미 최신인 종목은 API 없이 스킵. 며칠 걸러도 다음 실행 때 빠진 날 자동 보충.
- 실시간 시세: 웹서버가 키움 WS 상시 연결, 브라우저가 보는 종목만 구독 → SSE로 push. 구독 코드 = 종목코드 + `tr.LIVE_SUFFIX`(기본 '_AL' 통합 KRX+NXT, .env TRP_LIVE_SUFFIX — 빈 값이면 KRX 만), 받은 item 은 clean_code 가 '_' 앞 6자리로.
- 거래소 코드(2026-12-29 `cli probe-nxt` 확인): 코드 그대로 = KRX(8시엔 어제 종가·거래량 0), '_NX' = NXT, '_AL' = 통합. 일봉·마감 저장(market-snap)은 코드 그대로(KRX), 화면 현재가(관심종목 목록 `/api/tiers/live`·종목상세 맨 위 `/api/stocks/{code}/now`·실시간 체결)는 통합 → 두 화면 가격이 같음
- 관심종목 장중 현재가(2026-12-25): 관심종목 화면이 열릴 때 `/api/tiers/live` 한 번 — 평일 08:00~20:00(LIVE_FROM·LIVE_TO) 에만(휴장일은 응답 dt 가 오늘이 아니라 걸러짐 — `session.in_session` 은 trading_days 를 저녁 배치가 채워 낮엔 늘 False 라 안 씀, 2026-12-29 고침) 서버가 ka10095(100종목/콜, 통합 '_AL')로 관심·대기 현재가를 받아 **DB 저장 없이** 메모리 60초 보관(LIVE_TTL), 등락 = 오늘 전 마지막 일봉 종가 대비. 화면은 현재가·등락만 덮어쓰고 열 제목에 '현재가 HH:MM' + 제목 옆 배지(#tier-live: '● 현재가 HH:MM 받음 · n분 전'(5분 넘으면 회색), 장 시간 밖 '종가 기준', 2026-12-29)(10·20일·선 그래프는 DB 그대로)

## 새 PC 셋업이 필요하면
`SETUP.md`의 단계를 따를 것(서버는 「서버 (Linux, 카페24 VPS) 배포」 절). 키움 앱키 입력과 data/trp.db(약 2.7GB) 복사는 사용자 몫,
나머지(설치·초기화·실행)는 자동 진행 가능.

## 참고 문서
- `작업현황.md` — 마일스톤·진행상황·주의점(가장 상세)
- `개발사양.docx` / `개발계획.md` — 원 요구사항·설계
