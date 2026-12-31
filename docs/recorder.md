# 기록 (apps/recorder) 과 집계 (packages/aggregation)

## 무엇을 모으나

15초(`--interval`, 최소 1초)마다 한 틱을 `recorder.db`(SQLite, WAL)에 쓴다.

| 값 | 출처 | 비고 |
| --- | --- | --- |
| foreground 프로세스 | 활성 창의 소유 프로세스 | 못 구하면 NULL |
| 창이 떠 있는 프로세스 목록 | `EnumWindows` | 틱당 0~N개 |
| 마지막 입력 후 경과 초 | `GetLastInputInfo` | 연속값 그대로 저장 — "유휴" 기준은 조회 때 정한다 |
| 사이트(도메인) | 지원 브라우저가 foreground일 때만: 창 제목 → 그 브라우저 `History` 복사본에서 같은 제목의 최근 방문 → 도메인만 | 추정값이다 |
| exe 경로 | 이번 실행에서 처음 본 이름만 `psutil`로 한 번 조회(실패하면 3번까지 재시도) | 아이콘·실행 단추에 쓴다 |

키 입력 내용·화면·클립보드·페이지 제목·URL 경로는 모으지 않는다. 지원 브라우저가 아닌 앱의 창 제목은 읽지 않는다([data-handling.md](data-handling.md)).

## 틱 처리 구조

샘플링과 저장을 나눈다. `sample_tick()`(`sampling.py`)은 그 순간의 값을 읽어 돌려주기만 하는 순수 함수이고(DB·누적 상태를 건드리지 않는다),
루프가 그 값을 `save_tick(conn, sample)`(`storage.py`)에 넘긴다. 사이트(`browser_site.py`)와 exe 경로(`process_paths.py`)는 루프가 따로 채운다.
그래서 샘플링은 DB 없이, 저장은 임시 SQLite로 시험한다. 틱마다 바로 쓴다(메모리에 모으지 않는다 — 죽어도 잃는 것이 한 틱뿐이다).

## 저장 스키마

- `processes(id, name UNIQUE, exe_path)`, `sites(id, domain UNIQUE)`
- `ticks(id, sampled_at ISO8601 UTC, foreground_process_id, seconds_since_last_input, foreground_site_id)`
- `tick_windowed_processes(tick_id, process_id)` — "몇 틱 동안 떠 있었나"를 행 수로 센다
- 새 칸은 `open_db`의 마이그레이션이 `ALTER TABLE`로 더한다. **읽는 쪽(hub·notifier·goalsync)은 DB를 고치지 않고** 옛 DB를 "값 없음"으로 다룬다
  (`aggregation.is_missing_site_schema`, 경로 칸이 없으면 아이콘·실행 없음).

## 집계 정의 (`packages/aggregation`)

- 한 틱은 다음 틱까지의 간격을 대표한다. 간격이 **120초를 넘으면** 절전·종료로 보고 버린다.
- 틱마다 프로세스는 셋 중 하나다: **active**(foreground이고 마지막 입력 후 **90초 미만**), **idle**(foreground이지만 90초 이상), **background**(창만 떠 있음).
  `active + idle + background = total`. background는 프로세스끼리 겹친다(합이 경과 시간보다 클 수 있다).
- **총 사용 시간 = active의 합**(한 순간에 foreground는 하나뿐이라 실제로 쓴 시간이 된다). 정렬은 active → total → 이름.
- 사이트는 foreground일 때만 알 수 있어 active/idle만 있다. 어느 브라우저의 시간인지는 호출부가 고른다.
- `usage_by_range`(구간), `process_usage_by_bucket`(한 프로세스의 칸별, 최대 32칸), `site_usage_by_range`(한 브라우저의 사이트별),
  `active_seconds_by_target`(프로세스별·사이트별 활성 초 — 목표 수행 시간의 입력. hub·notifier·goalsync가 함께 쓴다).
- 구간 경계는 부르는 쪽이 정한다(화면은 브라우저의 로컬 자정, 알림은 이 PC의 자정). 집계는 받은 경계를 UTC로 바꿔 비교한다.
- 부르는 쪽은 `from aggregation import …`로만 쓴다. 안의 파일은 `ticks`(틱을 구간으로 푸는 공통 규칙)·`processes`·`sites`·`buckets`·`targets`(목표 측정)다.

## 브라우저 사이트 (`packages/chromium`)

- 지원: Chrome·Edge·Brave·Vivaldi(같은 엔진이라 표 한 줄씩). Firefox·Opera는 없다.
- 브라우저가 잠근 SQLite는 SQLite backup API로, 잠겨 있으면 기다리지 않고 파일 복사로 읽는다. 복사본에는 방문 주소가 있어 작업 폴더 이름에 pid를 넣고,
  시작 때 죽은 pid의 폴더만 지운다.

## 실행과 감독

- `python -m recorder`(워커), `python -m recorder.supervisor`(로그인 때 자동 시작되는 쪽). 중복 실행은 `<db>.lock`으로 막는다(종료 코드 3).
- `python -m recorder.healthcheck`: 지금 기록이 되고 있는지 확인한다.

## 주요 이슈

- 월 단위 조회는 한 달치 틱을 매번 훑는다(15초 간격이면 약 18만 틱, 수 초). 긴 구간을 자주 그리는 화면이 생기면 일 단위 사전 집계가 필요하다.
- 사이트는 창 제목으로 추정한다: 제목이 같은 다른 페이지는 틀리고, 방문 기록에 아직 없는 페이지는 빠진다.
- 이 기능 전에 기록된 프로세스·스토어 앱(UWP)은 exe 경로가 없어 아이콘·실행 단추가 없다.
- 유휴 기준 90초는 보정이 필요한 잠정값이다.
