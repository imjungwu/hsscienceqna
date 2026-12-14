# 통합과학 인강 Q&A 분석 파이프라인 — Windows 이관 및 운영 가이드

이 문서는 macOS에서 구축한 **2022 개정 통합과학 인강 Q&A 분석 파이프라인**을 Windows 노트북(및 Windows용 Antigravity/AGY 에이전트)에서도 동일하게 관리·업데이트·배포하기 위한 인수인계 가이드다.

---

## 1. 저장소 및 배포 정보

- **GitHub 저장소**: `https://github.com/imjungwu/hsscienceqna.git` (`main` 브랜치)
- **GitHub Pages (공개 대시보드)**: `https://imjungwu.github.io/hsscienceqna/`
  - `main` 브랜치의 `docs/` 폴더(`docs/index.html`, `docs/.nojekyll`)로 자동 배포된다.
- **수집 대상(2곳 고정, 대성마이맥 `mimac` 제외)**:
  - `megastudy`: 메가스터디 J&B `[통합과학] 마스터 개념완성` (`chr_cd=60687`)
  - `megastudy_bgb`: 메가스터디 배기범 `[통합과학] AXIS 기본개념 <시작의 방향이 결과를 결정한다>` (`chr_cd=60660`)
- **단원 체계**: 2022 개정 통합과학 1·2 **`1A`~`2P` 33개 중단원 코드 고정** (`curriculum.py`).
  - 대시보드에 검수상태/신뢰도 UI는 추가하지 않는다.
  - 답변이 완료된 공개 질문만 수집하며, 학습법·교재 배송 등 비과학/행정 문의는 분류 단계에서 제외한다.

---

## 2. 프로젝트 파일 구조

| 파일 / 폴더 | 역할 | Git 포함 |
| --- | --- | --- |
| `crawler.py` | Playwright(`headless=False`) 로그인 및 증분 크롤러 (`megastudy`, `megastudy_bgb`) | O |
| `classifier.py` | `google-genai` SDK 기반 `1A`~`2P` 자동 분류기 (비과학 제외, 모델 폴백) | O |
| `build_dashboard.py` | `data/qna.db` → `output/dashboard.html` & `docs/index.html` 동시 빌드 | O |
| `review_server.py` | 로컬 웹 서버(기본 포트 `8766`) + 대시보드 인라인 중단원 수정(`/api/update`)·비과학 제외(`/api/exclude`) | O |
| `templates/dashboard_template.html` | 단일 HTML 대시보드 템플릿 (`localhost`/`127.0.0.1`에서만 수정 바 노출, `github.io`에서는 읽기 전용) | O |
| `curriculum.py` / `common.py` | `1A`~`2P` 단원 정의 및 SQLite DB 스키마/유틸 | O |
| `docs/index.html` | GitHub Pages 배포용 최신 단일 HTML (569건 내장) | O |
| `output/dashboard.html` | 로컬 열람용 단일 HTML (`docs/index.html`과 동일 내용) | O |
| `data/qna.db` | SQLite 원문 + AI 분류 DB (~3.4MB, 증분 수집 기준점) | **X (`.gitignore`)** |
| `.env` | `GEMINI_API_KEY=<REDACTED>` | **X (`.gitignore`)** |
| `data/auth/megastudy.json` | 메가스터디 로그인 쿠키 세션 | **X (`.gitignore`)** |

> **보안 주의**: `.env`, `data/qna.db`, `data/auth/`는 `.gitignore`로 제외되어 있다. 절대 `git add -f`로 공개 저장소에 올리지 말 것.

---

## 3. Windows 최초 세팅 (PowerShell 기준)

### 3-1. 저장소 클론 및 Python 가상환경 구성
```powershell
git clone https://github.com/imjungwu/hsscienceqna.git
cd hsscienceqna

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\playwright.exe install chromium
```

### 3-2. Git에 없는 로컬 파일 이관
1. **`data\qna.db` (필수)**:
   - macOS의 `/Users/yoon/Antigravity/HSScinence/data/qna.db` 파일을 Google Drive / Synology NAS / USB 등으로 복사해 Windows 프로젝트의 `data\qna.db`에 넣는다.
   - 이 파일이 있어야 기존 569건 데이터와 증분 크롤링 기준점이 유지된다.
2. **`.env` (AI 분류 시 필수)**:
   - 프로젝트 루트에 `.env` 파일을 만들고 아래 한 줄을 저장한다:
     ```env
     GEMINI_API_KEY=여기에_본인_키_입력
     ```
3. **`data\auth\megastudy.json` (선택)**:
   - 안 옮겨도 Windows에서 `crawler.py`를 처음 돌릴 때 뜨는 Chromium 창에서 메가스터디에 1회 로그인하고 터미널에서 `Enter`를 누르면 자동 저장된다.

### 3-3. 세팅 정상 동작 확인
```powershell
# 1) DB에서 대시보드 HTML 재생성 테스트
.\.venv\Scripts\python.exe build_dashboard.py

# 2) 로컬 검수 서버 실행 (기본 포트 8766)
.\.venv\Scripts\python.exe review_server.py --port 8766
```
브라우저에서 `http://127.0.0.1:8766/`이 열리고 질문 행을 펼쳤을 때 **중단원 수정 바**가 보이면 성공.

---

## 4. 일상 운영 및 GitHub Pages 업데이트 루틴 (Windows PowerShell)

### 4-1. 신규 Q&A 수집 → 분류 → 대시보드 갱신
```powershell
# 1) 증분 크롤링 (이미 DB에 있는 글은 건너뜀)
.\.venv\Scripts\python.exe crawler.py --site all --days 365 --limit 1000

# 2) 미분류 건만 AI 자동 분류 (1A~2P, 비과학 자동 제외)
.\.venv\Scripts\python.exe classifier.py

# 3) 대시보드 재빌드 (output/dashboard.html & docs/index.html 동시 갱신)
.\.venv\Scripts\python.exe build_dashboard.py
```

### 4-2. 로컬에서 중단원 오분류 수정 / 비과학 제외 (선택)
```powershell
.\.venv\Scripts\python.exe review_server.py --port 8766
```
- `http://127.0.0.1:8766/`에서 질문 행을 펼쳐 `중단원 수정 → 저장` 또는 `비과학 제외`를 누르면 `data/qna.db`와 `output/dashboard.html`, `docs/index.html`이 즉시 함께 갱신된다.

### 4-3. GitHub에 푸시해 GitHub Pages 배포
```powershell
git status
git add docs/index.html output/dashboard.html templates/dashboard_template.html
git commit -m "Update Q&A dashboard"
git push origin main
```
- `git push` 후 1-2분 뒤 `https://imjungwu.github.io/hsscienceqna/`에 자동 반영된다.
- Windows에서 Git 인증이 처음이면 Git Credential Manager(브라우저 로그인 창) 또는 `gh auth login`으로 로그인한다.

---

## 5. Mac ↔ Windows 양쪽에서 번갈아 관리할 때 주의사항

1. **코드 및 대시보드 HTML**: 작업 시작 전 `git pull origin main`, 작업 끝난 뒤 `git push origin main`으로 동기화한다.
2. **`data/qna.db` 동기화**: Git으로 추적되지 않으므로, 크롤링·분류·중단원 수정을 한 PC에서 끝낸 뒤 최신 `data/qna.db`를 NAS/클라우드에 백업하고 다른 PC에서 덮어써야 데이터가 어긋나지 않는다.
3. **포트 충돌 주의**: 로컬 검수 서버 기본 포트는 `8766`이다 (`--port` 옵션으로 변경 가능).
