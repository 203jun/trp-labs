# SETUP — 새 PC에서 TRP Labs 셋업

다른 PC로 옮겨 실행하기 위한 단계별 절차. Claude가 이 문서대로 셋업을 진행할 수 있다.
(키움 앱키 입력과 대용량 DB 복사는 사용자가 해야 하는 단계 — 아래에 표시됨.)

> 윈도우·맥 둘 다 지원. 아래 1~6은 **Windows** 기준, 맥은 아래 「macOS 개발 환경」 참고.
> 공동작업 규칙은 「윈도우·맥 공동작업」 절 참고.

## 0. 전제
- Windows PC. 프로젝트 폴더를 원하는 위치에 복사해 둔 상태(예: `D:\pj_webpage`).
- 복사 대상: `backend/ frontend/ db/ deploy/ tools/ requirements.txt .env.example
  *.bat CLAUDE.md SETUP.md 작업현황.md 개발*.* README.md`
- (데이터 유지 시) `data/trp.db` + `data/trp.db-wal` + `data/trp.db-shm` 도 함께 복사.

## 1. Python 설치 확인  [자동 확인 가능]
```
python --version
```
- 3.10 이상이면 OK(3.10/3.11/3.12). 없거나 낮으면 python.org에서 3.12 설치
  (설치 시 "Add Python to PATH" 체크). 설치는 **사용자**가 진행.

## 2. 패키지 설치  [자동]
```
cd <프로젝트폴더>
pip install -r requirements.txt
```
설치: fastapi, uvicorn, httpx, websockets, python-dotenv, itsdangerous

## 3. .env 준비  [키 입력은 사용자]
```
copy .env.example .env
```
- 그다음 `.env`를 열어 `KIWOOM_MOCK_APPKEY`, `KIWOOM_MOCK_SECRETKEY`에 키움 **모의투자** 앱키/시크릿키 입력 (`KIWOOM_USE_MOCK=1` 유지, 실전 키는 사용하지 않음).
- **키는 사용자가 직접 입력**한다(Claude는 키를 모름/요청 금지).
- 키 발급: 키움 계좌로 https://openapi.kiwoom.com → API 사용신청.
- 나머지 값(TRP_*)은 기본값 그대로 두면 됨.

## 4. DB 준비  [둘 중 하나]
### 4-A. 기존 DB를 복사해 왔다면
- `data/trp.db`가 있으면 그대로 사용. 스키마만 최신화:
```
python -m backend.collector.cli initdb
```
### 4-B. 데이터가 필요하다면
- 수집은 서버 배치 전용이다. 로컬 시험용 데이터는 서버 최신 백업을 받아 쓴다: `deploy/pull_db.sh`
- 새 서버에서 처음부터 수집할 때(각각 수십 분~수 시간, 다시 돌리면 이어받음):
```
deploy/cli.sh initdb && deploy/cli.sh master-batch && deploy/cli.sh conditions-batch
deploy/run_daily_batch.sh --from 20161128   # 일봉 10년치 + 주봉·월봉
deploy/run_investor_batch.sh                # 매매동향 90일
deploy/run_short_batch.sh                   # 공매도 90일
deploy/run_info_batch.sh                    # 기본정보
deploy/run_disclosures_batch.sh             # 공시 90일 (최초 회사코드 매핑 1시간+)
```

## 5. 실행 확인  [자동]
```
python -m uvicorn backend.web.app:app --host 127.0.0.1 --port 8777
```
- 브라우저 http://127.0.0.1:8777 → 로그인(.env 의 `TRP_SEED_USERS`에 적은 계정) → 화면 확인.
- 로컬은 웹서버만 실행한다: 루트 `웹서버시작.bat`(윈도우) / `웹서버시작.command`(맥).

## macOS 개발 환경
```
brew install python@3.12                       # 기본 python3(3.9)는 실행 불가
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env                           # 키·TRP_SEED_USERS 는 사용자가 입력
.venv/bin/python -m backend.collector.cli initdb
```
실행 (`.venv`가 있으면 자동 사용, 로그는 `logs/`에도 저장):
- `deploy/run_web.sh` — 웹서버(127.0.0.1:8777). `--reload` 개발용 자동재시작, `--lan` 같은 와이파이 기기 접속 허용
- Finder 더블클릭: `웹서버시작.command`
- 서버 DB 를 받아 로컬에서 시험: `deploy/pull_db.sh` (로컬 웹서버 끄고)

