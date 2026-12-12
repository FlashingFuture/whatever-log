# whatever.log

> 뭐라도 하겠지.

PC에서 실행 중인 프로세스와 활성 창을 주기적으로 기록하고, 사용자가 설정한 목표·일정과 비교해 **AI 기반 일일 요약과 목표 달성 연관성**을 제공하는 앱입니다.

> 상태: **베타** — 기록·조회·목표, Google 로그인과 목표 동기화까지 동작합니다. AI 요약과 일정(캘린더)은 아직 없습니다.

---

## 설치 (Windows)

1. [Releases](https://github.com/FlashingFuture/whatever-log/releases)에서 `whatever-log-<버전>-setup.exe`를 받아 실행합니다. 관리자 권한은 필요 없고, 파이썬도 함께 설치되어 따로 설치할 것이 없습니다.
2. 시작 메뉴의 **whatever.log**를 엽니다. 기록기는 로그인할 때 자동으로 시작됩니다.

- **업데이트**: 새 버전의 setup을 실행합니다. 기록과 목표는 `%LOCALAPPDATA%\whatever.log`에 있어서 그대로 이어집니다.
- **제거**: Windows "설정 → 앱"에서 whatever.log를 제거합니다. 기록 데이터는 그때 지울지 고를 수 있습니다(기본은 남김 — 다시 설치하면 이어집니다).
- **zip으로 쓰려면**: `whatever-log-<버전>-win64.zip`을 **옮기지 않을 곳**에 풀고 `install.cmd`를 실행합니다. 제거는 그 폴더에서 `whatever-log.cmd uninstall`(데이터까지 지우려면 `--remove-data`). 이전에 zip으로 설치했다면 setup을 실행해도 됩니다 — 자동 시작을 넘겨받고 데이터도 이어집니다(옛 폴더는 그 뒤에 지워도 됩니다).

자세한 동작과 릴리스 절차는 [docs/install-and-run.md](docs/install-and-run.md)에 있습니다.

### Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

> **Status:** applied for, not yet in effect. Releases up to now are **not signed** — Windows may show a SmartScreen warning.
> 현재 SignPath Foundation에 서명을 신청하는 단계이며, 지금까지의 릴리스는 서명되지 않았습니다.

- **What is signed:** only the Windows installer and uninstaller built from this repository by the [release workflow](.github/workflows/release.yml)
  (GitHub Actions). Bundled third-party binaries (the Python runtime and libraries) keep their own signatures or stay unsigned; we never sign them under our name.
- **Team roles:** committers, reviewers and approvers — [FlashingFuture](https://github.com/FlashingFuture) (sole maintainer). Contributions from others are reviewed
  before merging, and every signed release is approved manually.
- **Privacy:** records stay on your PC. What leaves the PC (only when you sign in, and the daily update check you can turn off) is described in
  [docs/data-handling.md](docs/data-handling.md).

---

## 기능

- **기록**: 15초마다 활성 창과 창이 있는 프로세스, 입력 여부를 기록합니다. 크롬·엣지는 보고 있는 사이트(도메인)도 기록합니다.
- **조회**: 기간을 골라 앱·사이트별 사용 시간을 봅니다.
- **목표**: 목표를 만들고 앱·사이트를 연결해 목표 시간 대비 얼마나 했는지 봅니다.
- **알림**: "23시까지 30분을 못 채우면 알려 줘" 같은 규칙으로 Windows 알림을 받고, 홈의 "오늘의 알림"에서 오늘 남은 일을 미리 봅니다.
- **바로 실행**: 기록된 프로그램을 차트·알림·상세 화면에서 바로 엽니다.
- **동기화(선택)**: Google로 로그인하면 목표 목록과 기기별 달성도를 여러 PC에서 함께 씁니다. 프로세스·사이트 이름과 기록은 서버로 보내지 않습니다([docs/data-handling.md](docs/data-handling.md)).
- **예정**: 목표 관련 일정을 캘린더에 배치, AI 일일 요약과 목표 연관성 분석.

---

## 프로젝트 방향

### 1. 모노레포
기록 에이전트, 앱 UI, 공통 로직을 하나의 저장소에서 관리합니다. 실행 단위(앱)와 재사용 단위(패키지)를 나누고, 공통 타입과 규칙은 한 곳에서 정의합니다.

### 2. 확장성 있는 설계
- **역할별 분리**: 수집 · 저장 · 집계 · 요약 · UI는 서로의 내부 구현을 몰라도 동작하도록 경계를 둡니다.
- **교체 가능한 구성 요소**: 저장소, AI 제공자(외부 API / 로컬 모델), 수집 방식은 인터페이스 뒤에 두어 나중에 바꿀 수 있게 합니다.
- **필요할 때 추가**: 지금 필요하지 않은 기능과 추상화는 미리 만들지 않습니다.

### 3. 가독성 우선
- 영리한 코드보다 읽히는 코드를 택합니다.
- 이름만 보고 역할을 알 수 있게 짓습니다.
- 디렉터리 구조만 봐도 앱의 흐름이 보이게 둡니다.

### 4. 로컬 우선
기록은 기본적으로 사용자 기기에 저장하고, 민감한 정보는 외부로 보내지 않는 것을 기본값으로 합니다.

---

## 구조

```
.
├─ apps/
│  ├─ recorder/   # 기록기: 활성 창·프로세스·사이트를 SQLite에 기록
│  ├─ hub/        # 로컬 HTTP API: 집계·목표·계정을 화면에 제공
│  ├─ ui/         # 화면(Vite + TypeScript)
│  ├─ desktop/    # 화면을 띄우는 창(pywebview)
│  ├─ sync/       # 동기화 에이전트: 목표를 서버와 주기적으로 맞춤
│  ├─ launcher/   # `whatever-log` 명령: 설치·시작·종료·상태
│  └─ server/     # 서버(Cloudflare Workers + D1): 로그인, 목표 동기화
├─ packages/      # 재사용 단위: aggregation, goals, goalsync, cloud, chromium, supervision, common, reports
├─ docs/          # 문서: 영역별 지금 상태(최상위), 버전별 목표와 개발 목록(versions/)
├─ scripts/       # 릴리스 번들 만들기(build_release.py)와 설치 스크립트
└─ .github/       # CI(ci.yml)와 릴리스(release.yml)
```

---

## 로드맵

- [x] **Phase 0**: 모노레포 골격, 기본 앱 실행
- [x] **Phase 1**: 프로세스 기록과 저장, 기본 조회 화면
- [ ] **Phase 2**: 목표·캘린더, 일 단위 집계 — 목표·집계·목표 동기화는 됨, 캘린더(일정 배치)는 남음
- [ ] **Phase 3**: AI 일일 요약과 목표 연관성 분석

버전별 목표와 개발 목록은 [docs/versions/](docs/versions/)에 있습니다.

---

## 개발 환경

- **Python**: 3.14 (`.python-version` — uv가 읽는다. CI·릴리스 빌드와 같은 버전). [uv](https://docs.astral.sh/uv/) workspace로 묶여 있어 루트에서 `uv sync` 한 번이면 된다.
- **Node**: 24.x LTS (`package.json`의 `engines.node`, `.mise.toml` 참고)
- **패키지 매니저**: pnpm — `corepack enable` 후 `pnpm install`
- **Lint/Format**: `pnpm lint`, `pnpm format` (Biome)
- **테스트**: `pnpm check` — 바뀐 파일에 해당하는 lint·타입 검사·테스트만 골라 돌린다(파이썬은 의존하는 프로젝트의 테스트까지). 전부는 `pnpm check:all`. PR마다 CI(`.github/workflows/ci.yml`)가 같은 스크립트로 돌린다.
- **버전 관리(로컬)**: [mise](https://mise.jdx.dev/)로 Node·Python 버전을 고정해뒀습니다 (`.mise.toml`). `mise install`로 맞는 버전을 받고, `mise activate`를 쉘 프로필에 추가하면 디렉터리 진입 시 자동 전환됩니다.
- **Docker**: `docker-compose.yml` + `Dockerfile`로 개발 환경을 컨테이너화할 수 있습니다. 앱 빌드용이 아니라 여러 디바이스에서 동일한 Node 버전을 보장하는 용도입니다. `docker compose run --rm dev bash`로 들어가서 작업하면 됩니다. (빌드/실행 검증 완료) `docker compose up server`는 Cloudflare 쪽(Worker + 로컬 D1)을 `127.0.0.1:8790`에 띄워 동기화를 시험하는 용도입니다(`docs/server.md`의 "로컬 시험").
- **저장소에서 바로 실행**: `uv sync` 뒤 `uv run whatever-log install` 한 번이면 자동 시작 등록, 시작 메뉴 바로가기, 화면 빌드까지 한다(데이터는 앱 폴더 안에 쌓인다). 자세한 명령은 `docs/install-and-run.md`.

## 문서

- [docs/README.md](docs/README.md)에 문서 지도와 규칙이 있습니다.
- **최상위 문서**(`docs/*.md`)는 영역별(전체 구조, 기록, hub, 화면, 목표·알림, 로그인·동기화, 서버, 설치·실행, 개발 환경)로 **지금의 구조와 주요 이슈**만 담고, 코드를 바꿀 때 같은 PR에서 함께 고칩니다.
- **버전 문서**(`docs/versions/<버전>.md`)는 그 버전의 목표와 개발 목록입니다. 지금 개발 중인 버전은 [1.0.0-beta.5](docs/versions/1.0.0-beta.5.md)(설치형 배포), 그다음은 [1.0.0](docs/versions/1.0.0.md)(화면 개편)이고, 마지막으로 출시한 버전은 [1.0.0-beta.4](docs/versions/1.0.0-beta.4.md)입니다.
- 베타 기간의 설계 문서 원본은 [docs/versions/1.0.0-beta/](docs/versions/1.0.0-beta/README.md)에 기록으로 남아 있습니다(지금 상태의 기준은 아닙니다).

## 라이선스

[MIT](LICENSE)
