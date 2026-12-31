# 전체 구조

PC(Windows)에서 활성 창·프로세스·사이트를 기록하고, 목표와 비교해 보여 주는 앱이다. 기록·집계·목표·알림은 **이 PC 안에서 로그인 없이** 돌고,
로그인하면 목표와 날짜별 달성 분만 서버(Cloudflare)와 맞춘다.

## 구성

| 위치 | 하는 일 | 문서 |
| --- | --- | --- |
| `apps/recorder` | 15초마다 활성 창·창 목록·입력 여부·사이트를 `recorder.db`에 쓴다 | [recorder.md](recorder.md) |
| `apps/hub` | 로컬 HTTP API(127.0.0.1:8787): 집계·목표·계정·동기화·알림 상태·실행을 화면에 주고, 빌드된 화면 파일도 낸다(상시 구성 요소) | [hub.md](hub.md) |
| `apps/ui` | 화면(Vite + TypeScript, 프레임워크 없음) | [ui.md](ui.md) |
| `apps/desktop` | hub가 내는 화면을 네이티브 창(pywebview)으로 연다(창 하나·아이콘) | [install-and-run.md](install-and-run.md) |
| `apps/notifier` | 알림 규칙을 1분마다 확인해 Windows 알림을 띄우고, 정한 시각에 어제 보고서를 작성해 "준비됐다" 알림을 띄운다 | [goals.md](goals.md) |
| `apps/sync` | 로그인한 사용자의 목표·달성 분을 5분마다 서버와 맞춘다 | [account-and-sync.md](account-and-sync.md) |
| `apps/launcher` | `whatever-log` 명령: 설치·시작·종료·상태·데이터 가져오기 | [install-and-run.md](install-and-run.md) |
| `apps/server` | 서버(Cloudflare Workers + D1): 로그인, 목표 동기화, 보고서 메일 | [server.md](server.md) |
| `packages/aggregation` | 기록을 구간·칸별로 집계하는 쿼리(순수 함수) | [recorder.md](recorder.md) |
| `packages/goals` | 목표·연결·스냅샷·달성률·알림 규칙의 **유일한 원본**과 `goals.db` | [goals.md](goals.md) |
| `packages/goalsync` | 로컬 목표와 서버의 계획·적용·주기 동기화 | [account-and-sync.md](account-and-sync.md) |
| `packages/cloud` | 로그인과 서버 API 클라이언트 — 서버로 가는 유일한 통로 | [account-and-sync.md](account-and-sync.md) |
| `packages/chromium` | Chromium 계열 브라우저 표, 프로필·방문 기록 읽기 | [recorder.md](recorder.md) |
| `packages/supervision` | 중복 실행 lock, 자식 감독(재시작·포기·박동), 자동 시작 등록, 로그 설정 | [install-and-run.md](install-and-run.md) |
| `packages/common` | 앱들이 공유하는 범용 계약: 종료 코드, API 에러 형식, 데이터 경로, 포트, `whatever-log://` 주소(`app_links`), 메모리, 업데이트 확인 | 이 문서 |
| `packages/hubapi` | hub가 화면에 답하는 JSON(응답·오류 본문)의 **모양 원본**과, 화면이 보내는 요청 중 목표·알림·보고서 설정의 입력 모양. 화면의 TS 선언(`apps/ui/src/api/types.ts`)을 여기서 만들고, hub의 시험이 실제 응답을 이 모양과 견준다. 요청 본문은 견주지 않는다 — 나머지 요청(실행·사이트 열기 등)은 화면이 그 자리에서 만들고 hub가 따로 검사한다 | [hub.md](hub.md) |
| `packages/reports` | 하루 보고서 작성: 들어갈 목표 → 이 PC의 시간·연속 달성 → `goals.db`에 한 번(지표만, 문장 없음). notifier와 hub가 같은 함수를 쓴다 | [goals.md](goals.md) |

## 프로세스

```mermaid
flowchart TD
  Run["로그인 때 자동 시작(Run 키)"] --> RS[recorder.supervisor] --> R[recorder]
  Run --> SS[sync_agent.supervisor] --> S[sync_agent]
  Run --> NS[notifier.supervisor] --> N[notifier]
  Run --> HS[hub.supervisor] --> H[hub]
  Menu["시작 메뉴 → whatever-log start"] -->|꺼져 있으면 띄움| RS & SS & NS & HS
  Menu --> D["desktop(창)"] -->|화면을 연다 127.0.0.1:8787| H
  B["브라우저 탭"] -->|같은 주소| H
```

- 백그라운드 프로그램은 모두 **supervisor 아래에서** 돈다. 감시·종료·재시작·포기(크래시 루프)는 `supervision.supervise()` 한 곳의 책임이다.
- hub는 화면(앱 창·브라우저 탭)이 여는 고정 주소에서 늘 응답해야 해서 다른 구성 요소처럼 로그인 때 뜬다. 창을 닫아도 hub는 그대로 돈다(`whatever-log stop`이 끈다).

## 데이터

