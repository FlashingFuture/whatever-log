# 로컬 API (apps/hub)

화면이 상대하는 유일한 서버다. `127.0.0.1:8787`(`common.ports.HUB_PORT`)에서 `ThreadingHTTPServer`로 돌고, API와 함께 **빌드된 화면 파일도 낸다** —
앱 창(desktop)과 브라우저 탭이 같은 주소를 연다. 기록기처럼 로그인 시 자동으로 뜨는 상시 구성 요소이고 `hub.supervisor`가 감독한다(`whatever-log`의 구성 요소 표,
[install-and-run.md](install-and-run.md)). 쉬는 동안 작업 관리자 수치는 1~2MB, 커밋된 전용 메모리는 25MB쯤이다(`keep_trimmed`). `recorder.db`는 읽기 전용으로 연다. 서버(Cloudflare)를 부르는 곳은 `cloud_adapter/` 폴더뿐이다.

## 구조

| 파일 | 하는 일 |
| --- | --- |
| `supervisor.py` | hub를 자식으로 띄우고 죽으면 다시 띄운다(자동 시작 대상) |
| `__main__.py` | 영역 목록(`AREAS`)과 그것을 모은 핸들러(`_Handler` — 설정 기본값), 전체 경로 표(`_ROUTES` = 영역 표의 합), 공통 입구(`_dispatch`), 접근 로그, 서버 시작 |
| `routes/*.py` | 영역마다 처리 함수와 경로 표(`HandlerBase`를 물려받는 클래스와 그 `ROUTES`): `usage`(사용량·아이콘·기록된 대상), `launch`(실행·사이트 열기), `goals`(목표·달성도), `alerts`(알림 규칙·옛 메일 일정), `tasks`(할 일·연결 줄의 손 체크), `reports`(하루·구간 보고서), `account`(로그인·로그아웃·계정 삭제), `sync`(목표 동기화), `devices`(기기), `mail`(보고서 메일) — 계정 서비스를 쓰는 넷은 `cloud_base`(공통 응답·확인한 로그인 검사)를 물려받는다, `app`(새 버전·바깥 링크·브라우저에서 열기), `ui`(화면 파일) |
| `http_base.py` | 경로 표의 줄(`Route` — 메서드·경로·처리 함수·답하는 모양), 응답 도우미(`_send_json`·`_send_error`·`_send_empty`), 쓰기 요청 검사(`_check_write`), 여러 영역이 읽는 기록 DB, 허용 출처 |
| `query_params.py` | 쿼리의 구간 읽기(사용량의 start·end·edges, 서버 합계의 from·to, 할 일의 day) |
| `request_checks.py` | 요청 자체의 검사 — Host·출처(`check_write_origin`)·본문 형식(`read_json_object`·`reject_body`). 모든 영역의 쓰기가 거친다 |
| `goals_service.py` | 목표·알림 규칙·옛 메일 일정의 본문 해석과 응답 모양 |
| `tasks_service.py` | 할 일의 본문 해석(`PATCH` 본문이 어느 고치기인지)과 그날 줄 목록의 응답 모양 |
| `cloud_ports.py` | 서버 쪽 기능의 포트(역할마다 하나: `AccountPort`·`SyncPort`·`DevicePort`·`MailPort`, 묶음 `CloudPorts`)와 결과·실패의 모양. 새 역할은 포트 하나와 `CloudPorts`의 칸 하나 |
| `account_service.py` | 로그인 진행 상태와 잠금이 필요한 동작(로그인·로그아웃·계정 삭제·동기화 적용). 메일·기기는 포트를 그대로 넘긴다(`account.mail()`·`account.devices()`). 동기화는 적용(`sync_apply`)에 잠금이 있어 세 동작 모두 서비스가 맡는다 — 포트를 넘기면 잠금 없는 적용이 열린다 |
| `cloud_adapter/` | 포트의 구현: 함께 쓰는 로그인 세션(`session.py`)과 역할마다 파일 하나(`account`·`sync`·`devices`·`mail`) |
| `mail_service.py` | 보고서 메일 요청 검사 |
| `report_service.py` | 하루 보고서: 날짜 읽기, 새로 쓸 수 있는 날의 범위, 알림 설정·회고 본문, 응답 모양(지표만 — 분·%·연속 달성·연결별 분, 글로 옮기는 것은 화면) |
| `icons.py` / `site_icons.py` / `memory_cache.py` | exe 아이콘 추출(ctypes)·사이트 아이콘(브라우저 `Favicons`)과 캐시 |
| `process_launch.py` | 화면에서 바로 실행하기(프로그램 실행·연결한 사이트 열기)의 규칙과 실행 |
| `external_links.py` | 시스템 브라우저로 열 수 있는 바깥 주소의 고정 목록 |
| `ui_files.py` | 화면 파일의 규칙: 경로 → dist 안의 파일, 형식, 캐시. "브라우저에서 열기"가 여는 주소(`page_url`) |

