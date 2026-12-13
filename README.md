# 2022 개정 통합과학 Q&A 분석 파이프라인

고등학교 통합과학(2022 개정 교육과정 통합과학 1·2) 교재 집필을 위해 인강 Q&A 게시판을 **오래된 글부터 최신 글까지** 전수 증분 수집(공개·답변 완료 글 전용)하고, Gemini API Structured Output으로 질문과 답변을 함께 분석해 비과학/행정 문의는 제외하며, 브라우저에서 바로 여는 단일 HTML 대시보드로 시각화하는 파이프라인입니다.

## 프로젝트 구조

```text
HSScinence/
├── crawler.py                      # Playwright 기반 메가스터디(J&B · 배기범 AXIS) 오래된→최신 증분 크롤러
├── classifier.py                   # google-genai 배치·모델 자동 전환 분류기 (1A~2P)
├── build_dashboard.py              # SQLite 집계·직렬화 및 단일 HTML 생성기
├── review_server.py                # 대시보드 직접 중단원 수정 및 사후 편집 로컬 서버
├── curriculum.py                   # 2022 개정 통합과학 1·2 단원 체계 (1A~1Q, 2A~2P)
├── common.py                       # 공통 경로, .env 로더, 로깅, SQLite 스키마(crawl_state 포함)
├── templates/
│   └── dashboard_template.html     # 바닐라 HTML/CSS/JS + Chart.js 대시보드 템플릿
├── data/
│   ├── qna.db                      # 수집 원문(posts) 및 분류 결과(classifications) SQLite DB
│   └── auth/                       # 메가스터디 로그인 세션 저장 경로 (gitignored)
├── output/
│   └── dashboard.html              # 최종 단일 HTML 대시보드 결과물
├── logs/                           # 스크립트별 실행 로그
├── requirements.txt                # Python 의존성 (playwright, google-genai)
└── README.md
```

## 설치 및 환경 설정

1. **가상환경 생성 및 패키지 설치**
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   .venv/bin/playwright install chromium
   ```

2. **Gemini API 키 설정 (`.env`)**
   프로젝트 루트에 `.env` 파일을 만들고 `GEMINI_API_KEY`를 설정합니다. (`common.py`가 실행 시 자동 로드하며, 이미 셸 환경변수가 설정된 경우 덮어쓰지 않습니다.)
   ```env
   GEMINI_API_KEY=<REDACTED>
   ```

## 사이트별 수집 대상 및 로그인 안내

- **메가스터디 J&B (`megastudy`)**: `[통합과학] 마스터 개념완성` Q&A (`chr_cd=60687`)
- **메가스터디 배기범 (`megastudy_bgb`)**: `[통합과학] AXIS 기본개념 <시작의 방향이 결과를 결정한다>` Q&A (`chr_cd=60660`)
- 두 게시판 모두 메가스터디 본문 열람에 로그인이 필요합니다.
- 첫 실행(또는 `--relogin`) 시 브라우저 창이 열리면 로그인 완료 후 터미널에서 `Enter`를 누릅니다.
- 세션은 `data/auth/megastudy.json`에 저장되어 두 강사 모두 이후 실행 시 자동으로 헤드리스(`--headless`) 모드로 재사용됩니다.

## 전체 실행 파이프라인

```bash
# 1. Q&A 오래된 글 → 최신 글 전수 크롤링 (공개 + 답변 완료 글만 수집)
.venv/bin/python crawler.py --site all --days 365 --limit 0

# 2. Gemini AI 배치 분류 (질문+답변 종합 분석, 비과학·행정 질문 즉시 제외)
.venv/bin/python classifier.py --model gemini-3.5-flash-lite --batch-size 20 --concurrency 2 --interval 2.5

