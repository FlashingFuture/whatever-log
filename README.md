# whatever.log

> 뭐라도 하겠지.

Windows에서 어떤 프로그램·사이트를 얼마나 썼는지 기록하고, 정한 목표만큼 했는지 보여 주는 앱입니다. 기록은 이 PC에만 저장됩니다.

> 상태: **정식**(1.0.0). AI 요약과 일정(캘린더)은 아직 없습니다.

## 기능

| 기능 | 하는 일 |
| --- | --- |
| 기록 | 15초마다 쓰고 있는 프로그램과 입력 여부를 기록합니다. 크롬·엣지는 사이트(도메인)도 기록합니다 |
| 사용 현황 | 일·주·월 단위로 프로그램·사이트별 사용 시간(활성·유휴·백그라운드)을 봅니다 |
| 목표 | 목표에 프로그램·사이트를 연결하고 하루 목표 시간과 요일을 정해, 달성률을 봅니다 |
| 알림 | "23시까지 30분을 못 채우면 알림" 같은 규칙으로 Windows 알림을 받습니다 |
| 하루 보고서 | 매일 어제의 목표별 시간·달성률·연속 달성을 남기고, 회고를 적습니다 |
| 바로 실행 | 기록된 프로그램과 목표에 연결한 사이트를 화면에서 바로 엽니다 |
| 동기화(선택) | Google 로그인하면 목표와 날짜별 달성 시간을 여러 PC에서 같이 쓰고, 보고서 메일을 받습니다. 동기화하는 기기는 기기 관리에서 이름을 붙이거나 지웁니다 |

로그인하지 않아도 동기화를 뺀 모든 기능이 동작합니다. 프로그램·사이트 이름과 기록은 서버로 보내지 않습니다 — 무엇이 어디로 가는지는
[docs/data-handling.md](docs/data-handling.md)에 있습니다.

> **다음 버전(1.1.0, 개발 중)**: 목표에 할 일을 두고, 동기화하는 사용자가 공유를 켜면(따로 묻습니다) 할 일과 **목표에 등록한 프로세스만** 서버와 공유합니다. 사용 기록은 보내지 않고,
> 목표를 이어 가는 데 필요한 "이 목표는 어느 프로그램으로 하는가"만 나눠 여러 PC(그리고 계획 중인 [홈페이지](docs/versions/later/homepage.md))에서
> 같은 목표를 효율적으로 이어 갑니다.

## 설치 (Windows)