새 API는 그 영역 파일의 `ROUTES`에 한 줄과 처리 함수를 더한다. 새 영역은 `routes/`에 파일 하나를 더하고 `__main__`의 `AREAS`에만 더한다 — 핸들러의 부모와 전체 경로 표가 그 목록에서 나온다.
경로 표의 줄마다 부르는 처리 함수가 핸들러에 있는지는 시험이 본다(`test_main.py`). 줄마다 2xx로 답하는 JSON의 모양(`answers=`, `packages/hubapi`의 `shapes`)을
꼭 적는다(본문이 없거나 JSON이 아니면 `None`) — 기본값이 없어 빠뜨릴 수 없고, hub의 모든 시험이 보낸 응답을 그 모양과 견준다(`tests/conftest.py`,
2xx가 아니면 공통 오류 모양과). 모양을 바꾸면 `uv run python -m hubapi --write`로 화면의 선언을 다시 만든다. 설정 칸은 `HandlerBase`에 타입, `__main__._Handler`에 기본값을 함께 더한다. 처리 함수는 자기가 아는 실패를 스스로 응답하고, **예상 못 한 예외는 `_dispatch`가 로그에 남기고 500**으로 답한다
(이미 응답을 보내기 시작했으면 덧붙이지 않고 연결을 닫는다).

## 엔드포인트

| 묶음 | 요청 |
| --- | --- |
| 사용량 | `GET /api/usage?start&end`(구간 전체·요약), `GET /api/processes/<이름>/usage?edges=`(칸별), `GET /api/sites?start&end&process`, `GET /api/browsers` |
| 아이콘 | `GET /api/icons/<이름>`, `GET /api/site-icons/<도메인>` |
| 기록된 대상 | `GET /api/processes`(목표에 연결할 수 있는 이름), `GET /api/tracked-sites` |
| 실행 | `GET /api/processes/launchable`, `POST /api/processes/<이름>/launch`, `POST /api/processes/<이름>/launch-visibility` |
| 목표 | `GET·POST /api/goals`, `PUT·DELETE /api/goals/<id>`, `GET /api/goals/progress?start&end`, `GET /api/goals/all-devices?from&to` |
| 할 일 | `GET /api/tasks?day=`(모든 목표와 기타), `GET /api/goals/<id>/tasks?day=`, `POST /api/tasks`, `PATCH·DELETE /api/tasks/<id>`, `POST /api/tasks/<id>/move`, `PUT /api/goals/<id>/link-checks` |
| 알림 | `GET /api/alerts`(모든 규칙·꺼진 것 포함, 에이전트가 도는지 — 목표 설정 화면), `GET /api/alerts/today`, `GET·POST /api/goals/<id>/alerts`, `PUT·DELETE /api/goals/<id>/alerts/<id>`, `GET·PUT·DELETE /api/goals/<id>/report-schedule` |
| 하루 보고서 | `GET·PUT /api/daily-report/settings`(보고서 설정 화면), `GET /api/daily-reports/<날짜>`, `PUT /api/daily-reports/<날짜>/reflection`, `GET /api/period-reports?start&end`(목표 화면 주·월) |
| 계정 | `GET /api/account`, `POST·DELETE /api/account/login`, `POST /api/account/logout`, `POST /api/account/delete` |
| 동기화 | `GET /api/sync/plan`, `POST /api/sync/apply`, `GET /api/sync/status`, `GET /api/devices`, `DELETE /api/devices/<id>` |
| 메일 | `GET·PUT·DELETE /api/mail/subscription`, `POST /api/mail/subscription/status`, `POST /api/mail/test` |
| 기타 | `GET /api/update`, `POST /api/update/check`, `POST /api/update/settings`, `POST /api/links/open`, `POST /api/app/open-in-browser` |
| 화면 파일 | `/api`로 시작하지 않는 모든 `GET`(`/`, `/assets/...`) |

- **목표·알림 규칙 수정(`PUT`)은 읽은 판(`base_revision`, 응답의 `revision`)을 함께 보낸다.** 없거나 1 이상의 정수가 아니면 400, 지금 판과 다르면(그사이 다른 창·탭·동기화가 고침)
  409 `conflict`이고 아무것도 바꾸지 않는다(`docs/goals.md` "동시에 고치기"). 만들기(`POST`)에는 싣지 않는다.

- **목표의 연결별 하루 분**(`link_minutes`)은 목표 만들기·수정 본문의 선택 칸이다. 수정에서 보내지 않으면 지금 값을 그대로 둔다(하루 분을 모르는 화면이 지우지 않게). `null`은 400이다(그대로 두려면 칸을 뺀다).

