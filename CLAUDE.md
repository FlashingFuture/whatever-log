# CLAUDE.md

이 파일은 README.md의 "프로젝트 방향"을 Claude가 작업할 때 지켜야 할 규칙으로 옮긴 것입니다. README는 사람을 위한 설명, 이 파일은 코드를 작성/수정할 때의 판단 기준입니다.

## 문서 (`docs/`) — 규칙 전문은 `docs/README.md`

- **최상위 문서(`docs/*.md`)는 지금 코드의 구조·주요 규칙·주요 이슈**만 담고, 코드와 늘 맞아야 합니다. 작업 전에 그 영역의 최상위 문서를 읽고,
  구조·동작·규칙을 바꾸면 **같은 변경(PR)에서 그 문서를 고치세요.** 논의·대안·경위는 쓰지 않습니다.
- **버전 문서(`docs/versions/<버전>.md`)는 그 버전의 목표·개발 목록·결정**입니다. 개발할 일을 시작하기 전에 지금 버전 문서에서 범위와 방향을 확인하고,
  끝내면 목록의 상태를 고치세요. 아직 버전을 정하지 않은 구상은 `docs/versions/later/`에 있습니다.
- **`docs/versions/1.0.0-beta/`는 베타 기간 설계 문서의 원본(기록)입니다. 참고하지 말고 고치지도 마세요** — 결론이 바뀐 논의가 그대로 남아 있습니다.
- 코드 주석에서 문서를 가리킬 때는 최상위 문서를 가리킵니다. `docs/data-handling.md`는 앱이 GitHub 주소로 직접 여는 문서라 옮기거나 이름을 바꾸지 마세요.
- 문서와 코드가 어긋나면 코드가 사실입니다. 어긋남을 발견하면 문서를 고치거나 사용자에게 알리세요.

## 아키텍처 원칙

- **모노레포 구조**: `apps/`(실행 단위)와 `packages/`(재사용 단위)를 구분합니다. 새 코드를 추가하기 전에 어느 쪽에 속하는지 먼저 정하세요.
- **역할별 분리**: 수집 · 저장 · 집계 · 요약 · UI는 서로의 내부 구현을 몰라도 동작해야 합니다. 레이어를 건너뛰어 직접 의존하는 코드를 만들지 마세요.
- **교체 가능한 구성 요소**: 저장소, AI 제공자(외부 API / 로컬 모델), 수집 방식은 인터페이스 뒤에 둡니다. 특정 구현에 직접 결합된 코드를 작성하지 마세요.
- **필요할 때 추가**: 지금 쓰이지 않는 기능·추상화·설정 옵션을 미리 만들지 않습니다. 로드맵에 없는 범위를 선제적으로 구현하지 마세요.

## 코드 스타일

- 영리한 코드보다 읽히는 코드를 택합니다.
- 이름만 보고 역할을 알 수 있게 짓습니다.
- 디렉터리 구조만 봐도 흐름이 보이도록 파일을 배치합니다.
- **docstring/주석**: 모듈 docstring에는 그 모듈이 맡는 일과 경계(무엇을 모르는지)를 씁니다.
  함수에는 코드로 드러나지 않는 이유가 있을 때만 한 줄 쓰고, SQL·위임·2~3줄짜리 함수에는 쓰지 않습니다.
  경위·대안은 버전 문서에 둡니다 — 같은 설명을 여러 곳에 되풀이하지 마세요.

## 로컬 우선 / 데이터 처리

- 기록 데이터는 기본적으로 사용자 기기에 저장합니다.
- 프로세스명·창 제목 등 민감한 기록을 외부 서비스(AI API 포함)로 보내는 코드를 추가할 때는 그 사실을 사용자에게 알리세요. 기본값은 "외부로 보내지 않음"입니다.

## 강제되는 규칙 (hooks — advisory 아님)

- `.env`, `secrets.*` 등 민감 파일 편집은 `.claude/settings.json`의 PreToolUse hook으로 차단됩니다. 이 파일을 수정해야 하는 경우 직접 편집을 시도하지 말고 사용자에게 알리세요.
- Edit/Write 이후 PostToolUse hook이 자동으로 포매팅을 적용합니다. 별도로 포매팅 명령을 실행할 필요는 없습니다.
- 커밋 시점에는 `.husky/pre-commit`이 lint·포매팅을 최종 검증합니다. 이 단계에서 실패하면 hook을 건너뛰지 말고 원인을 고치세요.

## 개발 환경

