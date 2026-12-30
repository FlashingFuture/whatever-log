# 설치·실행·감독·배포 (apps/launcher, apps/desktop, packages/supervision)

## `whatever-log` 명령 (`apps/launcher`)

| 명령 | 하는 일 |
| --- | --- |
| `install` | 화면 빌드(없을 때만) → 기록기·동기화·알림·화면 서버(hub) supervisor를 로그인 시 자동 시작에 등록 → `whatever-log://` 주소 등록(알림을 누르면 열기) → 시작 메뉴 바로가기 → 지금 시작. 여러 번 해도 같다 |
| `start` | 꺼져 있는 구성 요소를 띄우고 창을 연다(시작 메뉴 바로가기가 하는 일) |
| `stop` / `status` | 끈다(supervisor 먼저 — hub도 꺼지니 열린 창은 다시 켤 때까지 내용을 불러오지 못한다. `--with-window`면 창도) / 무엇이 떠 있고 등록됐는지, 알림 에이전트의 마지막 박동 |
| `open <주소>` | `whatever-log://goal/<id>`·`whatever-log://report/<날짜>`(알림을 누르면 Windows가 넘긴다)를 연다: **창만** 그 화면으로 연다(모르는 주소는 홈). 창이 여는 hub만 켜고(기록하지 않는다) 나머지 백그라운드 구성 요소는 켜지 않는다 — 이 주소는 웹 페이지의 링크로도 열려서, 켜면 사용자가 멈춰 둔 기록을 밖에서 다시 켤 수 있다 |
| `uninstall` | 끄고(백그라운드 구성 요소와 창) 아래 "설치 폴더 밖에 남기는 것"의 등록을 지운다(자동 시작·주소는 이 설치본의 것만). **데이터는 지우지 않는다**. `--remove-data`면 데이터 폴더와 로그인 정보까지 지운다(로그인은 `-m cloud logout`을 실행해 지운다 — launcher는 `cloud`를 import하지 않는다). 설치 폴더 자체는 지우지 않는다 |
| `import-data --from <폴더>` | 개발 폴더의 DB를 SQLite backup API로 데이터 폴더에 복사(번들로 옮길 때) |
| `update --check` | 새 버전 확인 |

- 명령의 자리: `install`·`start`·`stop`·`open`은 `launcher/commands.py`, `uninstall`은 `removal.py`, `status`는 `status.py`.
- 구성 요소 표(`launcher/components.py`)가 이름·supervisor 모듈·**자동 시작 값 이름**(`WhateverLogRecorder`·`WhateverLogSync`·`WhateverLogNotifier`·`WhateverLogHub`)의 유일한 자리다.
- 프로세스는 "이 가상환경의 파이썬이 `-m <모듈>`을 실행 중인 것"으로만 알아본다(다른 폴더의 설치본은 건드리지 않는다). 예외: `install`은 자동 시작 등록이
  가리키던 이전 설치본의 구성 요소를 끄고 넘겨받는다. 끄지 못한 것이 있으면(이전 창·hub 포함) 그 폴더를 가리키는 등록을 그대로 두고 이 폴더의 프로그램도 띄우지 않는다 —
  그래야 끝낸 뒤 `install`을 다시 하면 다시 찾아 끄고, 두 버전이 같은 DB를 함께 쓰지 않는다(새 버전이 스키마를 올리면 남은 이전 버전이 그 DB를 열지 못한다).
- 시작 전에 중복 실행 lock을 다른 설치본이 잡고 있으면 띄우지 않고 그 폴더에서 `stop`하라고 알린다.

## 설치 폴더 밖에 남기는 것

앱이 설치 폴더 밖에 만드는 것은 아래가 전부다. 새로 더하면 이 표와 `uninstall`을 같은 변경에서 고친다.