| 파일 | 쓰는 쪽 | 읽는 쪽 |
| --- | --- | --- |
| `recorder.db` | recorder | hub·notifier·goalsync(모두 읽기 전용) |
| `goals.db` | hub, sync 에이전트, notifier(알린 기록·하루 보고서) | 같은 셋 — WAL, 쓰기는 `BEGIN IMMEDIATE` |
| `sync.db` | sync 에이전트 | hub(이 PC의 기기 ID만, 읽기 전용) |

- 경로는 `common.paths`가 정한다(`recorder_db_path`·`goals_db_path`·`sync_db_path`·`data_path`). 개발 모양은 각 앱 폴더, 릴리스 번들은 `%LOCALAPPDATA%\whatever.log`.
- 서버로 나가는 값은 [data-handling.md](data-handling.md)가 기준이다. 프로세스·사이트 이름과 기록은 서버로 가지 않는다.

## 의존 규칙

- **로컬 기능은 서버 쪽을 모른다**: recorder·aggregation·goals·chromium·supervision·desktop·notifier·reports는 `cloud`·`goalsync`를 import·의존하지 않는다
  (`packages/cloud/tests/test_isolation.py`). hub만 예외이고 `apps/hub/src/hub/cloud_adapter/` 폴더에서만 쓴다(`cloud` import는 그 폴더의 `__init__.py` 함수 안 한 곳, 역할별 파일은 모듈을 받아서 쓴다).
- 앱끼리 엔트리포인트를 import하지 않는다. 함께 쓰는 값은 `common`(경로 `paths`, 포트 `ports`)에 둔다 — 가벼운 값 하나 때문에 무거운 앱이 딸려 오지 않게.
- 범용 계약만 `common`에 두고, 한 앱에서만 쓰는 것은 그 앱에 둔다.
- 화면은 hub만 상대한다(서버·DB를 모른다). 화면 안의 층 규칙은 [ui.md](ui.md).

## 공통 계약 (`packages/common`)

- **종료 코드**: `EXIT_ARGUMENT_ERROR = 2`, `EXIT_ALREADY_RUNNING = 3`. 앱 고유 코드는 4 이상. supervisor는 `supervision.standard_exit_classifier`로
  정상 종료(0)·인자 오류·이미 실행 중을 "재시작해도 소용없음"으로 보고, 그 밖은 크래시로 보고 다시 띄운다.
- **API 에러 형식**: `{"error": {"code", "message", "fields?"}}`. `code`는 `invalid_request`·`not_found`·`forbidden`·`conflict`(읽은 뒤 다른 곳이 먼저 바꿈 — 다시 읽고 다시 한다)·`unavailable`·`internal`,
  `message`는 화면이 **그대로 보이는 문장**이다 — 내부 경로·스택을 싣지 않고, 한국어 해요체로 쓴다("…하지 못했어요. 잠시 뒤 다시 시도해 주세요.").
  "not found" 같은 영어 사유를 보내지 않는다. 화면에 그대로 닿는 곳(hub, 목표·동기화·보고서 패키지의 검사 문장, cloud, 서버 — hub가 서버의 사유를
  옮겨 보인다)과 창(desktop)·알림(notifier)·설치 명령(launcher)의 문장이 모두 같은 말투이고, `scripts/tests/test_user_text.py`가 합니다체 끝맺음과
  hub의 영어 사유를 막는다(로그·주석·개발용 명령줄은 보지 않는다). 사용자에게는 hub를 **"화면 서버"**라 부른다 — 로그 파일 이름(hub.log)과 함께 쓸 때만
  "화면 서버(hub)"로 소개한다.
  오류 본문의 모양도 `hubapi.shapes.ApiErrorBody`에 있다(hub의 시험이 2xx가 아닌 응답을 이 모양과 견준다). TS 쪽은 `apps/ui/src/api/client.ts`.

## 오류 처리 원칙

1. 조용히 삼키지 않는다 — 잡았으면 로그나 화면 중 하나에는 남긴다(창 없는 프로세스는 파일 로그가 유일한 기록이다).
2. 재시도해도 안 풀리는 실패는 전용 예외·전용 종료 코드로 구분한다. 나머지는 크래시로 보고 재시작하되 루프는 포기한다.
3. 죽는 쪽은 원인을 로그에 남기고 다시 던진다(삼키면 supervisor가 정상 종료로 오인한다).
4. 백그라운드 갱신의 실패는 조용히 넘기고, 사용자가 일으킨 동작의 실패는 화면에 알린다.
5. 밖에 주는 오류에는 내부 정보를 싣지 않는다. 입력 검증은 한 곳에서 한 종류의 예외로 던지고 경계에서 한 번만 변환한다.

## 주요 이슈

- 화면 시험의 가짜 hub(`apps/ui/e2e/fakeHub.ts`)는 응답을 손으로 만들고 타입 검사를 받지 않아, 응답 모양이 바뀌어도 따라오는지 시험이 잡지 않는다.
- Windows 전용이다(recorder·알림·자동 시작·아이콘이 Win32에 기댄다). 다른 기기 구상은 [versions/later/mobile-extension.md](versions/later/mobile-extension.md).
