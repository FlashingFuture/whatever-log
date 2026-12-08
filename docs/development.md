# 개발 환경과 검사

## 준비

- **Python 3.14**(uv가 `.python-version`을 읽는다) — 루트에서 `uv sync` 한 번. 루트 `pyproject.toml`의 uv workspace가 `apps/*`·`packages/*`의 파이썬 프로젝트를
  하나의 `.venv`로 묶는다. 워크스페이스 멤버는 편집 가능 설치라, 멤버의 `pyproject.toml`이 바뀌면 다음 `uv run`이 그 멤버를 다시 빌드한다(정상).
- **Node 24 LTS + pnpm**(`packageManager`로 고정, `corepack enable`) — `pnpm install`. pnpm workspace는 `apps/ui`·`apps/server`.
- **mise**(`.mise.toml`)가 Node·Python의 정확한 버전을 고정한다. Node 버전은 `engines.node`·Dockerfile과, Python 버전은 `.python-version`·워크플로·Dockerfile·
  `scripts/build_release.py`의 임베더블 해시와 함께 바꾼다.
- **Docker**: `docker compose run --rm dev bash`(디바이스 간 같은 Node), `docker compose up server`(로컬 서버, [server.md](server.md)). `node_modules`는 named volume이라
  호스트와 공유하지 않는다.
- 저장소에서 바로 쓰기: `uv run whatever-log install`(데이터는 앱 폴더 안에 쌓인다).

## 검사

| 명령 | 하는 일 |
| --- | --- |
| `pnpm check` | 바뀐 파일에 해당하는 것만: Biome, 영향받는 파이썬 프로젝트의 pytest(의존하는 프로젝트까지), 화면·서버의 타입 검사·시험 (`scripts/check.py`) |
| `pnpm check:all` | 전부 |
| `pnpm lint` / `pnpm format` | Biome 검사 / 고치기(ESLint·Prettier는 쓰지 않는다) |

- 파일을 직접 읽거나 다른 프로젝트를 import해 검사하는 시험은 `scripts/check.py`의 `CROSS_CHECKS`에 잇는다(의존 관계로는 찾지 못한다).
- 시험은 실제 개발 폴더의 DB·lock을 건드리지 않게 임시 폴더를 쓴다.
- 화면의 시험은 둘이다: Node 내장 러너(`pnpm --filter ui test` — 순수 로직과 층 규칙)와 **화면 시험**(`pnpm --filter ui e2e` — 빌드한 화면을 Chromium으로, hub는 가짜,
  [ui.md](ui.md) "화면 시험"). 화면 시험은 빌드 뒤에 돌고(`pnpm check`가 순서대로 부른다), 처음 한 번 브라우저를 받아야 한다:
  `pnpm --filter ui exec playwright install chromium`. CI의 Node 작업은 매번 받는다.

## CI와 커밋

- PR: `.github/workflows/ci.yml`이 같은 스크립트로 변경분을(파이썬은 Windows 러너), main은 전부를 돌린다. 서버는 `deploy-server`, 앱 출시는 `release`.
- 커밋 전 Husky `pre-commit` → `lint-staged`가 staged 파일 중 **Biome이 다루는 확장자**(`package.json`의 `lint-staged` 패턴: js·ts 계열, json, css, html, svg)에만
  Biome을 적용한다. 다른 파일까지 넘기면 Windows에서 파일이 많은 커밋이 명령줄 길이 한도로 실패한다. Biome이 새 형식을 다루게 되면 패턴에도 더한다.
  실패하면 hook을 건너뛰지 않고 고친다.
- 커밋 메시지는 Conventional Commits, 본문은 한국어([CONTRIBUTING.md](../CONTRIBUTING.md)). 구조·규칙을 바꾸면 같은 PR에서 최상위 문서를 고친다([README.md](README.md)).

## 주요 이슈

- 화면 시험이 Chromium을 받느라 CI의 Node 작업이 1분쯤 길어진다(화면이 바뀌지 않은 PR에서도 받는다).