- **패키지 매니저**: pnpm (workspace: `apps/*`, `packages/*`). `packageManager` 필드로 버전이 고정되어 있어 corepack이 자동으로 맞는 버전을 사용합니다.
- **Lint/Format**: Biome. `pnpm lint`(검사) / `pnpm format`(수정). ESLint·Prettier는 쓰지 않습니다.
- **커밋 전 검증**: Husky `pre-commit` → `lint-staged`가 staged 파일 중 Biome이 다루는 확장자에만 Biome을 적용합니다(패턴은 `package.json` — 모든 파일을 넘기면 Windows에서 파일이 많은 커밋이 명령줄 길이 한도로 실패합니다).
- **커밋 메시지 본문**: 한글로 작성합니다.
- **Node**: LTS 24.x 기준 (`engines.node: ">=22.23.4"`, `lint-staged`의 실제 요구 버전 + 2026-10 Node 보안 릴리스 반영). Node 18은 2025-04 EOL이라 지원하지 않습니다.
- **Dockerfile + docker-compose.yml (루트)**: 디바이스 간 Node 버전을 동일하게 맞추기 위한 개발 컨테이너입니다. 앱을 빌드/배포하는 용도가 아닙니다. `docker compose run --rm dev bash`로 들어가서 씁니다. 빌드·실행 검증 완료 (Node/pnpm 버전이 호스트와 일치함을 확인함). `server` 서비스(`docker compose up server`)는 Cloudflare 쪽(Worker + 로컬 D1)을 `127.0.0.1:8790`에 띄워 동기화 에이전트를 실제 Cloudflare 없이 시험하는 용도입니다(`docs/account-and-sync.md`). recorder는 Windows 전용이라 컨테이너에서 돌지 않습니다.
  - `node_modules`는 named volume(`node_modules`)으로 분리되어 있습니다. 호스트(Windows)와 컨테이너(Linux)는 네이티브 바이너리가 다르므로(예: `@biomejs/cli-win32-x64` vs `cli-linux-x64`) **절대 호스트의 `node_modules`를 컨테이너와 공유(bind mount)하지 마세요** — 서로의 설치를 깨뜨립니다.
  - pnpm store 위치도 `npm_config_store_dir` 환경변수로 `node_modules` volume 안쪽에 고정되어 있습니다. 이게 없으면 컨테이너의 pnpm이 store를 프로젝트 루트(호스트 bind mount)에 흘려서 `.pnpm-store/`가 커밋 대상에 섞여 들어갑니다. 이 설정을 건드릴 때는 이 사실을 기억하세요.
  - Python 등 다른 스택이 들어오면 `Dockerfile`에 추가하되, 아직 쓰이지 않는 스택을 미리 넣지 마세요.
- **mise (`.mise.toml`, 루트)**: Node와 Python 버전이 고정되어 있습니다(`node = "24.22.1"`, `python = "3.14.8"`). `engines.node`/Dockerfile의 Node 버전과 반드시 같이 맞추세요.
- **Python 버전**: 3.14. 개발은 uv가 읽는 `.python-version`(`3.14`)이 기준이고, **릴리스 번들에는 `.mise.toml`의 정확한 버전(`3.14.8`)의 임베더블 파이썬이 통째로 들어갑니다**(사용자 PC에 uv·파이썬이 필요 없습니다). 올릴 때는 `.python-version`, 워크플로들의 `uv python install`, `.mise.toml`, Dockerfile을 함께 바꾸고, **`scripts/build_release.py`의 `EMBEDDED_PYTHON_SHA256`도 새 버전의 python.org 임베더블 zip 해시로 바꾸세요**(안 바꾸면 번들 빌드가 멈추고 테스트가 잡습니다).
- **테스트·검사**: `pnpm check`가 바뀐 파일에 해당하는 것만 골라 돌립니다(Biome, 바뀐 `.py`의 ruff 이름 검사(쓰지 않는 import·정의되지 않은 이름 — 규칙은 루트 `pyproject.toml`), 영향받는 파이썬 프로젝트의 pytest, 화면·서버의 타입 검사와 테스트 — 규칙은 `scripts/check.py`). 전부는 `pnpm check:all`. PR에서는 `.github/workflows/ci.yml`이 같은 스크립트로 변경분을, main에서는 전부를 돌립니다(파이썬은 Windows 러너). 파일을 직접 읽어 검사하는 테스트를 새로 만들면 `scripts/check.py`의 `CROSS_CHECKS`에도 이어 두세요 — 의존 관계로는 찾지 못합니다. 테스트는 실제 개발 폴더의 DB·lock을 건드리지 않게 임시 폴더를 쓰세요.

## 아직 정해지지 않은 것