# 3. 단일 HTML 대시보드 생성 및 브라우저로 열기
.venv/bin/python build_dashboard.py && open output/dashboard.html
```

소량 테스트 시에는 건수를 제한할 수 있습니다.

```bash
.venv/bin/python crawler.py --site all --limit 10 --max-pages 3
.venv/bin/python classifier.py --limit 20 --batch-size 10
.venv/bin/python build_dashboard.py && open output/dashboard.html
```

## 주요 CLI 옵션

### 1. `crawler.py`

| 옵션 | 기본값 | 설명 |
| --- | --- | --- |
| `--site` | `all` | 수집 대상 사이트 (`all`, `megastudy`, `megastudy_bgb`) |
| `--days` | `365` | 최근 N일 이내 작성된 게시글만 수집 |
| `--limit` | `0` | 사이트당 최대 신규 수집 건수 (`0`=제한 없이 전체 수집) |
| `--max-pages` | `200` | 최대 탐색 페이지 수 |
| `--headless` / `--no-headless` | 자동 | 세션 유무에 따라 자동 결정 (강제 전환 가능) |
| `--relogin` | `False` | 저장된 세션을 무시하고 재로그인 |
| `--refresh-unanswered` | `False` | 기존 미답변 레코드가 있을 때 답변 재수집 |
| `--inspect` | `False` | 목록/상세 DOM 구조를 `data/debug/`에 덤프 후 종료 |

- 각 게시판의 마지막 페이지를 자동 탐색한 뒤 **가장 오래된 페이지 끝 행부터 1페이지 최신 글 순**으로 역순 순회합니다.
- **비공개(비밀글)** 및 **답변 대기(미답변)** 게시글은 상세 페이지를 열지 않고 건너뛰며 DB에도 저장하지 않습니다.
- 이미 수집 완료(`status='ok'`)되었거나 비과학 질문으로 제외(`status='excluded'`)된 `(site, post_id)`는 재방문하지 않습니다.
- 수집 완료 시 사이트별 최신 수집 날짜(`newest_posted_at`), 최신 `post_id`(`newest_post_id`), 마지막 페이지(`last_page_seen`), 누적 건수(`total_saved`)가 SQLite `crawl_state` 테이블에 자동 기록됩니다.

### 2. `classifier.py`

| 옵션 | 기본값 | 설명 |
| --- | --- | --- |
| `--site` | `all` | 분류 대상 사이트 필터 (`all`, `megastudy`, `megastudy_bgb`) |
| `--limit` | 전체 미분류 | 한 번에 분류할 최대 건수 |
| `--model` | `gemini-3.5-flash-lite` | 사용할 Gemini 모델 ID |
| `--batch-size` | `20` | API 1회 호출당 묶음 처리 건수 |
| `--concurrency` | `2` | 동시 비동기 워커 수 |
| `--interval` | `2.5` | 전역 최소 요청 간격(초, RatePacer로 429 폭주 방지) |
| `--reclassify` | `False` | 이미 분류된 게시글도 다시 분류 |

- `[학생 질문]`과 `[조교/강사 답변]`을 함께 분석해 `1A: 시간과 공간` ~ `2P: 사회적 쟁점과 과학 윤리`(총 33개 중단원) 중 하나로 라벨링합니다.
- 사용 중 일일 한도 초과(429) 또는 503 장애가 발생하면 `FALLBACK_MODELS` 목록의 가용 모델로 자동 전환해 멈추지 않고 이어서 분류합니다.
- 학습법·교재 배송·강의 일정·오탈자 제보·인사 등 과학과 무관한 행정 질문은 `posts.status='excluded'`로 마킹해 대시보드 집계에서 즉시 제외합니다.
- 사람이 `review_server.py`로 수정한 항목(`source='human'`)은 `--reclassify` 실행 시에도 덮어쓰지 않고 보존합니다.

### 3. `review_server.py` (대시보드 내 직접 중단원 수정)

대시보드에서 AI가 잘못 분류한 중단원(`1A`~`2P`)을 바로 수정해 DB와 HTML에 즉시 반영하려면 로컬 서버를 함께 띄운 상태로 사용합니다.

```bash
.venv/bin/python review_server.py
```

- `http://127.0.0.1:8766/`에서 대시보드가 바로 열리며, 행을 펼쳐 **중단원 수정 드롭다운 → 저장**을 누르면 `classifications`가 `source='human'`으로 영구 저장되고 차트·KPI·`output/dashboard.html`이 즉시 동기화됩니다. (`비과학 제외` 버튼으로 행정 문의 즉시 제외 가능)
- 로컬 서버가 백그라운드에서 켜져 있으면 `output/dashboard.html`을 `file://`로 직접 열었을 때도 동일하게 수정 사항이 DB에 저장됩니다.
- 전체 필드를 한꺼번에 편집하는 기존 편집기 화면은 `http://127.0.0.1:8766/editor`에서 이용할 수 있습니다.

### 4. `build_dashboard.py`

`data/qna.db`에서 `status='ok'`, 답변 존재, `통합과학1`/`통합과학2` 소속, 비행정 유형(`단순 강의·교재 문의/기타` 제외) 조건을 모두 만족하는 과학 Q&A만 추출해 `output/dashboard.html`을 생성합니다.

```bash
.venv/bin/python build_dashboard.py
```

## 증분 업데이트 운영 방법

추후 새로 올라오고 답변이 완료된 질문만 추가 반영하려면 아래 순서로 실행하면 됩니다.

```bash
.venv/bin/python crawler.py --site all --days 30 --limit 0
.venv/bin/python classifier.py
.venv/bin/python build_dashboard.py
```

## GitHub Pages 정적 배포 (읽기 전용 공유)

지인들에게 대시보드 **열람·필터·키워드 검색·원문 확인**만 인터넷으로 공유하고, 수정은 로컬 맥에서만 할 때는 Docker나 NAS 없이 GitHub Pages로 바로 띄울 수 있습니다. (`github.io` 등 원격 정적 호스트에서는 수정 UI가 자동으로 숨겨집니다.)