- **할 일**(`routes/tasks.py`): 그날 줄 목록은 `goals.day_items`로 만들고, 연결 줄의 시간은 그날 0시~24시(오늘이면 지금까지)의 이 PC 기록으로 잰다 — 아직 오지 않은 날이나
  연결이 없으면 기록 DB를 열지 않는다. `GET /api/tasks`의 목표는 그날 적용되거나 그날 할 일이 있는 지금 목표들이고, 기타는 늘 있다.
  `PATCH /api/tasks/<id>`의 본문은 `{title, base_revision}`·`{done}`·`{goal_id}` 중 하나다(섞으면 400). 제목은 읽은 판이 다르면 409, 완료·연결 줄 체크는 켜고 끄기라 판이 없다.
  옮기기는 옮겨 간 새 할 일을 201로 답한다. 없는 할 일·목표는 404, 입력 오류(날 범위·30개·옮긴 줄 고치기·하루 분을 정한 연결 체크)는 칸별 400이다.
  할 일의 "오늘"은 연결 줄을 재는 시계(`local_now`)와 같은 시계로 정한다.

- **`GET /api/daily-reports/<날짜>`는 없으면 작성한다**(지난 60일 ~ 어제, 오늘 00:05 뒤 — `packages/reports`, 알림 에이전트와 먼저 쓴 쪽이 남는다). 그래서 GET이지만
  `goals.db`에 쓸 수 있다 — 다른 페이지가 `<img>`로 불러도 응답은 읽지 못하고, 쓰는 것은 그 사용자가 열었을 때와 같은 보고서다. 상태는 `ready`·`none`(들어갈 목표가
  없음)·`not_ready`(00:05 전)·`out_of_range`(범위 밖 — 이미 쓴 보고서는 범위와 상관없이 보인다)로 200에 싣고, 날짜가 틀리면 400, 기록 DB를 못 읽으면 503.

- **`GET /api/period-reports?start&end`**(31일까지)는 그 구간의 하루 보고서를 목표마다 더한다(`reports.period_report`). 없는 날은 위처럼 작성하므로 이것도 쓸 수 있는 GET이다(한 번에 31일까지 — 다른 프로그램이 이 주소를 부를 수 있게 하면 다시 본다).
  오늘과 그 뒤는 세지 않고, 00:05 전이면 어제를 빼고 `waiting`을 싣는다. 틀린 구간은 400, 기록 DB를 못 읽으면 503.

## 화면 파일 (`routes/ui.py`, `ui_files.py`)

- `apps/ui/dist`(번들에서도 같은 자리)의 파일만 낸다. `/`는 `index.html`. dist 밖을 가리키는 경로(`..`·백슬래시·절대 경로)와 없는 파일은 404,
  화면이 빌드되지 않아 `index.html`이 없으면 `/`는 503.
- 캐시: 이름에 해시가 붙은 `/assets/`만 1년(`immutable`), 나머지(`index.html` 등)는 `no-cache` — 업데이트 뒤 브라우저가 옛 화면을 들고 있지 않게.
- 형식은 확장자 표로 직접 정한다(파이썬 `mimetypes`는 Windows 레지스트리에 따라 `.js`를 `text/plain`으로 줘 모듈 스크립트가 거부된다).
- 프레임 금지(`X-Frame-Options: DENY`, `frame-ancestors 'none'`)와 `nosniff`. CORS 헤더는 붙이지 않는다.
- 응답의 `Server` 헤더는 `whatever-log-hub`(`common.ports.HUB_SERVER_NAME`)다. 창이 8787에서 답한 것이 hub인지 다른 프로그램인지 이것으로 안다.
- **브라우저에서 열기**(`POST /api/app/open-in-browser {"route"}`): 앱 창의 지금 화면 주소(`#/...`, 주소에 쓸 수 있는 글자만 — 길이는 가장 긴 프로세스 이름의 상세 주소까지)를 받아
  `http://127.0.0.1:<포트>/<route>`를 기본 브라우저로 연다. 다른 주소는 열지 않는다. 열면 204, 모양이 틀리면 400, 브라우저가 안 열리면 503.
- 8787을 다른 프로그램이 쓰고 있으면 hub는 바인딩에 실패해 로그를 남기고 끝난다(supervisor가 몇 번 다시 해 본다). 창은 그 사실을 창 안에 알린다(desktop).

각 묶음의 규칙은 [goals.md](goals.md), [account-and-sync.md](account-and-sync.md), [install-and-run.md](install-and-run.md)(업데이트)에 있다.

## 보호 규칙