| 흔적 | 만드는 곳 | `uninstall` | `--remove-data` |
| --- | --- | --- | --- |
| 자동 시작 Run 키 4개(`HKCU\...\Run`의 `WhateverLog*`) | `install` | 지움(이 설치본의 것만) | 지움 |
| `whatever-log://` 주소(`HKCU\Software\Classes\whatever-log`) | `install` | 지움(이 설치본의 것만) | 지움 |
| 알림 앱 이름(`HKCU\Software\Classes\AppUserModelId\whatever.log`) | 알림을 처음 띄울 때(notifier) | 지움(다른 설치본은 다음 알림 때 다시 등록) | 지움 |
| 시작 메뉴·바탕화면 바로가기 | `install` | 지움(이 설치본의 것만) | 지움 |
| 데이터 폴더(`%LOCALAPPDATA%\whatever.log` — DB·로그·lock·설정) | 각 구성 요소 | 남김 | 지움(표준 이름의 폴더이고, 이 설치본의 프로세스를 다 껐고, 폴더 안의 lock을 아무도 잡고 있지 않을 때만 — 같은 폴더를 쓰는 다른 설치본이 떠 있으면 지우지 않고 그 설치본을 끄지도 않는다. 개발 모양은 지우지 않는다) |
| 로그인 토큰(Windows 자격 증명 관리자, 서비스 `whatever.log`) | 로그인 | 남김 | 지움(서버 토큰 폐기 시도) |
| 서버의 계정·목표·메일 구독 | 동기화 | 남김 | 남김 — 앱 메뉴(☰)의 계정에서 계정 삭제 |

창(WebView2)은 pywebview의 private 모드(기본값)라 사용자 폴더에 캐시·쿠키를 남기지 않는다(임시 폴더를 쓴다). `storage_path`를 주거나 private 모드를 끄면 이 표에 더한다.

## 감독 (`packages/supervision`)

- `supervise()`: 자식을 띄우고 비정상 종료면 5초 뒤 다시 띄운다. 60초도 못 버티고 5번 연속 죽으면 포기한다. `stop_event`로 멈추면 `terminate()` 후 5초 안에 안 죽으면 `kill()`.
- 종료 코드 분류는 `standard_exit_classifier`(정상·인자 오류·이미 실행 중은 재시작하지 않는다).
- **박동**(`heartbeat`): 떠 있지만 멈춘 자식을 잡는다. 자식은 `beat()`만 부르고 허용 시간(`Heartbeat`)은 supervisor가 받는다(지금은 알림 에이전트만 쓴다).
  절전에서 깨어난 직후는 허용 시간을 다시 센다.
- 중복 실행 lock(`filelock`), 회전 로그(1MB × 3, 프로세스마다 파일 따로), Registry Run 키 등록(`autostart.py` — 서비스는 Session 0 격리라 쓰지 않는다).
- 자동 시작은 등록 시점의 실행 파일 경로를 문자열로 박는다. **`.venv`나 설치 폴더가 바뀌면 `install`을 다시 해야 한다**(안 하면 조용히 안 뜬다).
- `whatever-log://` 주소 등록(`url_protocol.py`, HKCU\Software\Classes)도 같은 방식이다. 주소의 모양과 열 수 있는 화면은 `common.app_links` 한 곳이 정한다
  (주소에는 목표 id만, 열 수 있는 화면은 홈과 목표 화면의 목표 하나뿐).

## 창 (`apps/desktop`)

- 창 열기·창 하나·아이콘만 맡는다. hub가 내는 화면(`http://127.0.0.1:8787/?window=app#/...`)을 연다 — 브라우저 탭과 같은 주소다([ui.md](ui.md)).
  hub는 launcher가 창을 열기 전에 켠다. 창은 hub가 답하기를 20초까지 기다리고(응답의 `Server` 헤더로 hub인지 안다), 못 열면 까닭을 창 안에 보인다:
  - 8787에서 다른 프로그램이 답하면: "127.0.0.1:8787을 다른 프로그램이 쓰고 있어요. 그 프로그램을 끈 뒤 whatever.log를 다시 열어 주세요."
  - 아무도 답하지 않으면: "화면 서버(hub)가 아직 답하지 않아요" + 같은 주소로 **다시 시도** 링크(로그 `hub-supervisor.log`·`hub.log`를 안내한다).