1. [Releases](https://github.com/FlashingFuture/whatever-log/releases)에서 `whatever-log-<버전>-setup.exe`를 받아 실행합니다. 관리자 권한과 파이썬은 필요 없습니다.
2. 시작 메뉴의 **whatever.log**를 엽니다. 기록은 로그인할 때 자동으로 시작됩니다.
   같은 화면을 브라우저에서 `http://127.0.0.1:8787`로도 볼 수 있습니다(이 PC 안에서만 열립니다 — 앱 메뉴의 "브라우저에서 열기").

- **업데이트**: 새 버전 알림의 "받기"로 받은 setup을 실행합니다. 데이터(`%LOCALAPPDATA%\whatever.log`)는 그대로 이어집니다.
- **제거**: "설정 → 앱"에서 whatever.log를 제거합니다. 데이터를 지울지는 그때 고릅니다(기본은 남김).
- **zip**: `whatever-log-<버전>-win64.zip`을 옮기지 않을 곳에 풀고 `install.cmd`를 실행합니다. 제거는 그 폴더에서 `whatever-log.cmd uninstall`
  (데이터까지 지우려면 `--remove-data`). zip 설치본 위에 setup을 실행하면 setup 설치로 넘어갑니다.

---

## 개발

### 프로젝트 방향

#### 1. 모노레포
기록 에이전트, 앱 UI, 공통 로직을 하나의 저장소에서 관리합니다. 실행 단위(앱)와 재사용 단위(패키지)를 나누고, 공통 타입과 규칙은 한 곳에서 정의합니다.

#### 2. 확장성 있는 설계
- **역할별 분리**: 수집 · 저장 · 집계 · 요약 · UI는 서로의 내부 구현을 몰라도 동작하도록 경계를 둡니다.
- **교체 가능한 구성 요소**: 저장소, AI 제공자(외부 API / 로컬 모델), 수집 방식은 인터페이스 뒤에 두어 나중에 바꿀 수 있게 합니다.
- **필요할 때 추가**: 지금 필요하지 않은 기능과 추상화는 미리 만들지 않습니다.

#### 3. 가독성 우선
- 영리한 코드보다 읽히는 코드를 택합니다.
- 이름만 보고 역할을 알 수 있게 짓습니다.
- 디렉터리 구조만 봐도 앱의 흐름이 보이게 둡니다.

#### 4. 로컬 우선
기록은 기본적으로 사용자 기기에 저장하고, 민감한 정보는 외부로 보내지 않는 것을 기본값으로 합니다.

### 구조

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

### 로드맵

- [x] **Phase 0**: 모노레포 골격, 기본 앱 실행
- [x] **Phase 1**: 프로세스 기록과 저장, 기본 조회 화면
- [ ] **Phase 2**: 목표·캘린더, 일 단위 집계 — 목표·집계·목표 동기화는 됨, 캘린더(일정 배치)는 남음
- [ ] **Phase 3**: AI 일일 요약과 목표 연관성 분석

버전별 목표와 개발 목록은 [docs/versions/](docs/versions/)에 있습니다.

### 개발 환경

- **Python**: 3.14 (`.python-version` — uv가 읽는다. CI·릴리스 빌드와 같은 버전). [uv](https://docs.astral.sh/uv/) workspace로 묶여 있어 루트에서 `uv sync` 한 번이면 된다.
- **Node**: 24.x LTS (`package.json`의 `engines.node`, `.mise.toml` 참고)
- **패키지 매니저**: pnpm — `corepack enable` 후 `pnpm install`
- **Lint/Format**: `pnpm lint`, `pnpm format` (Biome)
- **테스트**: `pnpm check` — 바뀐 파일에 해당하는 lint·타입 검사·테스트만 골라 돌린다(파이썬은 의존하는 프로젝트의 테스트까지). 전부는 `pnpm check:all`. PR마다 CI(`.github/workflows/ci.yml`)가 같은 스크립트로 돌린다.
- **버전 관리(로컬)**: [mise](https://mise.jdx.dev/)로 Node·Python 버전을 고정해뒀습니다 (`.mise.toml`). `mise install`로 맞는 버전을 받고, `mise activate`를 쉘 프로필에 추가하면 디렉터리 진입 시 자동 전환됩니다.
- **Docker**: `docker-compose.yml` + `Dockerfile`로 개발 환경을 컨테이너화할 수 있습니다. 앱 빌드용이 아니라 여러 디바이스에서 동일한 Node 버전을 보장하는 용도입니다. `docker compose run --rm dev bash`로 들어가서 작업하면 됩니다. (빌드/실행 검증 완료) `docker compose up server`는 Cloudflare 쪽(Worker + 로컬 D1)을 `127.0.0.1:8790`에 띄워 동기화를 시험하는 용도입니다(`docs/server.md`의 "로컬 시험").
- **저장소에서 바로 실행**: `uv sync` 뒤 `uv run whatever-log install` 한 번이면 자동 시작 등록, 시작 메뉴 바로가기, 화면 빌드까지 한다(데이터는 앱 폴더 안에 쌓인다). 자세한 명령과 릴리스 절차는 `docs/install-and-run.md`.

### 문서

- [docs/README.md](docs/README.md)에 문서 지도와 규칙이 있습니다.
- **최상위 문서**(`docs/*.md`)는 영역별(전체 구조, 기록, hub, 화면, 목표·알림, 로그인·동기화, 서버, 설치·실행, 개발 환경)로 **지금의 구조와 주요 이슈**만 담고, 코드를 바꿀 때 같은 PR에서 함께 고칩니다.
- **버전 문서**(`docs/versions/<버전>.md`)는 그 버전의 목표와 개발 목록입니다. 지금 개발 중인 버전은 [1.1.0](docs/versions/1.1.0.md)(로컬 AI·목표 할 일)이고, 마지막으로 출시한 버전은 [1.0.0](docs/versions/1.0.0.md)(정식 — 화면 개편)입니다. 아직 버전을 정하지 않은 구상은 [docs/versions/later/](docs/versions/later/)에 있습니다.
- 베타 기간의 설계 문서 원본은 [docs/versions/1.0.0-beta/](docs/versions/1.0.0-beta/README.md)에 기록으로 남아 있습니다(지금 상태의 기준은 아닙니다).

## 라이선스

[MIT](LICENSE)