- **Host가 로컬이 아니면 403**(모든 요청, DNS 리바인딩 방어).
- **허용된 Origin은 정확히 일치할 때만**: hub 자신의 주소(`http://127.0.0.1:<포트>`, `http://localhost:<포트>` — `hub_origins`)와 개발용
  Vite dev server 5173(`--allowed-origin`으로 바꿀 수 있다 — 릴리스 번들에서는 기본으로 넣지 않는다: hub가 늘 떠 있어 같은 PC의 다른 개발 서버가 그 주소를 쓸 수 있다). CORS 응답·preflight·쓰기 검사·아이콘 Referer 검사가 모두 같은 목록을 쓴다.
  다른 웹 페이지와 다른 로컬 웹 서버의 페이지는 읽지도 쓰지도 못한다(`test_web_view.py`가 고정한다).
- **쓰기**(POST·PUT·DELETE): Origin이 허용 목록과 정확히 같아야 한다. 본문이 있는 요청은 `application/json`·32KB 이하·모르는 칸 없음, 본문이 없는
  요청(DELETE, 로그아웃·취소, 실행)은 본문이 있으면 400.
- **아이콘은 UI 페이지에서 온 요청만**(Referer) 답한다. 아니면 기록 여부와 무관하게 같은 404 — `<img>`로 기록된 프로세스·사이트를 떠보지 못하게.
- 경로·스택은 응답에 싣지 않는다. 요청 로그에는 메서드·경로·상태만 남기고 쿼리(이메일·세션 키)와 본문은 남기지 않는다.
- 본문을 읽기 전에 거절한 요청도 응답을 받게, 본문이 있던 요청은 응답 뒤에 남은 본문을 1초·1MB 한도 안에서 받아 버리고 닫는다(Windows는 읽지 않은
  데이터가 남은 소켓을 닫을 때 연결을 강제로 끊는다).
- 요청 소켓은 15초 제한 시간이 있다.

## 화면에서 바로 실행하기 (`process_launch.py`)

- 화면은 **이름만** 보낸다. recorder가 기록한 그 이름의 exe만, 인자 없이 `os.startfile`(탐색기에서 연 것과 같다, UAC는 Windows가 묻는다)로 띄운다.
- 실행하지 않는 것: 지금 없는 파일, `.exe`가 아닌 것, whatever.log 자신과 파이썬, 그리고 임시 폴더·Windows 폴더(`%SystemRoot%`)·
  스토어 앱 폴더(`Program Files\WindowsApps`) 아래의 파일.
- `POST .../launch`는 본문 없음, 성공 204 · 실행할 수 없음 404 · 띄우지 못함 503.
- hub가 띄워도 새 창이 앞으로 온다(실제 창에서 확인). 이미 떠 있는 앱은 앱에 따라 새 창이 하나 더 열린다.
- **실행 목록에서 숨기기**: 폴더 규칙으로 가릴 수 없는 보조 프로그램은 사용자가 숨긴다(`launch-visibility {"hidden": bool}`, 본문 필수, 204). 숨긴 이름은 데이터 폴더의
  `launch-hidden.json`에 대소문자 무시로 두고(이 PC에만, 최대 500개), `launchable`은 `{processes: 보이는 것, hidden: 숨긴 것}`을 준다. **실행 단추만 숨긴다** —
  실행 규칙은 그대로라 실행 요청은 받고, 기록·집계·목표 연결에는 영향이 없다. 파일이 깨졌으면 숨긴 것이 없는 것으로 본다.
- **연결한 사이트 열기**(`POST /api/sites/open {"browser", "domain"}`, 본문 필수): 화면은 브라우저 이름과 도메인만 보내고, hub는 **어느 목표에든 연결한** (브라우저, 도메인)이고
  그 브라우저가 위 실행 규칙을 통과할 때만 기록된 exe에 `https://<도메인>/` 하나를 인자로 넘겨 띄운다(주소는 늘 `https://`로 시작해 명령줄 옵션으로 읽히지 않는다. IPv6 주소는 `https://[::1]/`처럼 대괄호로 감싼다).
  성공 204 · 칸이 틀림 400 · 연결하지 않은 사이트·띄울 수 없는 브라우저 404 · 띄우지 못함 503. 로그에 도메인을 남기지 않는다.

## 캐시

- 프로세스 아이콘: 브라우저(`ETag` = sha256(경로|수정 시각|크기), 하루) → 메모리 LRU 256 → 디스크(`icon-cache/`). 실패는 5분 동안 "없음"으로 기억한다.
- 사이트 아이콘: 메모리에만 10분. 서로 다른 도메인의 동시 복사는 2개로 제한한다.
- 다른 기기 합계(`/api/goals/all-devices`): 로그인 세션 + 구간을 키로 1분.

## 주요 이슈

- 아이콘 디스크 캐시는 정리하지 않는다(파일당 수 KB).
- 스토어 앱(메모장·터미널)은 실행할 수 없다(앱 식별자로 여는 방식은 없다).