- `--dev`는 Vite dev server를 가리킨다(hub는 따로 띄운다). `--route #/goal/<id>`로 처음 화면을 정한다. 로그는 `desktop.log`.
- **창은 하나만**: 창은 중복 실행 lock(`desktop.lock`)을 잡고 **바로** 넘겨받는 통로(이 PC 안의 임시 포트, `desktop.port`에 포트와 pid)를 연다. 이미 창이 있으면
  두 번째 실행은 첫 창에 화면 주소를 넘기고(10초까지 다시 시도) 끝난다 — 그 pid에만 `AllowSetForegroundWindow`로 앞으로 올 권한을 준다. 첫 창은 받은 화면을
  작업 스레드에서 처리하므로(창이 아직 뜨는 중이면 뜬 뒤에) 통로가 막히지 않는다. 넘기지 못했는데 그사이 첫 창이 닫혔으면 두 번째 실행이 창을 연다.
  앱 창은 하나만 두고, 여러 개를 보고 싶으면 브라우저 탭으로 연다. 통로는 `common.app_links.is_valid_route`의 주소(홈·목표·그날의 보고서)만 받는다.
- WebView2는 `--disable-gpu`(사용자가 `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`를 정했으면 따른다). 창 아이콘은 `WM_SETICON`으로 붙인다(exe를 고치면 서명이 깨진다).

## 데이터 위치 (`common.paths`)

- 개발 모양: 각 앱 폴더(`apps/recorder/recorder.db` 등). 릴리스 번들(루트에 `release.json`): `%LOCALAPPDATA%\whatever.log`(로그는 `logs/`).
  `WHATEVER_LOG_DATA_DIR`가 있으면 그 폴더(상대 경로는 설치 폴더 기준).
- 경로를 정하는 함수는 폴더를 만들지 않는다(관리 명령이 앱 모듈을 import만 해도 실패하지 않게). 여러 앱이 함께 여는 DB는 `recorder_db_path`·`goals_db_path`·`sync_db_path`.

## 릴리스 번들

- `scripts/build_release.py` → `whatever-log-<버전>-win64.zip`. 파이썬 임베더블 배포판(버전은 `.mise.toml`, SHA-256은 스크립트에 박아 확인) + `uv.lock` 그대로의
  의존성 + 앱·패키지 소스 + 빌드한 화면. 사용자 PC에 uv·파이썬·Node가 필요 없다.
- 창·백그라운드는 `whatever-log.exe`(이름만 바꾼 `pythonw.exe` — 서명 유지), 관리 명령은 `whatever-log-cli.exe`로 뜬다. 원래 이름은 번들에 남기지 않는다.

## 설치 프로그램 (`scripts/release/whatever-log.iss`, Inno Setup 6)

- `build_release.py --setup`이 같은 번들 폴더로 `whatever-log-<버전>-setup.exe`를 만든다(ISCC 필요 — `winget install JRSoftware.InnoSetup`).
- **사용자 단위**(관리자 권한 없음), **고정 폴더** `%LOCALAPPDATA%\Programs\whatever.log`(폴더를 고를 수 없다 — 옮기면 자동 시작 등록이 깨진다). "설정 → 앱"의 항목은 `AppId`(GUID)로 잇는다 — 배포한 뒤에는 바꾸지 않는다.
- 실제 일은 launcher가 한다:
  - 설치·업데이트: 덮어쓰기 전에 `stop --with-window`(끄지 못하면 파일을 지우기 전에 멈춘다) → 이전 버전의 `apps`·`packages`·`runtime`을 지우고 새 파일 → `install`. 이 폴더에는 setup으로 설치한 것만 있다 — zip 설치본은 다른 폴더라 끄지 않고, 그 자동 시작은 `install`이 넘겨받는다.
  - 제거: 데이터를 지울지 묻고(기본 아니요, 취소 가능) `uninstall [--remove-data]` → 설치 폴더를 통째로 지운다. 조용한 제거는 데이터를 남기고, `/REMOVEDATA`를 주면 지운다.
- 데이터 폴더(`WHATEVER_LOG_DATA_DIR`, 상대 경로는 설치 폴더 기준)가 설치 폴더 안이면 설치·업데이트를 하지 않고, 제거할 때는 설치 폴더를 남긴다(설치 파일과 함께 지워지지 않게).
- setup으로 설치된 것("설정 → 앱"에 등록된 버전)보다 낮은 버전은 설치하지 않는다(SemVer 비교 — 새 버전이 만든 DB를 옛 버전이 열지 않게). zip 설치본은 등록이 없어 이 검사에 들어가지 않는다.
- 설치 안내문(`installer-notice.txt`, UTF-8 BOM)은 바꾸는 것(자동 시작·주소 등록)과 밖으로 나가는 것([data-handling.md](data-handling.md))을 알린다. 파일 정보의 제품 이름은 `whatever.log`, 버전은 `VERSION`.