데스크톱 앱 프레임워크는 Vite(`apps/ui`) + pywebview(`apps/desktop`)로 정했습니다
(`docs/ui.md` 참고). `apps/ui`는 조회 화면(TS, pnpm 워크스페이스
멤버)이고, `apps/desktop`은 그걸 네이티브 창으로 띄우는 셸(Python/uv)입니다 — 두 앱으로
나눈 이유는 pnpm 워크스페이스가 `apps/*` 바로 아래 `package.json`만 멤버로 잡고, Python
쪽 src-layout 관습(`src/<패키지명>`)이 Vite의 `src/`와 한 폴더에서 충돌하기 때문입니다.

집계/조회 API는 `apps/hub`(중앙 관리소)가 전담합니다(`docs/hub.md`
참고). recorder는 수집만, hub는 recorder.db를 읽기 전용으로 열어 집계 결과를 로컬 HTTP
API로 서빙하고, 빌드된 화면(`apps/ui/dist`)도 같은 주소(`http://127.0.0.1:8787/`)에서 냅니다 — 앱 창(`apps/desktop`)과 브라우저 탭이 같은 주소를 엽니다.
hub는 recorder처럼 로그인 시 자동으로 뜨는 상시 구성 요소입니다(`hub.supervisor`).
집계 쿼리 자체는 `packages/aggregation`에 재사용 가능한 형태로 분리했습니다.
hub가 화면에 답하는 JSON의 모양(과 목표·알림·보고서 설정의 입력 모양)은 `packages/hubapi`(`shapes.py`)가 원본입니다(그 밖의 요청 본문은 화면과 hub가 따로 갖고, 시험은 응답만 견줍니다) — 화면의 `apps/ui/src/api/types.ts`는 손으로 고치지 말고
`uv run python -m hubapi --write`로 다시 만들고, hub의 경로 표 줄마다 답하는 모양(`answers=`)을 적습니다(hub의 시험이 실제 응답과 견줍니다).
하루 보고서는 **지표만** 담습니다(이 PC 시간·목표량·%·연속 달성·연결별 시간 — 규칙으로 고른 문장·단계 이름은 두지 않습니다). 글로 풀어 주는 요약은 AI 요약(Phase 3)을 붙일 때 그때 패키지를 만듭니다. 보고서 작성(이 PC 기록으로 재고 `goals.db`에 한 번 남기기)은 `packages/reports`이고 notifier와 hub가 같은 함수를 씁니다(로컬 기능이라 격리 시험 대상).

중복 실행을 막는 lock과 자식 프로세스 재시작(crash-loop 포기 포함) 로직은
`packages/supervision`에 있습니다. 원래 `apps/recorder`에만 있던 걸 `apps/hub`도 똑같이
필요해져서 공통 모듈로 뺐습니다 — recorder/hub 둘 다 이 모듈을 씁니다
(`docs/hub.md` 참고).
**감시·종료·재시작·포기는 supervisor(`supervise()`) 한 곳의 책임**입니다. 떠 있지만 멈춘 자식까지 잡는 박동(`supervision.heartbeat`)도 같은 방식입니다 —
자식은 주기마다 `beat()`만 부르고, 에이전트마다 다른 주기는 supervisor가 `Heartbeat`(허용 시간)로 받아 처리합니다(알림 에이전트가 처음 쓰고, 다른 에이전트는 필요할 때 같은 방식으로
붙입니다). 감시 로직을 에이전트 쪽에 두지 마세요.

로그인(Google)과 서버 통신은 `packages/cloud`에만 있고, 서버는 `apps/server`(Cloudflare Workers + D1)입니다
(`docs/account-and-sync.md`, `docs/server.md`). **기록·집계·목표는 로그인 없이 항상 동작해야 합니다** —
recorder·aggregation·goals·chromium·supervision·desktop은 `cloud`를 import하거나 의존하지 않습니다(테스트가 검사).
예외는 hub 하나이고, hub가 `cloud`를 아는 곳은 `apps/hub/src/hub/cloud_adapter/` 폴더뿐입니다(`cloud` import는 그 폴더 `__init__.py`의 함수 안 한 곳 — 역할별 파일은 모듈을 받아서 쓰고, 서버 쪽 기능은 역할별 포트 `hub/cloud_ports.py` 뒤에 있습니다).
목표 동기화는 `packages/goalsync`(계획·적용·주기 동기화)와 별개 프로세스인 `apps/sync`(에이전트)에 있고, 둘 다 서버를 부르는 쪽이라 `cloud`처럼 로컬 기능이 import·의존하지 못합니다(`goalsync`도 같은 격리 테스트 대상). 목표와 서버의 연결 칸은 `goals.db` 스키마 3입니다(`docs/account-and-sync.md`).
서버로 나가는 값은 `docs/data-handling.md`가 기준이고, 프로세스·사이트 이름과 기록은 서버로 보내지 않습니다.
목표의 알림 규칙(`docs/goals.md`)도 규칙의 원본은 `packages/goals`(`alerts.py`)이고 이 PC의 `goals.db`에만 저장됩니다. **알림은 `apps/notifier`가 이 PC 안에서 판단하고 띄웁니다 — 서버를 부르지 않으며 `cloud`를 import하지 않습니다**(로컬 기능이라 격리 테스트 대상). 보고서 메일은 서버가 구독을 저장하고 보냅니다(`docs/server.md`) — `goals.db`의 보고서 일정은 서버 구독 전의 옛 값이라 신청 폼의 처음 값으로만 쓰고 신청하면 지웁니다.
화면(`apps/ui`)의 상태는 `docs/ui.md`의 전략을 따릅니다(진실은 hub, 브라우저 저장소 미사용, 앱 전체 상태는 `state/`).

