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
| `pnpm check` | 바뀐 파일에 해당하는 것만: Biome, 바뀐 `.py`의 ruff 이름 검사(`F`), 영향받는 파이썬 프로젝트의 pytest(의존하는 프로젝트까지), 화면·서버의 타입 검사·시험 (`scripts/check.py`) |
| `pnpm check:all` | 전부 |
| `pnpm lint` / `pnpm format` | Biome 검사 / 고치기(ESLint·Prettier는 쓰지 않는다) |

- 파일을 직접 읽거나 다른 프로젝트를 import해 검사하는 시험은 `scripts/check.py`의 `CROSS_CHECKS`에 잇는다(의존 관계로는 찾지 못한다).
- 시험은 실제 개발 폴더의 DB·lock을 건드리지 않게 임시 폴더를 쓴다.

### 시험 돌리기

평소에는 `pnpm check` 하나면 된다(바뀐 것에 해당하는 것만 고른다). 무엇이 돌지 미리 보려면 `uv run python scripts/check.py --dry-run`,
한쪽만 돌리려면 `--only python` / `--only node`. 하나만 따로 돌릴 때는 아래처럼 한다(모두 저장소 루트에서).

| 무엇 | 명령 | 비고 |
| --- | --- | --- |
| 파이썬 전부 / 한 프로젝트 / 한 시험 | `uv run pytest` / `uv run pytest apps/hub` / `uv run pytest apps/hub/tests/test_main.py -k 이름` | Windows에서 돈다(레지스트리·창 API를 쓰는 시험) |
| 화면 — 순수 로직·층 규칙 | `pnpm --filter ui test` | Node 내장 러너, DOM 없음 |
| 화면 — 타입 검사·빌드 | `pnpm --filter ui build` | 화면 시험 전에 필요하다 |
| **화면 시험**(실제 브라우저) | `pnpm --filter ui build` → `pnpm --filter ui e2e` | 빌드한 화면을 Chromium으로, hub는 가짜([ui.md](ui.md) "화면 시험") |
| 화면 시험 하나만 | `pnpm --filter ui e2e -g "포커스"` | `-g`는 시험 이름의 일부 |
| 화면 시험을 눈으로 보며 | `pnpm --filter ui e2e --headed` 또는 `--ui` | `--ui`는 단계별로 되감아 볼 수 있는 창 |
| 서버 | `pnpm --filter server typecheck` / `pnpm --filter server test` | |

- **화면 시험은 처음 한 번 브라우저를 받는다**: `pnpm --filter ui exec playwright install chromium`(사용자 폴더의 Playwright 캐시). CI의 Node 작업은 매번 받는다.
- 화면 시험의 결과는 `apps/ui/test-results/`에 남는다(git 제외): 상태별 스크린샷 `screens/`, 실패한 시험의 기록(trace). 실패 기록은
  `pnpm --filter ui exec playwright show-trace <trace.zip 경로>`로 연다. CI에서는 실행 결과의 `ui-e2e` 묶음으로 받는다.
- 화면 시험은 `vite preview`(4173 포트)를 띄워 쓴다. 이미 떠 있으면 그것을 쓴다(CI 밖에서).
- **언제 전부 도나**: `pnpm check`는 바뀐 파일로 고르지만, 루트 설정이 바뀌면 그쪽 전체를 돈다 — `pyproject.toml`·`uv.lock`·`.python-version`이면 파이썬 전부,
  루트 `package.json`·`pnpm-lock.yaml`·`pnpm-workspace.yaml`·`biome.json`이면 화면·서버 전부, `.github/workflows/ci.yml`이면 둘 다(`scripts/check.py`의
  `PYTHON_EVERYTHING`·`NODE_EVERYTHING`). 의존성을 더하거나 CI를 고친 PR은 그래서 오래 걸린다.

### 실제 서버를 상대로 한 통합 시험 (평소에는 건너뛴다)

`apps/sync/tests/test_e2e_server.py`(13개)는 동기화 클라이언트(`cloud.ServerApi`, `goalsync`, 에이전트)를 진짜 Worker·D1에 대 보는 유일한 시험이다. 서버와 시험용 토큰이
있을 때만 돌고, 없으면 **skipped 13**으로 나온다(`pnpm check`·CI 모두 — 정상이다). 서버·동기화 쪽을 고쳤을 때 직접 돌린다.

토큰은 **그 서버가 쓰는 로컬 D1에** 넣어야 한다(`apps/server/scripts/dev-token.mjs`는 실행한 곳의 `apps/server/.wrangler`에 쓴다). Docker 서버는 D1을
컨테이너의 볼륨(`server_state`)에 두므로 컨테이너 안에서 만든다.

```
# Docker로 띄울 때
docker compose up server
TOKEN=$(docker compose exec -T server node scripts/dev-token.mjs e2e@example.com)

# 호스트에서 띄울 때(apps/server에서, 처음 한 번 로컬 D1에 마이그레이션)
corepack pnpm exec wrangler d1 migrations apply DB --local
corepack pnpm exec wrangler dev --port 8790                # 다른 터미널에서 계속 띄워 둔다
TOKEN=$(node scripts/dev-token.mjs e2e@example.com)

# 시험(저장소 루트에서)
WHATEVER_LOG_E2E_SERVER=http://127.0.0.1:8790 WHATEVER_LOG_E2E_TOKEN=$TOKEN uv run pytest apps/sync/tests/test_e2e_server.py
```

- 그중 두 개는 토큰이 하나 더 필요하다: `WHATEVER_LOG_E2E_TOKEN_OTHER`(다른 사용자의 토큰 — 남의 목표에 닿지 못하는지), `WHATEVER_LOG_E2E_TOKEN_DISPOSABLE`(계정 삭제를
  시험할 버릴 사용자의 토큰). 같은 스크립트로 다른 이메일의 토큰을 만든다.
- 시험이 만든 목표는 끝에 지운다(로컬 서버에서 돌린다 — 운영 서버에 대지 않는다).

## CI와 커밋

- PR: `.github/workflows/ci.yml`이 같은 스크립트로 변경분을(파이썬은 Windows 러너), main은 전부를 돌린다. 서버는 `deploy-server`, 앱 출시는 `release`.
- 커밋 전 Husky `pre-commit` → `lint-staged`가 staged 파일 중 **Biome이 다루는 확장자**(`package.json`의 `lint-staged` 패턴: js·ts 계열, json, css, html, svg)에만
  Biome을 적용한다. 다른 파일까지 넘기면 Windows에서 파일이 많은 커밋이 명령줄 길이 한도로 실패한다. Biome이 새 형식을 다루게 되면 패턴에도 더한다.
  실패하면 hook을 건너뛰지 않고 고친다.
- 커밋 메시지는 Conventional Commits, 본문은 한국어([CONTRIBUTING.md](../CONTRIBUTING.md)). 구조·규칙을 바꾸면 같은 PR에서 최상위 문서를 고친다([README.md](README.md)).

## 주요 이슈

- 화면 시험이 Chromium을 받느라 CI의 Node 작업이 1분쯤 길어진다(화면이 바뀌지 않은 PR에서도 받는다).