## 서버 (Linux, 카페24 VPS) 배포
수집 배치는 **서버에서만** 돈다. 경로 `/opt/trp-labs`, 코드는 `git pull` 로 받는다.
```
git clone https://github.com/203jun/trp-labs.git /opt/trp-labs && cd /opt/trp-labs
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
# .env 는 사용자가 복사:  scp .env root@<서버>:/opt/trp-labs/.env
.venv/bin/python -m backend.collector.cli initdb
.venv/bin/python -m backend.collector.cli master-batch
```
- **웹서버 상시 실행**: `deploy/systemd/trp-web.service` → `/etc/systemd/system/` 복사 후
  `systemctl daemon-reload && systemctl enable --now trp-web` (127.0.0.1:8777, 로그 `journalctl -u trp-web -f`)
- **HTTPS**: Caddy(Ubuntu 22.04 는 기본 저장소에 없음 → caddy 공식 apt 저장소 추가 후 설치).
  `deploy/caddy/Caddyfile` → `/etc/caddy/Caddyfile`, `systemctl restart caddy`. 방화벽 80·443.
- **일봉 배치**: `deploy/run_daily_batch.sh [--code A,B] [--from YYYYMMDD] [--to YYYYMMDD] [--force] [--limit N]`
  - 이미 확정된 데이터는 건너뜀, 주봉·월봉 자동 계산. 로그 `logs/daily_batch_YYYYMMDD.log`
  - 오래 걸리는 실행은 SSH 가 끊겨도 돌도록:
    `systemd-run --unit=trp-daily-init --working-directory=/opt/trp-labs /opt/trp-labs/deploy/run_daily_batch.sh --from 20161128`
    (확인 `systemctl is-active trp-daily-init`, `journalctl -u trp-daily-init -f`)
- **투자자 매매동향 배치**: `deploy/run_investor_batch.sh [--code A,B] [--from YYYYMMDD] [--force] [--limit N]` (신규 90일, 이후 증분)
- **공시 배치**: `deploy/run_disclosures_batch.sh [--code A,B] [--from YYYYMMDD] [--to YYYYMMDD] [--force] [--limit N]`
  (최초 1회 회사코드 매핑이 1시간 이상)
- **리포트 배치**: `deploy/run_reports_batch.sh [--code A,B] [--force] [--limit N]` (종목상세 '매일 수집' 토글 on 종목만)
- **공매도 배치**: `deploy/run_short_batch.sh [--code A,B] [--from YYYYMMDD] [--force] [--limit N]` (전종목, 신규 90일, 이후 증분)
- **컨센서스 배치**: `deploy/run_consensus_batch.sh [--code A,B] [--force] [--limit N]` (재무상태 토글 on 종목만)
- **기본정보 배치**: `deploy/run_info_batch.sh [--code A,B] [--force] [--limit N]` (5일에 한 바퀴, 최초 1회는 전종목 약 1시간)
- **저녁 배치 예약**: `deploy/systemd/trp-batch.{service,timer}` → `/etc/systemd/system/` 복사 후
  `systemctl daemon-reload && systemctl enable --now trp-batch.timer` (평일 20:05, 종목마스터 → 조건식 → 일봉 → 공시 → 리포트 → 컨센서스 → 투자자동향 → 공매도 → 기본정보)
- **로그인 계정**: `deploy/cli.sh user-list | user-set 아이디 --role admin | user-del 아이디`
  (비밀번호는 입력창, 10자 이상). `.env` 의 `TRP_SEED_USERS` 는 계정이 하나도 없을 때만 쓰인다.
  서버 `.env` 에 `TRP_COOKIE_SECURE=1` (HTTPS 전용 쿠키). 로그인 5회 실패 시 10분 차단.
- **서버 전용 계정 trp** (웹서버·배치를 root 가 아닌 trp 로 실행):
  ```
  useradd --system --home /opt/trp-labs --shell /usr/sbin/nologin trp
  chown -R root:root /opt/trp-labs            # 코드·.venv 는 root 소유(앱이 못 고침)
  chown -R trp:trp /opt/trp-labs/data /opt/trp-labs/logs
  chown root:trp /opt/trp-labs/.env && chmod 640 /opt/trp-labs/.env
  ```
  - `deploy/*.sh` 를 root 로 실행하면 자동으로 trp 로 바꿔 실행한다. CLI 는 `deploy/cli.sh 명령` 으로.
  - **`.venv/bin/python -m backend.collector.cli ...` 를 root 로 직접 실행하지 말 것** — DB 의 -wal/-shm 파일이
    root 소유로 생겨 웹서버가 못 쓴다. 그렇게 됐다면 `chown -R trp:trp /opt/trp-labs/data`.