설치와 전체 실행(자동 시작 등록·바로가기·화면 빌드·구성 요소 시작/종료)은 `apps/launcher`의 `whatever-log` 명령이 맡습니다(`docs/install-and-run.md`). 로그인 시 자동으로 띄우는 대상은 recorder·동기화 에이전트·알림 에이전트(`apps/notifier`)·hub의 **supervisor**이고, Registry Run 키 등록은 `packages/supervision/autostart.py` 한 곳에 있습니다. 사용자 배포는 릴리스 번들로 만든 설치 프로그램(setup, Inno Setup — `scripts/release/whatever-log.iss`)과 zip이고(`scripts/build_release.py --setup`, 태그 `v<VERSION>`을 푸시하면 `.github/workflows/release.yml`이 설치·제거를 시험해 GitHub Release로 올린다), 버전은 루트 `VERSION` 한 곳(SemVer)입니다. **DB·로그·lock의 경로는 앱마다 정하지 말고 `common.paths.data_path`로 정하세요** — 번들에서는 `%LOCALAPPDATA%\whatever.log`로 가고, hub·recorder·sync가 같은 DB를 열기 때문에 한 곳에서 정해야 어긋나지 않습니다. 앱 아이콘 원본은 `apps/desktop/src/desktop/assets/`(`icon.svg`, `icon-mark.svg`)이고 `icon.ico`는 `apps/desktop/tools/build_icon.py`로 만듭니다.

메모리: 쉬는 시간이 긴 **백그라운드 프로세스**(recorder·sync·notifier·hub·supervisor)는 시작할 때 `common.memory.keep_trimmed()`를 불러 안 쓰는 물리 메모리를 돌려줍니다(작업 관리자의 숫자가 크게 내려갑니다). 사용자가 보는 창 프로세스(desktop)에는 쓰지 않습니다. 앱끼리 쓰는 포트는 무거운 앱을 불러오지 않게 `common.ports`에 둡니다(desktop이 hub 모듈을 불러오지 않는다). WebView2는 `--disable-gpu`로 띄웁니다. 숫자와 작업 관리자에 이름이 `pythonw`로 보이는 이유는 `docs/install-and-run.md`.

프로세스 종료 코드와 HTTP API 에러 응답 형식처럼 앱들이 같은 뜻으로 공유해야 하는 범용
계약은 `packages/common`에만 둡니다. 특정 앱에서만 쓰는 것은 그 앱 디렉터리에서
관리합니다(`docs/architecture.md` 참고).

Python 쪽도 pnpm workspace와 같은 방식으로 uv workspace(루트 `pyproject.toml`의
`[tool.uv.workspace]`)로 묶여 있습니다 — 여러 앱이 서로를 import하면서 앱별 독립
`.venv`로는 부족해졌기 때문입니다. `uv sync`/`uv run`은 루트에서 한 번만 하면 되고,
`apps/recorder`처럼 각 앱 디렉터리 안에서 실행해도 가장 가까운 워크스페이스 루트의
공유 `.venv`를 그대로 씁니다.

**주의**: Windows 자동 시작(Registry Run 키)은 등록 시점의 `pythonw.exe` 경로를 그대로 문자열로
박아둡니다. `.venv` 위치가 바뀌면(uv workspace 전환 때처럼) 기존 등록이 조용히 깨지고, 아무 에러 없이
다음 로그인부터 recorder·에이전트가 그냥 안 뜬다 — 실제로 그 전환 때 recorder가 몇 시간 동안 안 돌았다.
`.venv` 경로가 바뀌면 `uv run whatever-log install`을 꼭 다시 실행해야 한다(등록 대상과 값 이름은
`apps/launcher`의 `components.py` 표 한 곳에 있다).