1. **초기 배포 (최초 1회)**
   - `build_dashboard.py` 실행 시 `output/dashboard.html`과 함께 `docs/index.html`, `docs/.nojekyll`이 자동 생성됩니다.
   - GitHub에서 새 저장소를 만든 뒤 연결해 푸시합니다(`.gitignore`로 `.env`, `data/auth/`, `data/*.db`는 자동 제외됨).
     ```bash
     git remote add origin <내_깃허브_저장소_URL>
     git push -u origin main
     ```
   - GitHub 저장소 **Settings → Pages → Build and deployment**에서 `Source: Deploy from a branch`, `Branch: main`, `Folder: /docs` 선택 후 **Save**.

2. **이후 Q&A 추가 수집·수정 후 재배포**
   ```bash
   .venv/bin/python crawler.py --site all --days 30 --limit 0
   .venv/bin/python classifier.py
   .venv/bin/python build_dashboard.py
   git add docs/index.html && git commit -m "Update Q&A dashboard" && git push
   ```

## 시놀로지 NAS (Container Manager / Docker) 배포 가이드

다른 PC·모바일에서도 대시보드를 보고 중단원(`1A`-`2P`)을 직접 수정·저장하려면 시놀로지 NAS **Container Manager**로 `review_server.py`를 컨테이너로 띄우는 방식을 권장합니다.

1. **NAS 폴더 준비 (`File Station`)**
   - 예: `/volume1/docker/hsscience-qna` 폴더를 만들고 아래 파일만 업로드합니다.
   - 코드/설정: `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `common.py`, `curriculum.py`, `build_dashboard.py`, `review_server.py`, `templates/`
   - 데이터: `data/qna.db`, `output/dashboard.html`
   - **주의**: `.env`(API 키)와 `data/auth/`(메가스터디 로그인 세션)는 **NAS에 절대 업로드하지 마세요.**

2. **Container Manager에서 빌드 및 실행**
   - DSM **Container Manager** → **프로젝트** → **생성**
   - 경로로 `/volume1/docker/hsscience-qna` 선택 (`docker-compose.yml` 자동 인식) → **다음** → 빌드 및 실행
   - 같은 네트워크(LAN/Wi-Fi)에서 `http://<NAS_IP>:8766/` 으로 접속 확인

3. **외부(모바일/다른 PC) 접속 설정**
   - DSM **제어판 → 로그인 포털 → 고급 → 역방향 프록시**에서 규칙 추가:
     - 소스: `HTTPS`, 호스트명(예: `qna.내도메인.synology.me`), 포트 `443`
     - 대상: `HTTP`, 호스트명 `localhost`, 포트 `8766`
   - 공유기/모뎀에서 `443`(또는 HTTPS 포트) 포트포워딩 및 **제어판 → 보안 → 인증서**에서 Let's Encrypt 인증서를 연결하면 모바일에서도 HTTPS로 바로 접속·수정할 수 있습니다.
   - (참고: 비공개 URL이더라도 외부 노출이 부담된다면 역방향 프록시 또는 DSM 접근 제어 프로필로 IP/비밀번호 제한을 거는 것을 권장합니다.)

4. **맥 ↔ NAS 데이터 안전 동기화 순서 (중요)**
   - NAS에서 지인·본인이 수정한 중단원(`source='human'`)이 덮어씌워지지 않도록, 신규 크롤링 업데이트 시에는 **반드시 아래 순서**를 따르세요.
   1. **NAS Container Manager에서 프로젝트 일시 중지(Stop)** (`qna.db` WAL 파일 잠금 방지)
   2. NAS의 `data/qna.db`를 맥의 `data/qna.db`로 복사(백업 겸용)
   3. 맥에서 크롤링·분류·빌드 실행:
      ```bash
      .venv/bin/python crawler.py --site all --days 30 --limit 0
      .venv/bin/python classifier.py
      .venv/bin/python build_dashboard.py
      ```
   4. 갱신된 `data/qna.db`와 `output/dashboard.html`을 NAS의 `/volume1/docker/hsscience-qna/`로 업로드(WAL 파일 `qna.db-wal`/`qna.db-shm`이 NAS에 남아 있다면 같이 덮어쓰거나 삭제)
   5. **NAS Container Manager에서 프로젝트 다시 시작(Start)**

## 트러블슈팅

- **메가스터디 세션 만료 오류가 발생하는 경우**
  ```bash
  .venv/bin/python crawler.py --site megastudy --relogin --no-headless --limit 5
  ```
- **API 일일 요청 한도(RPD) 또는 429 오류가 발생하는 경우**
  - 일일 한도 초과 시 스크립트가 즉시 중단(종료 코드 `4`)되며, 그때까지 분류/제외된 레코드는 DB에 안전하게 커밋됩니다.
  - 한도 여유가 있는 `--batch-size 20` 이상으로 묶어 호출 수를 줄이거나 `--model` 옵션으로 다른 모델을 지정해 이어서 실행하세요(이미 처리된 글은 자동 건너뜀).
- **상세 로그 확인**
  - `logs/crawler.log`, `logs/classifier.log`, `logs/build_dashboard.log`에서 전체 기록을 확인할 수 있습니다.