- **DB 백업**: 매일 05:00 `deploy/systemd/trp-backup.{service,timer}` → `data/backups/trp_날짜.db.gz` (최근 2개, `TRP_BACKUP_KEEP`).
  온라인 백업 API + 무결성 검사, 디스크 여유가 DB×2 미만이면 중단. 수동: `deploy/run_backup.sh`.
  이 PC 로 최신 백업 내려받기(로컬 DB 교체, 서버 밖 사본): `deploy/pull_db.sh` (로컬 웹서버 끄고).
- **로그 정리**: 매일 05:00 백업 직후 `deploy/clean_logs.sh` — 날짜별 로그는 2일 뒤 gzip, 30일 뒤 삭제,
  계속 붙는 로그(collect.log 등)는 20MB 넘으면 잘라 압축. systemd 저널은 `deploy/journald/trp.conf`
  (`/etc/systemd/journald.conf.d/` 에 복사, 최대 200MB·1개월).
- **코드 갱신**: `deploy/update.sh` (root, 어디서든 `trp-update` — 처음 한 번 `ln -s /opt/trp-labs/deploy/update.sh /usr/local/bin/trp-update`).
  git pull → requirements 바뀌면 pip → initdb → systemd·Caddyfile 바뀌면 반영(Caddy 는 validate 실패 시 되돌림) → trp-web 재시작 → 응답 확인.
  서버에서 코드를 직접 고쳐 뒀거나 fast-forward 가 안 되면 멈춘다. 수동으로는 `git pull` → `deploy/cli.sh initdb` → `systemctl restart trp-web`

## 윈도우·맥 공동작업
- **git으로 공유하는 것**: 코드·스크립트·문서만. `.env`(키), `data/`(DB), `logs/`, `.venv/` 는
  `.gitignore` 대상이라 **각자 PC에 따로** 둔다. DB가 필요하면 파일(`data/trp.db`)을 직접 복사.
- **줄바꿈**: `.gitattributes`가 자동 처리(`.sh`/`.command`=LF, `.bat`/`.ps1`=CRLF, 나머지는 OS 기본).
  설정 추가 이전에 받은 사본이면 한 번 `git pull` 후 `git checkout -- .` 로 다시 받으면 정리된다.
- **파이썬**: 양쪽 스크립트 모두 프로젝트 `.venv`가 있으면 그것을, 없으면 PATH의 python을 쓴다.
  윈도우에서도 `.venv`를 쓰려면: `python -m venv .venv` → `.venv\Scripts\pip install -r requirements.txt`
- **실행 진입점 대응표**

  | 용도 | Windows | macOS |
  |---|---|---|
  | 웹서버 | `웹서버시작.bat` (deploy/run_web.ps1) | `웹서버시작.command` (deploy/run_web.sh) |
  | 서버 DB 받기 | (scp 로 data/backups 최신 파일) | `deploy/pull_db.sh` |

  웹서버 기본 바인딩: Windows=0.0.0.0(같은 와이파이 접속 허용), macOS=127.0.0.1(`--lan` 으로 0.0.0.0).
- **실행 스크립트를 고치면 양쪽 다 고칠 것** (ps1 ↔ sh).
- 코드에 OS 전용 경로(`C:\...`, `\` 구분자)를 쓰지 말고 `pathlib.Path` 사용.

## 문제 해결
- **itsdangerous 없음 등 import 오류** → 2번(pip install) 다시 실행.
- **키움 토큰/지정단말 오류** → 키움 포털에서 지정단말·IP 등록 후, DB의 토큰 캐시 삭제:
  `python -c "import sqlite3;c=sqlite3.connect('data/trp.db');c.execute(\"DELETE FROM meta WHERE key LIKE 'kiwoom_token%'\");c.commit()"`
- **.bat 실행 시 콘솔 글자 깨짐** → 정상(내용은 영문). 한글 안내는 열리는 PowerShell 창에.
- **파이썬 3.9 이하** → `str | None` 문법 등으로 실행 불가. 3.10+ 필요.

## 셋업 시 지켜야 할 규칙
- **매매/주문 TR 절대 호출 금지** (실계좌). 조회성 TR만.
- 키움 앱키는 `.env`에만. 코드/로그/문서에 키 값을 남기지 말 것.