### 릴리스 만들기

- **버전**은 루트 `VERSION` 한 곳(SemVer). `VERSION`을 올려 main에 병합한 뒤 태그 `v<VERSION>`을 푸시하면 `release` 워크플로가 운영 서버 API 번호를 확인하고, 번들을 만들어 **사용자처럼 설치해
  본 뒤** GitHub Release로 올린다(하이픈이 든 태그는 pre-release). 한 번 공개한 버전 번호는 다시 쓰지 않는다.
- 설치 시험은 둘이다. zip: `install.cmd`로 설치 → 모듈·상태 확인 → `uninstall`(등록이 지워지는지). setup: 조용한 모드로 설치 → 상태 확인 → 보통 제거(흔적 없음·데이터 남음) → 다시 설치(데이터 이어짐) → `/REMOVEDATA` 제거(데이터까지 없음) → 데이터 폴더가 설치 폴더 안이면 설치를 거절하는지. Release에는 setup과 zip을 함께 올린다.
- 태그 전에 같은 과정을 예행연습하려면 Actions에서 `release` 워크플로를 직접 실행한다(번들과 설치 시험까지, Release는 올리지 않는다).
  로컬에서는 `uv run python scripts/build_release.py`(결과는 `release-out/`).

### 사용자 업데이트

- 설치 프로그램으로 설치했으면 새 setup을 실행한다(같은 폴더에 덮어쓴다). zip이면 새 zip을 새 폴더에 풀고 `install.cmd`. 데이터는 데이터 폴더에 있어 어느 쪽이든 이어진다.

## 업데이트

- **1단계 — 알림(구현)**: hub가 하루 한 번 GitHub Releases를 확인하고 화면 위에 "새 버전 · 받기 · 나중에 · 알림 끄기"를 띄운다. 시험 버전을 쓰면 시험 버전까지,
  정식이면 정식만 알린다. "나중에"는 그 버전만, 설정은 데이터 폴더의 `update-check.json`. 개발 모양에서는 확인하지 않는다(`WHATEVER_LOG_UPDATE_CHECK=1`로 켬).
  GitHub에는 IP와 고정 User-Agent만 간다. "받기"는 그 버전의 설치 파일(`whatever-log-<버전>-setup.exe`) 주소를 시스템 브라우저로 연다 — 릴리스의 첨부 파일
  이름으로 확인하고(`common.updates`), 설치 파일이 없는 릴리스면 릴리스 페이지를 연다. 주소는 hub가 정한다(`POST /api/links/open`의 `update`).
- **한 번에 업데이트**는 하지 않기로 했다(1.0.0 범위 밖, 이유와 다시 볼 조건은 [versions/1.0.0.md](versions/1.0.0.md)).

## 메모리

- 쉬는 시간이 긴 백그라운드 프로세스(recorder·sync·notifier·hub·supervisor)는 시작할 때 `common.memory.keep_trimmed()`로 안 쓰는 물리 메모리를 돌려준다
  (30초 뒤 한 번, 이후 5분마다). 창 프로세스(desktop)에는 쓰지 않는다.
- 앱끼리 쓰는 값은 무거운 앱을 불러오지 않게 `common`(포트 `ports`, 경로 `paths`)에 둔다.

## 주요 이슈

- 코드 서명이 없어 SmartScreen 경고가 뜰 수 있다.
- Windows 10에서는 WebView2 런타임을 따로 설치해야 할 수 있다.
- 작업 관리자·시작 프로그램 탭에 개발 모양은 `pythonw`로 보인다(번들은 `whatever-log`).
- 업데이트는 수동이다("받기"로 받은 setup을 사용자가 실행한다).
- 설치 프로그램의 대화 상자(데이터 지우기 질문 등)는 자동 시험이 조용한 모드로만 돌아서 직접 확인해야 한다.
