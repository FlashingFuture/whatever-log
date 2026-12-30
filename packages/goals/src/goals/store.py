"""목표 저장소(goals.db, SQLite) — 목표 CRUD와 하루 스냅샷.

recorder.db와 파일을 나눈다: recorder.db는 recorder만 쓰고 hub는 읽기만 하는데, 목표는 hub와 전송
에이전트가 쓰기도 하는 사용자 설정이라 쓰기 주체가 섞이지 않게 따로 둔다. 여러 프로세스가 같은
파일을 열 수 있게 WAL 모드로 두고, 쓰기는 BEGIN IMMEDIATE로 직렬화한다. 읽기는 한 문장(SELECT 하나)
으로 끝내 다른 프로세스의 쓰기와 섞여도 일관된 결과를 본다.

규칙은 두 겹으로 지킨다: 입력은 validation.validate_goal이 엄격하게 검증하고, 스키마의 제약
(CHECK·UNIQUE)이 그 규칙의 마지막 방어선이다. 특히 "한 프로세스는 하나의 목표에만"은 UNIQUE로 막아,
검증을 거치지 않은 경로가 생겨도 지켜진다.
"""

import json
import sqlite3
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from goals.alerts import (
    MAX_ALERTS_PER_GOAL,
    AlertSpec,
    GoalAlert,
    ReportSchedule,
    ScheduleSpec,
    validate_alert,
    validate_schedule,
)
from goals.daily_report import (
    DEFAULT_SETTINGS,
    DailyReport,
    ReportGoal,
    ReportSettings,
    validate_reflection,
    validate_settings,
)
from goals.links import KIND_PROCESS, KIND_SITE, site_link_name
from goals.errors import FieldError, GoalNotFoundError, GoalValidationError, SchemaVersionError, StaleRevisionError, StaleSyncError
from goals.models import SYNC_STATES, Goal, GoalSnapshot, LinkMinutes, SiteTarget, SyncLink
from goals import task_store
from goals.task_store import TaskStore
from goals.targets import goals_for_day
from goals.validation import (
    MAX_GOALS,
    GoalSpec,
    check_period,
    link_name_key,
    name_key,
    process_key,
    site_key,
    usable_keys,
    usable_sites,
    validate_goal,
)

# 2: 연결 대상 종류에 `site`(브라우저의 사이트)를 더했다. 1에서 올라올 때 대상 테이블을 새 CHECK로 다시 만든다.
# 3: 서버와의 연결 칸(remote_id 등)과 동기화 보조 테이블을 더했다(docs/account-and-sync.md). 기존 목표는 모두 `ask`다.
# 5: 목표의 기간(start_date·end_date, 둘 다 NULL이면 기간 없음)을 더했다. 기존 목표는 모두 기간 없음이다.
# 4: 알림 규칙(goal_alerts)·알린 기록(goal_alert_log)·보고서 일정(goal_report_schedules)을 더했다. 새 테이블뿐이라 옛 파일은 열 때 테이블이 추가된다.
# 6: 하루 보고서 — 알림 설정(daily_report_settings)·보고서(daily_reports)·목표 칸(daily_report_goals)을 더했다. 4와 같이 새 테이블뿐이다.
#    보고서 두 테이블에는 고치기·지우기를 막는 트리거가 있다 — 나중에 이 테이블을 다시 만들 때(새 테이블로 복사한 뒤 DROP)는 트리거부터 지워야 한다.
# 8: 목표·알림 규칙에 이 PC 안의 판 번호(revision)를 더했다 — 여러 창·탭이 같은 것을 고칠 때 낡은 값으로 덮지 않게. 기존 것은 모두 1이다.
# 7: 보고서 칸을 지표만으로 — daily_report_goals에서 단계(tier)·문장(sentence)·문장 id(template_ids)를 지웠다(ALTER TABLE … DROP COLUMN, 남은 칸과 행은 그대로).
# 9: 목표 할 일 — 연결의 하루 분(goal_targets·goal_day_links의 daily_minutes), 연결 줄의 손 체크(goal_link_checks), 그날 할 일(goal_tasks)을 더했다.
#    id_counters는 이름 CHECK를 없애 다시 만든다(받을 이름은 _ID_SOURCES가 정한다 — 이름을 더할 때 표를 다시 만들지 않게). 기존 연결은 모두 하루 분 없음이다.
SCHEMA_VERSION = 9

# sync_meta의 키: 동기화를 켰는지, 연결한 계정의 이메일(계정이 바뀌면 연결을 끊는 데 쓴다).
META_SYNC_ENABLED = "sync_enabled"
META_ACCOUNT_EMAIL = "account_email"
# 동기화 세대: 계정 정리(reset_sync)마다 1씩 올라가고 지워지지 않는다. 에이전트가 주기 시작 때의 값을 들고 있다가 쓸 때마다 확인한다.
META_GENERATION = "sync_generation"
# 이 PC의 기기 ID(에이전트가 적는다). 계정이 바뀌어도 같은 기기이므로 reset_sync가 지우지 않는다.
META_DEVICE_ID = "device_id"

_SYNC_STATES_SQL = ", ".join(f"'{state}'" for state in SYNC_STATES)

# 연결 대상의 종류: 프로세스(`이름.exe`)와 사이트(`브라우저/도메인`). 종류 칸을 두되, CHECK로 허용 목록을 닫아
# 두어 모르는 종류가 들어오지 못한다. 사이트의 이름 칸은 `브라우저/도메인`으로 합쳐 저장한다(둘 다 `/`를 가질
# 수 없어 모호하지 않다) — 그래서 UNIQUE (kind, name_key) 하나로 "한 대상은 한 목표에만"이 지켜진다.
_KIND_PROCESS = KIND_PROCESS
_KIND_SITE = KIND_SITE
_KINDS_SQL = f"'{_KIND_PROCESS}', '{_KIND_SITE}'"

_DAILY_MINUTES_COLUMN = "INTEGER CHECK (daily_minutes IS NULL OR (typeof(daily_minutes) = 'integer' AND daily_minutes BETWEEN 1 AND 1440))"

_GOAL_TARGETS_DDL = f"""
CREATE TABLE IF NOT EXISTS goal_targets (
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ({_KINDS_SQL})),
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    -- 하루 분(선택): 정하면 그날 이 대상의 시간이 이만큼 되면 연결 줄이 저절로 완료된다(goals.tasks). NULL이면 손으로 체크한다.
    daily_minutes {_DAILY_MINUTES_COLUMN},
    PRIMARY KEY (goal_id, kind, name_key),
    UNIQUE (kind, name_key)
)"""

_SNAPSHOT_TARGETS_DDL = f"""
CREATE TABLE IF NOT EXISTS goal_snapshot_targets (
    day TEXT NOT NULL,
    goal_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ({_KINDS_SQL})),
    name TEXT NOT NULL,
    PRIMARY KEY (day, goal_id, kind, name),
    FOREIGN KEY (day, goal_id) REFERENCES goal_snapshots(day, goal_id) ON DELETE CASCADE
)"""

_REVISION_COLUMN = "INTEGER NOT NULL DEFAULT 1 CHECK (typeof(revision) = 'integer' AND revision >= 1)"

# 다시 쓰지 않는 번호의 카운터. 받을 수 있는 이름은 _ID_SOURCES가 정한다(표에 CHECK로 박지 않는다 — 이름을 더할 때 표를 다시 만들지 않게).
_ID_COUNTERS_DDL = """
CREATE TABLE IF NOT EXISTS id_counters (
    name TEXT PRIMARY KEY,
    last_id INTEGER NOT NULL CHECK (typeof(last_id) = 'integer' AND last_id >= 0)
)"""

# 번호를 받는 이름 → 카운터 줄이 없던 파일에서 이미 쓴 번호를 찾을 (표, 칸)들. 새 표가 번호를 받으면 여기에 한 줄을 더한다(할 일처럼 그 표의 모듈이 내준다).
# 지운 목표의 남은 기록(스냅샷·보고서)도 보는 것은 그 번호가 새 목표와 섞이지 않게 하려는 것이다.
_ID_SOURCES: Mapping[str, tuple[tuple[str, str], ...]] = {
    "goals": (("goals", "id"), ("goal_snapshots", "goal_id"), ("goal_day_links", "goal_id"), ("daily_report_goals", "goal_id")),
    "goal_alerts": (("goal_alerts", "id"), ("goal_alert_log", "alert_id")),
    **task_store.ID_SOURCES,
}


# 숫자 칸의 CHECK는 범위뿐 아니라 저장 타입도 확인한다: SQLite는 INTEGER 열에 1.5 같은 값이 들어오면
# REAL로 그대로 보관해 범위 CHECK를 통과시키고, 읽을 때 정수를 기대하는 코드가 깨진다.
_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS goals (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE,
    daily_target_minutes INTEGER NOT NULL
        CHECK (typeof(daily_target_minutes) = 'integer' AND daily_target_minutes BETWEEN 1 AND 1440),
    weekdays INTEGER NOT NULL CHECK (typeof(weekdays) = 'integer' AND weekdays BETWEEN 1 AND 127),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    -- 기간(로컬 날짜 `YYYY-MM-DD`, 양끝 포함). 둘 다 NULL이면 기간 없음, 정하면 둘 다 있다(검증이 보장하고, 아래 CHECK가 마지막 방어선이다).
    start_date TEXT CHECK (start_date IS NULL OR start_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    end_date TEXT CHECK (end_date IS NULL OR end_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    -- 서버와의 연결(docs/account-and-sync.md). 프로세스·사이트 연결은 서버와 무관하다.
    remote_id TEXT,
    remote_revision INTEGER,
    sync_state TEXT NOT NULL DEFAULT 'ask' CHECK (sync_state IN ({_SYNC_STATES_SQL})),
    dirty INTEGER NOT NULL DEFAULT 0 CHECK (dirty IN (0, 1)),
    -- 이 PC 안의 판 번호(내용이 바뀔 때마다 1씩). 서버의 판(remote_revision)과 따로다.
    revision {_REVISION_COLUMN}
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_goals_remote_id ON goals(remote_id) WHERE remote_id IS NOT NULL;

-- 로컬에서 지운 연결 목표의 서버 ID. 서버에 삭제를 알리기 전까지 남긴다.
CREATE TABLE IF NOT EXISTS sync_deletions (
    remote_id TEXT PRIMARY KEY
);

-- 목표·알림 규칙에 마지막으로 준 번호. id 칸은 AUTOINCREMENT가 아니라 가장 큰 번호의 줄을 지우면 SQLite가 그 번호를 다음 줄에 다시 준다 —
-- 그러면 지운 목표를 가리키던 요청(다른 탭의 수정·삭제)이 새 목표에 닿고, 지운 목표의 지난 기록(스냅샷·보고서)이 새 목표와 섞인다.
-- 그래서 번호는 여기서 받고 다시 쓰지 않는다. 표만 더하므로 스키마 번호는 그대로다(줄이 없으면 처음 받을 때 기존 번호·기록에서 정한다).
{_ID_COUNTERS_DDL};

CREATE TABLE IF NOT EXISTS sync_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

{_GOAL_TARGETS_DDL};

-- 어떤 날짜에 적용된 목표 설정의 기록(지난 날은 바뀌지 않는다). 목표가 나중에 삭제돼도 남도록 goals에 묶지 않는다.
CREATE TABLE IF NOT EXISTS goal_snapshots (
    day TEXT NOT NULL,
    goal_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    daily_target_minutes INTEGER NOT NULL
        CHECK (typeof(daily_target_minutes) = 'integer' AND daily_target_minutes BETWEEN 1 AND 1440),
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (day, goal_id)
);

{_SNAPSHOT_TARGETS_DDL};

-- 스냅샷을 기록한 날. 그날 적용된 목표가 하나도 없었어도(쉬는 요일) 기록한 날임을 남긴다 — 없으면 그날을 "기록 없음"으로 보고
-- 지금 설정으로 다시 계산해, 나중에 요일을 넓히면 지난 쉬는 날이 소급해서 목표량에 들어간다. 테이블만 더하므로 스키마 번호는 그대로다
-- (이 표를 모르는 이전 앱은 지금처럼 읽는다).
CREATE TABLE IF NOT EXISTS goal_snapshot_days (
    day TEXT PRIMARY KEY
);

-- 기록한 날마다 그날 기간 안에 있던 **모든** 목표의 연결(요일과 무관). 수행 시간은 적용 요일이 아닌 날의 시간도 세므로(goals.progress), 쉬는 날에도
-- 그날의 연결이 필요하다 — goal_snapshot_targets는 그날 적용된 목표의 것만 있다. 목표가 지워져도 남는다(과거 기록).
CREATE TABLE IF NOT EXISTS goal_day_links (
    day TEXT NOT NULL,
    goal_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ({_KINDS_SQL})),
    name TEXT NOT NULL,
    -- 그날의 하루 분(연결 줄의 저절로 완료) — 나중에 바꿔도 지난 날의 완료가 바뀌지 않는다.
    daily_minutes {_DAILY_MINUTES_COLUMN},
    PRIMARY KEY (day, goal_id, kind, name)
);


-- 알림 규칙: 마감 시각까지 대상의 오늘 활성 시간이 min_minutes 미만이면 알린다. target_name이 NULL이면 목표 전체가 대상이다.
CREATE TABLE IF NOT EXISTS goal_alerts (
    id INTEGER PRIMARY KEY,
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    target_name TEXT,
    target_key TEXT,
    deadline TEXT NOT NULL CHECK (deadline GLOB '[0-2][0-9]:[0-5][0-9]'),
    min_minutes INTEGER NOT NULL
        CHECK (typeof(min_minutes) = 'integer' AND min_minutes BETWEEN 1 AND 1440),
    weekdays INTEGER NOT NULL CHECK (typeof(weekdays) = 'integer' AND weekdays BETWEEN 1 AND 127),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    revision {_REVISION_COLUMN},
    CHECK ((target_name IS NULL) = (target_key IS NULL))
);

CREATE INDEX IF NOT EXISTS idx_goal_alerts_goal ON goal_alerts(goal_id);

-- 알린 기록: 같은 규칙은 하루에 한 번만 알린다. 규칙이 지워지면 같이 지워진다.
CREATE TABLE IF NOT EXISTS goal_alert_log (
    alert_id INTEGER NOT NULL REFERENCES goal_alerts(id) ON DELETE CASCADE,
    day TEXT NOT NULL,
    fired_at TEXT NOT NULL,
    PRIMARY KEY (alert_id, day)
);

-- 보고서 메일 일정(설정만 — 발송은 서버가 한다). 목표당 하나.
CREATE TABLE IF NOT EXISTS goal_report_schedules (
    goal_id INTEGER PRIMARY KEY REFERENCES goals(id) ON DELETE CASCADE,
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    frequency TEXT NOT NULL CHECK (frequency IN ('daily', 'weekly', 'monthly')),
    weekday INTEGER CHECK (weekday IS NULL OR (typeof(weekday) = 'integer' AND weekday BETWEEN 0 AND 6)),
    day_of_month INTEGER CHECK (day_of_month IS NULL OR (typeof(day_of_month) = 'integer' AND day_of_month BETWEEN 1 AND 28)),
    send_time TEXT NOT NULL CHECK (send_time GLOB '[0-2][0-9]:[0-5][0-9]'),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK ((frequency = 'weekly') = (weekday IS NOT NULL)),
    CHECK ((frequency = 'monthly') = (day_of_month IS NOT NULL))
);

-- 하루 보고서 알림 설정(앱 전체에 한 줄, docs/goals.md "하루 보고서"). 줄이 없으면 기본(켜짐, 09:00)이다.
CREATE TABLE IF NOT EXISTS daily_report_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    send_time TEXT NOT NULL CHECK (send_time GLOB '[0-2][0-9]:[0-5][0-9]'),
    updated_at TEXT NOT NULL
);

-- 작성한 하루 보고서(하루에 하나). 작성한 뒤 바꿀 수 있는 것은 회고와 알린 시각(처음 한 번)뿐이다. 지우지 않는다.
CREATE TABLE IF NOT EXISTS daily_reports (
    day TEXT PRIMARY KEY CHECK (day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    written_at TEXT NOT NULL,
    notified_at TEXT,
    reflection TEXT CHECK (reflection IS NULL OR (typeof(reflection) = 'text' AND length(reflection) BETWEEN 1 AND 2000)),
    reflection_updated_at TEXT
);

-- 보고서의 목표 칸(작성할 때의 값 그대로). 목표를 지워도 남도록 goals에 외래 키를 두지 않는다 — 이름도 작성 때의 것이다.
CREATE TABLE IF NOT EXISTS daily_report_goals (
    day TEXT NOT NULL REFERENCES daily_reports(day),
    goal_id INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK (typeof(position) = 'integer' AND position >= 0),
    goal_name TEXT NOT NULL,
    minutes INTEGER NOT NULL CHECK (typeof(minutes) = 'integer' AND minutes >= 0),
    target_minutes INTEGER NOT NULL CHECK (typeof(target_minutes) = 'integer' AND target_minutes >= 0),
    streak INTEGER NOT NULL CHECK (typeof(streak) = 'integer' AND streak >= 0),
    links TEXT NOT NULL CHECK (json_valid(links) AND json_type(links) = 'array'),
    PRIMARY KEY (day, goal_id),
    UNIQUE (day, position)
);

-- 작성한 보고서는 바꾸지 않는다(마지막 방어선 — 코드도 고치는 길을 두지 않는다).
CREATE TRIGGER IF NOT EXISTS daily_report_goals_no_update BEFORE UPDATE ON daily_report_goals
BEGIN
    SELECT RAISE(ABORT, 'daily report goals are immutable');
END;
CREATE TRIGGER IF NOT EXISTS daily_report_goals_no_delete BEFORE DELETE ON daily_report_goals
BEGIN
    SELECT RAISE(ABORT, 'daily report goals are immutable');
END;
CREATE TRIGGER IF NOT EXISTS daily_reports_no_delete BEFORE DELETE ON daily_reports
BEGIN
    SELECT RAISE(ABORT, 'daily reports are not deleted');
END;
CREATE TRIGGER IF NOT EXISTS daily_reports_fixed_columns BEFORE UPDATE OF day, written_at ON daily_reports
WHEN NEW.day IS NOT OLD.day OR NEW.written_at IS NOT OLD.written_at
BEGIN
    SELECT RAISE(ABORT, 'daily report day and written_at are immutable');
END;
CREATE TRIGGER IF NOT EXISTS daily_reports_notified_once BEFORE UPDATE OF notified_at ON daily_reports
WHEN OLD.notified_at IS NOT NULL AND NEW.notified_at IS NOT OLD.notified_at
BEGIN
    SELECT RAISE(ABORT, 'daily report notified_at is set once');
END;

{task_store.SCHEMA}
"""


def _remote_period(start_date: Any, end_date: Any, errors: list[FieldError]) -> tuple[str | None, str | None]:
    """서버가 준 기간을 저장할 두 칸으로. 모양·순서는 이 PC의 규칙으로 확인하되, "지난 날로는 정할 수 없다"는 확인하지 않는다
    (다른 기기에서 정한 기간이 이미 시작했거나 끝났을 수 있다 — 그것은 이 PC가 바꾸는 값이 아니다)."""
    found: list[FieldError] = []
    start, end = check_period(start_date, end_date, found)
    errors += [FieldError(error.field, error.code, f"서버의 기간이 올바르지 않아요: {error.message}") for error in found]
    return _iso(start), _iso(end)


def _remote_value_errors(daily_target_minutes: Any, weekdays: Any) -> list[FieldError]:
    """서버가 준 목표 시간·요일이 이 PC의 규칙(1~1440분, 요일 1개 이상, 0~6)에 맞는지. 맞지 않으면 칸별 오류.

    DB의 CHECK도 같은 값을 거부하지만 그 오류는 이름 중복과 구분되지 않아 원인이 가려진다 — 저장 전에 칸별로 알린다.
    """
    errors: list[FieldError] = []
    if (
        isinstance(daily_target_minutes, bool)
        or not isinstance(daily_target_minutes, int)
        or not 1 <= daily_target_minutes <= 1440
    ):
        errors.append(FieldError("daily_target_minutes", "range", "서버의 목표 시간이 1~1440분이 아니에요."))
    days = list(weekdays) if isinstance(weekdays, (list, tuple, set, frozenset)) else None
    if days is None or not days or not all(isinstance(day, int) and not isinstance(day, bool) and 0 <= day <= 6 for day in days):
        errors.append(FieldError("weekdays", "range", "서버의 요일이 비어 있거나 0(월)~6(일)이 아니에요."))
    return errors


def _integrity_errors(error: sqlite3.IntegrityError) -> list[FieldError]:
    """저장 중 난 무결성 오류를 칸별 오류로. 이름 충돌만 "이름 중복"이고, 서버 목표 연결이 겹친 것은 따로 알린다.
    어느 쪽도 아니면 원인을 숨기지 않고 오류를 그대로 올린다."""
    message = str(error)
    if "name_key" in message:
        return [FieldError("name", "duplicate", "같은 이름의 목표가 이미 있어요.")]
    if "remote_id" in message:
        return [FieldError("remote_id", "duplicate", "이미 다른 목표가 이 서버 목표와 연결되어 있어요.")]
    raise error


def _iso(day: date | None) -> str | None:
    """저장용 날짜 글자(`YYYY-MM-DD`). 없으면 None(NULL)."""
    return None if day is None else day.isoformat()


def _weekday_mask(weekdays: frozenset[int]) -> int:
    """요일 집합(월=0 … 일=6)을 저장용 비트 마스크로."""
    return sum(1 << day for day in weekdays)


def _weekdays_from_mask(mask: int) -> frozenset[int]:
    """저장된 비트 마스크를 요일 집합으로."""
    return frozenset(day for day in range(7) if mask & (1 << day))


def _sorted_by_key(names: list[str]) -> tuple[str, ...]:
    """프로세스 이름들을 비교 키 순으로 — Goal.processes와 GoalSnapshot.processes가 같은 순서가 되게."""
    return tuple(sorted(names, key=process_key))


def _sorted_link_minutes(items: list[LinkMinutes]) -> tuple[LinkMinutes, ...]:
    """하루 분들을 종류·비교 키 순으로 — 같은 설정이면 언제 읽어도 같은 순서(같은 값)가 되게."""
    return tuple(sorted(items, key=lambda item: (item.kind, link_name_key(item.kind, item.name))))


def _site_name(site: SiteTarget) -> str:
    """사이트 연결을 저장 이름(`브라우저/도메인`)으로."""
    return site_link_name(site.browser, site.domain)


def _sites_from_names(names: list[str]) -> tuple[SiteTarget, ...]:
    """저장 이름들을 사이트로 되돌려 비교 키 순으로 — Goal.sites와 GoalSnapshot.sites가 같은 순서가 되게."""
    sites = []
    for name in names:
        browser, _, domain = name.partition("/")
        sites.append(SiteTarget(browser, domain))
    return tuple(sorted(sites, key=lambda site: site_key(site.browser, site.domain)))


class GoalListener(Protocol):
    """목표에 딸린 부분(할 일 등)이 목표의 변화를 받는 갈고리. GoalStore는 등록된 것을 부르기만 하고 그 부분의 표를 모른다 —
    목표에 딸린 표가 늘어도 목표 코드는 고치지 않는다. 둘 다 그 쓰기 트랜잭션 안에서 불린다."""

    def goal_became_local_only(self, goal_id: int) -> None:
        """목표가 이 PC에만 두는 목표가 됐다(고르기·연결 끊기)."""
        ...

    def goal_deleting(self, goal_id: int) -> None:
        """목표를 지우기 직전(아직 목표 줄이 있다)."""
        ...


class _StoreTaskDb:
    """GoalStore가 할 일 부분(TaskStore)에 주는 계약(task_store.TaskDb)의 구현. GoalStore의 안쪽 이름은 여기서만 이어 준다."""

    def __init__(self, store: "GoalStore") -> None:
        """store는 이 계약을 내주는 저장소다."""
        self._store = store

    @property
    def conn(self) -> sqlite3.Connection:
        """goals.db 연결."""
        return self._store._conn

    def write(self) -> Any:
        """쓰기 트랜잭션."""
        return self._store._write()

    def next_id(self, name: str) -> int:
        """다시 쓰지 않는 새 번호."""
        return self._store._next_id(name)

    def timestamp(self) -> str:
        """지금 시각(UTC ISO 8601)."""
        return self._store._timestamp()

    def local_today(self) -> date:
        """이 PC의 오늘."""
        return self._store._local_today()

    def require_goal(self, goal_id: int) -> None:
        """목표가 없으면 GoalNotFoundError."""
        self._store._require_goal(goal_id)

    def goal_is_local_only(self, goal_id: int) -> bool:
        """이 PC에만 두기로 한 목표인가."""
        row = self._store._conn.execute("SELECT sync_state FROM goals WHERE id = ?", (goal_id,)).fetchone()
        return row is not None and row[0] == "local_only"

    def goal_on(self, goal_id: int, day: date) -> Goal | None:
        """그날 적용된 그 목표의 설정 — 목표량·연결 줄과 같은 규칙(goals.targets.goals_for_day)."""
        return next((goal for goal in goals_for_day(self._store, day, self._store.list_goals()) if goal.id == goal_id), None)


class GoalStore:
    """goals.db를 여는 저장소. 쓰고 나면 close()(또는 with)로 닫는다. 할 일은 `store.tasks`(task_store.TaskStore)가 맡는다.

    now는 시각을 만드는 함수다(테스트가 시계를 고정할 수 있게 주입한다).
    """

    def __init__(self, path: Path, *, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        """path의 goals.db를 열고(없으면 만들고) 스키마와 버전을 확인한다."""
        self._now = now
        self.tasks = TaskStore(_StoreTaskDb(self))
        # 목표의 변화를 받는 부분들(GoalListener). 목표에 딸린 부분이 늘면 여기에 더한다.
        self._goal_listeners: tuple[GoalListener, ...] = (self.tasks,)
        Path(path).parent.mkdir(parents=True, exist_ok=True)  # 배포 모양의 데이터 폴더는 처음 쓸 때 만든다
        self._conn = sqlite3.connect(path, isolation_level=None, timeout=5.0)
        try:
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._prepare_schema()
        except BaseException:
            self._conn.close()
            raise

    def close(self) -> None:
        """연결을 닫는다."""
        self._conn.close()

    def __enter__(self) -> "GoalStore":
        """with 문 진입 — 저장소 자신을 돌려준다."""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """with 문을 나갈 때 연결을 닫는다."""
        self.close()

    def _prepare_schema(self) -> None:
        """스키마를 만들거나 버전을 확인한다. 이 코드보다 새 버전의 파일은 거부한다."""
        (version,) = self._conn.execute("PRAGMA user_version").fetchone()
        if version > SCHEMA_VERSION:
            raise SchemaVersionError(
                f"goals.db가 더 새로운 버전({version})으로 만들어졌어요. 이 프로그램은 {SCHEMA_VERSION}까지 다뤄요."
            )
        if version == 1:
            self._migrate_1_to_2()
        if version in (1, 2):
            self._migrate_2_to_3()
        if 1 <= version <= 4:
            self._migrate_4_to_5()
        if version == 6:
            self._migrate_6_to_7()
        if 1 <= version <= 7:
            self._migrate_7_to_8()
        if 1 <= version <= 8:
            self._migrate_8_to_9()
        self._conn.executescript(_SCHEMA)
        self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _migrate_1_to_2(self) -> None:
        """대상 테이블의 종류 CHECK에 `site`를 허용하게 다시 만든다(SQLite는 CHECK를 고칠 수 없다). 한 트랜잭션이다."""
        with self._write():
            for table in ("goal_targets", "goal_snapshot_targets"):
                self._conn.execute(f"ALTER TABLE {table} RENAME TO {table}_v1")
            self._conn.execute(_GOAL_TARGETS_DDL)
            self._conn.execute(_SNAPSHOT_TARGETS_DDL)
            # 칸을 적어 옮긴다 — 지금의 goal_targets에는 1에 없던 칸(하루 분)이 있다.
            for table, columns in (("goal_targets", "goal_id, kind, name, name_key"), ("goal_snapshot_targets", "day, goal_id, kind, name")):
                self._conn.execute(f"INSERT INTO {table} ({columns}) SELECT {columns} FROM {table}_v1")
                self._conn.execute(f"DROP TABLE {table}_v1")

    def _migrate_2_to_3(self) -> None:
        """goals에 서버 연결 칸을 더한다(기존 목표는 `ask`, 연결 없음). 한 트랜잭션이다."""
        columns = {
            "remote_id": "TEXT",
            "remote_revision": "INTEGER",
            "sync_state": f"TEXT NOT NULL DEFAULT 'ask' CHECK (sync_state IN ({_SYNC_STATES_SQL}))",
            "dirty": "INTEGER NOT NULL DEFAULT 0 CHECK (dirty IN (0, 1))",
        }
        with self._write():
            existing = {row[1] for row in self._conn.execute("PRAGMA table_info(goals)")}
            for column, definition in columns.items():
                if column not in existing:  # 이미 있으면(다시 실행된 마이그레이션) 건너뛴다
                    self._conn.execute(f"ALTER TABLE goals ADD COLUMN {column} {definition}")

    def _migrate_4_to_5(self) -> None:
        """goals에 기간 칸을 더한다(기존 목표는 기간 없음). 한 트랜잭션이다."""
        columns = {
            "start_date": "TEXT CHECK (start_date IS NULL OR start_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')",
            "end_date": "TEXT CHECK (end_date IS NULL OR end_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')",
        }
        with self._write():
            existing = {row[1] for row in self._conn.execute("PRAGMA table_info(goals)")}
            for column, definition in columns.items():
                if column not in existing:
                    self._conn.execute(f"ALTER TABLE goals ADD COLUMN {column} {definition}")

    def _migrate_6_to_7(self) -> None:
        """보고서 칸에서 단계·문장·문장 id 칸을 지운다(보고서는 지표만 담는다). 칸을 지우는 것은 행을 고치는 UPDATE가 아니라 트리거가 막지 않는다. 한 트랜잭션이다."""
        with self._write():
            existing = {row[1] for row in self._conn.execute("PRAGMA table_info(daily_report_goals)")}
            for column in ("tier", "sentence", "template_ids"):
                if column in existing:
                    self._conn.execute(f"ALTER TABLE daily_report_goals DROP COLUMN {column}")

    def _migrate_7_to_8(self) -> None:
        """목표·알림 규칙에 판 번호 칸을 더한다(기존 것은 1). 알림 테이블이 아직 없는 옛 파일(4 전)은 뒤의 스키마가 칸째로 만든다. 한 트랜잭션이다."""
        with self._write():
            for table in ("goals", "goal_alerts"):
                existing = {row[1] for row in self._conn.execute(f"PRAGMA table_info({table})")}
                if existing and "revision" not in existing:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN revision {_REVISION_COLUMN}")

    def _migrate_8_to_9(self) -> None:
        """연결의 하루 분 칸을 더하고(기존 연결은 없음), id_counters를 이름 CHECK 없이 다시 만든다. 새 표(할 일·연결 체크)는 뒤의 스키마가 만든다.
        칸이나 표가 아직 없는 옛 파일(그 표가 생기기 전)은 뒤의 스키마가 새 모양으로 만든다. 한 트랜잭션이다."""
        with self._write():
            for table in ("goal_targets", "goal_day_links"):
                existing = {row[1] for row in self._conn.execute(f"PRAGMA table_info({table})")}
                if existing and "daily_minutes" not in existing:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN daily_minutes {_DAILY_MINUTES_COLUMN}")
            if self._conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'id_counters'").fetchone():
                self._conn.execute("ALTER TABLE id_counters RENAME TO id_counters_v8")
                self._conn.execute(_ID_COUNTERS_DDL)
                self._conn.execute("INSERT INTO id_counters (name, last_id) SELECT name, last_id FROM id_counters_v8")
                self._conn.execute("DROP TABLE id_counters_v8")

    @contextmanager
    def _write(self, expect_generation: int | None = None) -> Iterator[None]:
        """쓰기 트랜잭션. 다른 프로세스의 쓰기와 겹치지 않게 시작 때 잠그고, 실패하면 전부 되돌린다.

        COMMIT 자체가 실패해도(디스크 가득 참 등) 트랜잭션이 열린 채 남지 않게 되돌린 뒤 원래 오류를 올린다.
        expect_generation이 있으면 잠근 직후 동기화 세대가 그 값과 같은지 확인한다(다르면 StaleSyncError — 아무것도 쓰지 않는다).
        """
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            if expect_generation is not None and self._read_generation() != expect_generation:
                raise StaleSyncError("동기화가 시작된 뒤 계정이 정리되었어요.")
            yield
            self._conn.execute("COMMIT")
        except BaseException:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def _timestamp(self) -> str:
        """지금 시각(UTC ISO 8601)."""
        return self._now().astimezone(UTC).isoformat()

    # --- 조회 ---

    def get(self, goal_id: int) -> Goal | None:
        """id로 목표 하나. 없으면 None."""
        for goal in self.list_goals():
            if goal.id == goal_id:
                return goal
        return None

    def list_goals(self) -> list[Goal]:
        """모든 목표(만든 순서). 목표와 연결 대상을 한 문장으로 읽어, 다른 프로세스의 쓰기가 끼어도
        한쪽만 바뀐 결과를 보지 않는다."""
        rows = self._conn.execute(
            "SELECT g.id, g.name, g.daily_target_minutes, g.weekdays, g.created_at, g.updated_at, g.start_date, g.end_date, g.revision, "
            "t.kind, t.name, t.daily_minutes "
            "FROM goals g LEFT JOIN goal_targets t ON t.goal_id = g.id "
            "ORDER BY g.id"
        ).fetchall()
        goals: dict[int, tuple[tuple, list[str], list[str], list[LinkMinutes]]] = {}
        for goal_id, name, minutes, weekdays, created_at, updated_at, start_date, end_date, revision, kind, target, link_minutes in rows:
            _, processes, sites, per_link = goals.setdefault(
                goal_id, ((goal_id, name, minutes, weekdays, created_at, updated_at, start_date, end_date, revision), [], [], [])
            )
            if kind == _KIND_PROCESS:
                processes.append(target)
            elif kind == _KIND_SITE:
                sites.append(target)
            if kind is not None and link_minutes is not None:
                per_link.append(LinkMinutes(kind, target, link_minutes))
        return [
            Goal(
                id=head[0],
                name=head[1],
                daily_target_minutes=head[2],
                weekdays=_weekdays_from_mask(head[3]),
                processes=_sorted_by_key(processes),
                created_at=head[4],
                updated_at=head[5],
                sites=_sites_from_names(sites),
                start_date=None if head[6] is None else date.fromisoformat(head[6]),
                end_date=None if head[7] is None else date.fromisoformat(head[7]),
                revision=head[8],
                link_minutes=_sorted_link_minutes(per_link),
            )
            for head, processes, sites, per_link in goals.values()
        ]

    # --- 변경 ---

    def create(
        self,
        *,
        name: Any,
        daily_target_minutes: Any,
        weekdays: Any,
        processes: Any,
        sites: Any = (),
        known_processes: Collection[str] | None = None,
        known_sites: Collection[tuple[str, str]] | None = None,
        known_browsers: Collection[str] | None = None,
        start_date: Any = None,
        end_date: Any = None,
        today: date | None = None,
        link_minutes: Any = (),
    ) -> Goal:
        """목표를 만든다. 입력 형식 오류와 다른 목표와의 충돌(같은 이름, 이미 연결된 프로세스, 개수 상한)을
        한꺼번에 모아 GoalValidationError로 알린다 — 사용자가 한 번에 고칠 수 있게.

        기간(start_date·end_date)을 정하면 today(이 PC의 로컬 날짜)가 필요하다 — 시작일·종료일이 오늘 이후인지 확인한다(없으면 ValueError, 호출부의 실수다).
        link_minutes는 연결마다의 하루 분(`[{kind, name, minutes}]`, 정한 연결만 — validation._check_link_minutes)이다.
        """
        self._require_today(start_date, end_date, today)
        spec, errors = self._validate(
            name,
            daily_target_minutes,
            weekdays,
            processes,
            sites,
            known_processes,
            known_sites,
            known_browsers,
            start_date=start_date,
            end_date=end_date,
            today=today,
            link_minutes=link_minutes,
        )
        with self._write():
            self._freeze_past_days()
            errors += self._conflicts(name, processes, sites, spec, errors, exclude_id=None)
            (count,) = self._conn.execute("SELECT COUNT(*) FROM goals").fetchone()
            if count >= MAX_GOALS:
                errors.append(FieldError("goals", "too_many", f"목표는 {MAX_GOALS}개까지 만들 수 있어요."))
            if errors or spec is None:
                raise GoalValidationError(errors)
            now = self._timestamp()
            # 동기화를 켠 뒤 만든 목표는 처음부터 서버와 맞출 목표다(켤 때 한 번 확인받았다).
            state = "sync" if self._get_meta(META_SYNC_ENABLED) == "1" else "ask"
            goal_id = self._next_id("goals")
            self._conn.execute(
                "INSERT INTO goals (id, name, name_key, daily_target_minutes, weekdays, created_at, updated_at, sync_state, "
                "start_date, end_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    goal_id,
                    spec.name,
                    spec.name_key,
                    spec.daily_target_minutes,
                    _weekday_mask(spec.weekdays),
                    now,
                    now,
                    state,
                    _iso(spec.start_date),
                    _iso(spec.end_date),
                ),
            )
            self._insert_targets(goal_id, spec)
            self._snapshot_after_change()
            created = self.get(goal_id)  # 같은 트랜잭션 안에서 읽는다 — 방금 저장한 상태 그대로
        assert created is not None
        return created

    def update(
        self,
        goal_id: int,
        *,
        name: Any,
        daily_target_minutes: Any,
        weekdays: Any,
        processes: Any,
        sites: Any = (),
        known_processes: Collection[str] | None = None,
        known_sites: Collection[tuple[str, str]] | None = None,
        known_browsers: Collection[str] | None = None,
        start_date: Any = None,
        end_date: Any = None,
        today: date | None = None,
        base_revision: int | None = None,
        link_minutes: Any = None,
    ) -> Goal:
        """목표를 통째로 바꾼다(모든 칸이 필요하다 — 일부만 바꾸는 입력은 받지 않는다). 판 번호가 1 오른다.

        없는 id면 GoalNotFoundError(입력 검사보다 먼저), base_revision(고치는 쪽이 읽은 판)을 주었는데 지금 판과 다르면 StaleRevisionError
        (그다음), 입력이 틀리거나 충돌하면 오류를 모아 GoalValidationError.
        기간을 정하면 today가 필요하다. 지금 저장된 기간과 같은 값은 과거여도 그대로 둘 수 있다(이미 시작한 목표의 다른 칸을 고칠 수 있게).
        연결의 하루 분(link_minutes)은 선택 칸이라 **주지 않으면(None) 그대로 둔다** — 남는 연결의 하루 분은 유지되고, 빠진 연결의 것만 같이 빠진다.
        목록을 주면 그것으로 통째로 바꾸고, 빈 목록이면 모두 지운다. 하루 분을 모르는 호출부(목표 수정 폼, 연결 옮기기, 서버 값 적용)가 이 칸을 다시 보내지 않아도 된다.
        """
        self._require_today(start_date, end_date, today)
        with self._write():
            row = self._conn.execute("SELECT start_date, end_date, revision FROM goals WHERE id = ?", (goal_id,)).fetchone()
            if row is None:
                raise GoalNotFoundError(goal_id)
            if base_revision is not None and base_revision != row[2]:
                raise StaleRevisionError(f"목표 {goal_id}의 판이 {base_revision}에서 {row[2]}로 바뀌었어요.")
            self._freeze_past_days()
            spec, errors = self._validate(
                name,
                daily_target_minutes,
                weekdays,
                processes,
                sites,
                known_processes,
                known_sites,
                known_browsers,
                start_date=start_date,
                end_date=end_date,
                today=today,
                current_period=(
                    None if row[0] is None else date.fromisoformat(row[0]),
                    None if row[1] is None else date.fromisoformat(row[1]),
                ),
                link_minutes=() if link_minutes is None else link_minutes,
            )
            errors += self._conflicts(name, processes, sites, spec, errors, exclude_id=goal_id)
            if errors or spec is None:
                raise GoalValidationError(errors)
            if link_minutes is None:
                spec = replace(spec, link_minutes=self._kept_link_minutes(goal_id, spec))
            # 연결된 목표는 서버가 아는 칸(이름·목표 시간·요일·기간)이 바뀐 때만 dirty로 표시한다(프로세스 연결만 바꾼 수정은 서버와 무관하다).
            mask = _weekday_mask(spec.weekdays)
            self._conn.execute(
                "UPDATE goals SET "
                "dirty = CASE WHEN remote_id IS NOT NULL AND "
                "(name != ? OR daily_target_minutes != ? OR weekdays != ? OR start_date IS NOT ? OR end_date IS NOT ?) "
                "THEN 1 ELSE dirty END, "
                "name = ?, name_key = ?, daily_target_minutes = ?, weekdays = ?, start_date = ?, end_date = ?, updated_at = ?, "
                "revision = revision + 1 WHERE id = ?",
                (
                    spec.name,
                    spec.daily_target_minutes,
                    mask,
                    _iso(spec.start_date),
                    _iso(spec.end_date),
                    spec.name,
                    spec.name_key,
                    spec.daily_target_minutes,
                    mask,
                    _iso(spec.start_date),
                    _iso(spec.end_date),
                    self._timestamp(),
                    goal_id,
                ),
            )
            self._conn.execute("DELETE FROM goal_targets WHERE goal_id = ?", (goal_id,))
            self._insert_targets(goal_id, spec)
            self._snapshot_after_change()
            updated = self.get(goal_id)
        assert updated is not None
        return updated

    def delete(self, goal_id: int) -> None:
        """목표를 지운다(연결 정보·연결 줄의 체크도 같이). 지난 날의 스냅샷은 남고, 그 목표의 할 일은 "기타"로 돌아간다. 없는 id면 GoalNotFoundError."""
        with self._write():
            self._freeze_past_days()
            # 서버에 연결된 목표면 서버 삭제를 나중에 알릴 수 있게 ID를 남긴다(오프라인에서 지워도 사라지지 않는다).
            self._conn.execute(
                "INSERT OR IGNORE INTO sync_deletions (remote_id) SELECT remote_id FROM goals "
                "WHERE id = ? AND remote_id IS NOT NULL",
                (goal_id,),
            )
            for listener in self._goal_listeners:
                listener.goal_deleting(goal_id)
            deleted = self._conn.execute("DELETE FROM goals WHERE id = ?", (goal_id,)).rowcount
            if deleted == 0:
                raise GoalNotFoundError(goal_id)
            self._snapshot_after_change()

    # --- 알림 규칙과 보고서 일정(docs/goals.md) ---
    # 둘 다 이 PC에만 저장된다(서버로 보내지 않는다). 목표를 지우면 함께 지워진다(ON DELETE CASCADE).

    def _alert_from_row(self, row: tuple[Any, ...]) -> GoalAlert:
        """goal_alerts 한 줄을 값 객체로."""
        alert_id, goal_id, target, deadline, minutes, mask, enabled, created, updated, revision = row
        return GoalAlert(
            alert_id, goal_id, target, deadline, minutes, _weekdays_from_mask(mask), bool(enabled), created, updated, revision
        )

    _ALERT_COLUMNS = "id, goal_id, target_name, deadline, min_minutes, weekdays, enabled, created_at, updated_at, revision"

    def list_alerts(self, goal_id: int | None = None) -> list[GoalAlert]:
        """알림 규칙들(만든 순서). goal_id를 주면 그 목표의 것만."""
        if goal_id is None:
            rows = self._conn.execute(f"SELECT {self._ALERT_COLUMNS} FROM goal_alerts ORDER BY id").fetchall()
        else:
            rows = self._conn.execute(
                f"SELECT {self._ALERT_COLUMNS} FROM goal_alerts WHERE goal_id = ? ORDER BY id", (goal_id,)
            ).fetchall()
        return [self._alert_from_row(row) for row in rows]

    def get_alert(self, alert_id: int) -> GoalAlert | None:
        """알림 규칙 하나(없으면 None)."""
        row = self._conn.execute(f"SELECT {self._ALERT_COLUMNS} FROM goal_alerts WHERE id = ?", (alert_id,)).fetchone()
        return None if row is None else self._alert_from_row(row)

    def _alert_spec(self, goal: Goal, fields: dict[str, Any]) -> AlertSpec:
        return validate_alert(linked_processes=goal.processes, **fields)

    def create_alert(
        self, goal_id: int, *, target_process: Any, deadline: Any, min_minutes: Any, weekdays: Any, enabled: Any
    ) -> GoalAlert:
        """알림 규칙을 만든다. 입력 오류와 개수 상한(목표당 MAX_ALERTS_PER_GOAL개)은 GoalValidationError, 없는 목표는 GoalNotFoundError."""
        fields = {
            "target_process": target_process,
            "deadline": deadline,
            "min_minutes": min_minutes,
            "weekdays": weekdays,
            "enabled": enabled,
        }
        with self._write():
            goal = self.get(goal_id)
            if goal is None:
                raise GoalNotFoundError(goal_id)
            spec = self._alert_spec(goal, fields)
            (count,) = self._conn.execute("SELECT COUNT(*) FROM goal_alerts WHERE goal_id = ?", (goal_id,)).fetchone()
            if count >= MAX_ALERTS_PER_GOAL:
                raise GoalValidationError(
                    [FieldError("alerts", "too_many", f"알림은 목표마다 {MAX_ALERTS_PER_GOAL}개까지 만들 수 있어요.")]
                )
            now = self._timestamp()
            alert_id = self._next_id("goal_alerts")
            self._conn.execute(
                "INSERT INTO goal_alerts (id, goal_id, target_name, target_key, deadline, min_minutes, weekdays, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    alert_id,
                    goal_id,
                    spec.target_process,
                    spec.target_key,
                    spec.deadline,
                    spec.min_minutes,
                    _weekday_mask(spec.weekdays),
                    int(spec.enabled),
                    now,
                    now,
                ),
            )
            created = self.get_alert(alert_id)
        assert created is not None
        return created

    def update_alert(
        self,
        alert_id: int,
        *,
        target_process: Any,
        deadline: Any,
        min_minutes: Any,
        weekdays: Any,
        enabled: Any,
        base_revision: int | None = None,
    ) -> GoalAlert:
        """알림 규칙을 통째로 바꾼다(모든 칸을 다시 받는다). 판 번호가 1 오른다. 없는 id는 GoalNotFoundError,
        base_revision(고치는 쪽이 읽은 판)을 주었는데 지금 판과 다르면 StaleRevisionError.

        마감 시각이나 조건이 바뀌면 오늘 이미 알린 기록은 지운다 — 고친 규칙이 오늘 다시 평가받는다. 켜짐 여부만 바뀐 경우에는 지우지 않는다.
        """
        fields = {
            "target_process": target_process,
            "deadline": deadline,
            "min_minutes": min_minutes,
            "weekdays": weekdays,
            "enabled": enabled,
        }
        with self._write():
            current = self.get_alert(alert_id)
            goal = None if current is None else self.get(current.goal_id)
            if current is None or goal is None:
                raise GoalNotFoundError(alert_id)
            if base_revision is not None and base_revision != current.revision:
                raise StaleRevisionError(f"알림 규칙 {alert_id}의 판이 {base_revision}에서 {current.revision}로 바뀌었어요.")
            spec = self._alert_spec(goal, fields)
            self._conn.execute(
                "UPDATE goal_alerts SET target_name = ?, target_key = ?, deadline = ?, min_minutes = ?, weekdays = ?, "
                "enabled = ?, updated_at = ?, revision = revision + 1 WHERE id = ?",
                (
                    spec.target_process,
                    spec.target_key,
                    spec.deadline,
                    spec.min_minutes,
                    _weekday_mask(spec.weekdays),
                    int(spec.enabled),
                    self._timestamp(),
                    alert_id,
                ),
            )
            condition_changed = (
                current.target_process != spec.target_process
                or current.deadline != spec.deadline
                or current.min_minutes != spec.min_minutes
            )
            if condition_changed:
                self._conn.execute("DELETE FROM goal_alert_log WHERE alert_id = ?", (alert_id,))
            updated = self.get_alert(alert_id)
        assert updated is not None
        return updated

    def delete_alert(self, alert_id: int) -> None:
        """알림 규칙을 지운다(알린 기록도 같이). 없는 id면 GoalNotFoundError."""
        with self._write():
            if self._conn.execute("DELETE FROM goal_alerts WHERE id = ?", (alert_id,)).rowcount == 0:
                raise GoalNotFoundError(alert_id)

    def fired_alert_ids(self, day: date) -> set[int]:
        """그날(이 PC의 날짜) 이미 알린 규칙의 id들."""
        rows = self._conn.execute("SELECT alert_id FROM goal_alert_log WHERE day = ?", (day.isoformat(),)).fetchall()
        return {alert_id for (alert_id,) in rows}

    def mark_alert_fired(self, alert_id: int, day: date, evaluated: GoalAlert | None = None) -> bool:
        """그날 이 규칙을 알렸다고 적는다. 처음 적으면 True, 아니면 False — 호출부는 True일 때만 알린다.

        False인 경우: 이미 적혀 있다(다른 프로세스가 먼저 알림) / 규칙이 지워졌다 / **평가한 뒤에 규칙이 바뀌었다**.
        evaluated(평가에 쓴 규칙)를 주면 쓰기 트랜잭션 안에서 DB의 현재 규칙과 대상·마감 시각·최소 시간·요일·켜짐 여부를 비교한다. 평가하는 사이에 hub가 규칙을
        고쳤다면 낡은 조건의 판단으로 오늘 기록을 남기거나(새 조건의 알림을 막는다), 꺼진 규칙의 알림을 띄우지 않게 하려는 것이다. 이때는 아무것도 적지 않는다 —
        다음 확인에서 바뀐 규칙으로 다시 평가한다.

        지난 기록은 쌓이지 않게 30일이 지난 것을 함께 지운다.
        """
        with self._write():
            current = self.get_alert(alert_id)
            if current is None:
                return False  # 그새 규칙이 지워졌다
            if evaluated is not None and (
                (current.target_process, current.deadline, current.min_minutes, current.weekdays, current.enabled)
                != (evaluated.target_process, evaluated.deadline, evaluated.min_minutes, evaluated.weekdays, evaluated.enabled)
            ):
                return False
            inserted = self._conn.execute(
                "INSERT OR IGNORE INTO goal_alert_log (alert_id, day, fired_at) VALUES (?, ?, ?)",
                (alert_id, day.isoformat(), self._timestamp()),
            ).rowcount
            self._conn.execute("DELETE FROM goal_alert_log WHERE day < ?", ((day - timedelta(days=30)).isoformat(),))
        return inserted == 1

    def _schedule_from_row(self, row: tuple[Any, ...]) -> ReportSchedule:
        goal_id, enabled, frequency, weekday, day_of_month, send_time, created, updated = row
        return ReportSchedule(goal_id, bool(enabled), frequency, weekday, day_of_month, send_time, created, updated)

    _SCHEDULE_COLUMNS = "goal_id, enabled, frequency, weekday, day_of_month, send_time, created_at, updated_at"

    def report_schedule(self, goal_id: int) -> ReportSchedule | None:
        """목표의 보고서 일정(없으면 None)."""
        row = self._conn.execute(
            f"SELECT {self._SCHEDULE_COLUMNS} FROM goal_report_schedules WHERE goal_id = ?", (goal_id,)
        ).fetchone()
        return None if row is None else self._schedule_from_row(row)

    def set_report_schedule(
        self, goal_id: int, *, enabled: Any, frequency: Any, weekday: Any, day_of_month: Any, send_time: Any
    ) -> ReportSchedule:
        """목표의 보고서 일정을 만들거나 통째로 바꾼다. 입력 오류는 GoalValidationError, 없는 목표는 GoalNotFoundError."""
        spec: ScheduleSpec = validate_schedule(
            enabled=enabled, frequency=frequency, weekday=weekday, day_of_month=day_of_month, send_time=send_time
        )
        with self._write():
            if self._conn.execute("SELECT 1 FROM goals WHERE id = ?", (goal_id,)).fetchone() is None:
                raise GoalNotFoundError(goal_id)
            now = self._timestamp()
            self._conn.execute(
                "INSERT INTO goal_report_schedules (goal_id, enabled, frequency, weekday, day_of_month, send_time, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(goal_id) DO UPDATE SET enabled = excluded.enabled, frequency = excluded.frequency, "
                "weekday = excluded.weekday, day_of_month = excluded.day_of_month, send_time = excluded.send_time, "
                "updated_at = excluded.updated_at",
                (goal_id, int(spec.enabled), spec.frequency, spec.weekday, spec.day_of_month, spec.send_time, now, now),
            )
            saved = self.report_schedule(goal_id)
        assert saved is not None
        return saved

    def clear_report_schedules(self) -> int:
        """이 PC의 보고서 일정을 모두 지운다(서버 구독으로 옮긴 뒤 — docs/server.md). 지운 수를 돌려준다."""
        with self._write():
            return self._conn.execute("DELETE FROM goal_report_schedules").rowcount

    def delete_report_schedule(self, goal_id: int) -> None:
        """목표의 보고서 일정을 지운다. 일정이 없으면 GoalNotFoundError."""
        with self._write():
            if self._conn.execute("DELETE FROM goal_report_schedules WHERE goal_id = ?", (goal_id,)).rowcount == 0:
                raise GoalNotFoundError(goal_id)

    # --- 하루 보고서(docs/goals.md "하루 보고서") ---
    # 이 PC에만 저장된다(서버로 보내지 않는다). 작성한 보고서는 바꾸지 않는다 — 바꿀 수 있는 것은 회고와 알린 시각(처음 한 번)뿐이다.

    def report_settings(self) -> ReportSettings:
        """앱 전체의 보고서 알림 설정. 한 번도 정하지 않았으면 기본값(켜짐, 09:00, updated_at None)."""
        row = self._conn.execute("SELECT enabled, send_time, updated_at FROM daily_report_settings WHERE id = 1").fetchone()
        if row is None:
            return DEFAULT_SETTINGS
        enabled, send_time, updated_at = row
        return ReportSettings(bool(enabled), send_time, updated_at)

    def set_report_settings(self, *, enabled: Any, send_time: Any) -> ReportSettings:
        """보고서 알림을 켜고 끄거나 받을 시각을 바꾼다(아무 시각이나). 입력 오류는 GoalValidationError."""
        spec = validate_settings(enabled=enabled, send_time=send_time)
        with self._write():
            # 지금과 같은 값(처음이면 기본값)이면 적지 않는다 — updated_at이 바뀌면 받을 시각이 지난 날의 알림이 건너뛰어진다.
            current = self.report_settings()
            if (current.enabled, current.send_time) != (spec.enabled, spec.send_time):
                self._conn.execute(
                    "INSERT INTO daily_report_settings (id, enabled, send_time, updated_at) VALUES (1, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET enabled = excluded.enabled, send_time = excluded.send_time, updated_at = excluded.updated_at",
                    (int(spec.enabled), spec.send_time, self._timestamp()),
                )
        return self.report_settings()

    def daily_report(self, day: date) -> DailyReport | None:
        """그날의 보고서(작성하지 않았으면 None)."""
        row = self._conn.execute(
            "SELECT written_at, notified_at, reflection, reflection_updated_at FROM daily_reports WHERE day = ?", (day.isoformat(),)
        ).fetchone()
        if row is None:
            return None
        written_at, notified_at, reflection, reflection_updated_at = row
        goal_rows = self._conn.execute(
            "SELECT goal_id, goal_name, minutes, target_minutes, streak, links FROM daily_report_goals WHERE day = ? ORDER BY position",
            (day.isoformat(),),
        ).fetchall()
        goals = tuple(
            ReportGoal(goal_id, name, minutes, target, streak, tuple((link_name, link_minutes) for link_name, link_minutes in json.loads(links)))
            for goal_id, name, minutes, target, streak, links in goal_rows
        )
        return DailyReport(day, written_at, notified_at, reflection, reflection_updated_at, goals)

    def write_daily_report(self, day: date, goals: Sequence[ReportGoal]) -> DailyReport:
        """그날의 보고서를 작성한다 — **한 번만**. 이미 있으면 아무것도 바꾸지 않고 있는 것을 돌려준다(먼저 작성한 쪽이 이긴다).

        notifier(받을 시각)와 hub(열 때)가 같은 날을 동시에 작성해도 한 트랜잭션 안에서 있는지 보고 쓰므로 하나만 남는다.
        goals는 보고서에 실을 순서대로다. 빈 목록도 받지만, 작성하는 쪽(`reports.write_report`)은 들어갈 목표가 없으면 부르지 않는다.
        """
        ids = [goal.goal_id for goal in goals]
        if len(set(ids)) != len(ids):
            raise ValueError("한 보고서에 같은 목표가 두 번 있다")
        with self._write():
            exists = self._conn.execute("SELECT 1 FROM daily_reports WHERE day = ?", (day.isoformat(),)).fetchone()
            if exists is None:
                self._conn.execute("INSERT INTO daily_reports (day, written_at) VALUES (?, ?)", (day.isoformat(), self._timestamp()))
                self._conn.executemany(
                    "INSERT INTO daily_report_goals (day, goal_id, position, goal_name, minutes, target_minutes, streak, links) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            day.isoformat(), goal.goal_id, position, goal.goal_name, goal.minutes, goal.target_minutes, goal.streak,
                            json.dumps([[name, minutes] for name, minutes in goal.links], ensure_ascii=False),
                        )
                        for position, goal in enumerate(goals)
                    ],
                )
        written = self.daily_report(day)
        assert written is not None
        return written

    def mark_report_notified(self, day: date, settings: ReportSettings) -> bool:
        """그날의 보고서를 알렸다고 **먼저** 적는다. 처음 적으면 True — 호출부는 True일 때만 토스트를 띄운다(실패해도 그날은 다시 알리지 않는다).

        settings는 호출부가 알릴지 판단한 설정이다. 보고서를 작성하는 사이에 사용자가 알림을 끄거나 시각을 바꿨으면 적지 않는다(옛 설정으로 띄우지 않게).
        보고서가 없거나, 이미 알렸거나, 설정이 바뀌었으면 False.
        """
        with self._write():
            if self.report_settings() != settings:
                return False
            changed = self._conn.execute(
                "UPDATE daily_reports SET notified_at = ? WHERE day = ? AND notified_at IS NULL", (self._timestamp(), day.isoformat())
            ).rowcount
        return changed == 1

    def set_reflection(self, day: date, reflection: Any) -> DailyReport:
        """그날 보고서의 회고를 쓰거나 고치거나 지운다(빈 글 = 지움). 보고서가 없으면 LookupError, 입력 오류는 GoalValidationError."""
        text = validate_reflection(reflection)
        with self._write():
            changed = self._conn.execute(
                "UPDATE daily_reports SET reflection = ?, reflection_updated_at = ? WHERE day = ?",
                (text, self._timestamp(), day.isoformat()),
            ).rowcount
            if changed == 0:
                raise LookupError(f"{day.isoformat()}의 보고서가 없어요.")
        saved = self.daily_report(day)
        assert saved is not None
        return saved

    # --- 서버와의 연결(docs/account-and-sync.md) ---
    # 아래 메서드는 동기화(goalsync)와 hub의 확인 창이 쓴다. 서버로 가는 칸(이름·목표 시간·요일)만 다루고,
    # 프로세스·사이트 연결은 건드리지 않는다.

    def _read_generation(self) -> int:
        raw = self._get_meta(META_GENERATION)
        try:
            return int(raw) if raw is not None else 0
        except ValueError:
            return 0

    def generation(self) -> int:
        """동기화 세대(계정 정리마다 올라간다). 에이전트는 주기 시작 때 읽어 두고 쓸 때마다 `expect_generation`으로 확인시킨다."""
        return self._read_generation()

    def _next_id(self, table: str) -> int:
        """_ID_SOURCES의 이름(목표·알림 규칙·할 일)에 줄 새 번호를 받는다 — 지운 번호를 다시 주지 않는다(`id_counters`). 쓰기 트랜잭션 안에서만 부른다."""
        # 마지막으로 준 번호와 지금 남은 번호·지난 기록의 번호 중 가장 큰 것 다음이다 — 카운터 줄이 아직 없는 옛 파일에서도
        # 지운 목표의 남은 기록(스냅샷·보고서)과 겹치지 않는다.
        if table not in _ID_SOURCES:
            raise ValueError(f"번호를 받지 않는 이름이에요: {table!r}")
        sources = _ID_SOURCES[table]
        counter = self._conn.execute("SELECT last_id FROM id_counters WHERE name = ?", (table,)).fetchone()
        highest = counter[0] if counter else 0
        for source, column in sources:
            (used,) = self._conn.execute(f"SELECT MAX({column}) FROM {source}").fetchone()
            highest = max(highest, used or 0)
        next_id = highest + 1
        self._conn.execute(
            "INSERT INTO id_counters (name, last_id) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET last_id = excluded.last_id",
            (table, next_id),
        )
        return next_id

    def _get_meta(self, key: str) -> str | None:
        row = self._conn.execute("SELECT value FROM sync_meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def get_meta(self, key: str) -> str | None:
        """동기화 보조 값(sync_meta). 없으면 None."""
        return self._get_meta(key)

    def set_meta(self, key: str, value: str, *, expect_generation: int | None = None) -> None:
        """동기화 보조 값을 저장한다(이미 있으면 바꾼다)."""
        with self._write(expect_generation):
            self._conn.execute(
                "INSERT INTO sync_meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def sync_links(self) -> list[SyncLink]:
        """목표마다의 서버 연결 상태(목표 id 순)."""
        rows = self._conn.execute(
            "SELECT id, sync_state, remote_id, remote_revision, dirty FROM goals ORDER BY id"
        ).fetchall()
        return [SyncLink(goal_id, state, remote_id, revision, bool(dirty)) for goal_id, state, remote_id, revision, dirty in rows]

    def _require_goal(self, goal_id: int) -> None:
        if self._conn.execute("SELECT 1 FROM goals WHERE id = ?", (goal_id,)).fetchone() is None:
            raise GoalNotFoundError(goal_id)

    def set_sync_state(self, goal_id: int, state: str, *, expect_generation: int | None = None) -> None:
        """아직 서버와 연결되지 않은 목표의 동기화 선택(`sync`: 올리기, `local_only`: 올리지 않기, `ask`: 다시 묻기).

        이미 연결된 목표의 상태는 바꾸지 않는다(연결을 끊으려면 unlink). 없는 id면 GoalNotFoundError.
        """
        if state not in SYNC_STATES:
            raise ValueError(f"알 수 없는 동기화 상태예요: {state!r}")
        with self._write(expect_generation):
            self._require_goal(goal_id)
            changed = self._conn.execute(
                "UPDATE goals SET sync_state = ? WHERE id = ? AND remote_id IS NULL", (state, goal_id)
            ).rowcount
            if changed and state == "local_only":
                for listener in self._goal_listeners:
                    listener.goal_became_local_only(goal_id)

    def link_remote(self, goal_id: int, remote_id: str, revision: int, *, expect_generation: int | None = None) -> None:
        """목표를 서버의 목표와 연결하고 동기화 상태로 둔다(밀린 수정 표시는 지운다)."""
        with self._write(expect_generation):
            self._require_goal(goal_id)
            self._conn.execute(
                "UPDATE goals SET remote_id = ?, remote_revision = ?, sync_state = 'sync', dirty = 0 WHERE id = ?",
                (remote_id, revision, goal_id),
            )

    def mark_pushed(
        self, goal_id: int, revision: int, *, sent: Goal | None = None, expect_generation: int | None = None
    ) -> None:
        """서버에 수정을 보냈다: 서버가 돌려준 revision을 적고 밀린 수정 표시를 지운다.

        sent(보낸 목표 값)를 주면 **지금 저장된 값이 보낸 값과 같을 때만** 표시를 지운다 — 응답을 기다리는 사이에 이 PC에서 다시 고쳤다면
        그 수정은 아직 서버에 가지 않았으므로 표시를 남겨 다음 주기에 보낸다(revision은 서버의 최신으로 적는다). 비교는 서버가 아는 칸 전부다.
        """
        with self._write(expect_generation):
            if sent is None:
                self._conn.execute("UPDATE goals SET remote_revision = ?, dirty = 0 WHERE id = ?", (revision, goal_id))
                return
            self._conn.execute(
                "UPDATE goals SET remote_revision = ?, dirty = CASE WHEN name = ? AND daily_target_minutes = ? AND weekdays = ? "
                "AND start_date IS ? AND end_date IS ? THEN 0 ELSE dirty END WHERE id = ?",
                (
                    revision,
                    sent.name,
                    sent.daily_target_minutes,
                    _weekday_mask(frozenset(sent.weekdays)),
                    _iso(sent.start_date),
                    _iso(sent.end_date),
                    goal_id,
                ),
            )

    def unlink(self, goal_id: int, *, expect_generation: int | None = None) -> None:
        """서버와의 연결을 끊고 이 PC에만 두는 목표로 만든다(프로세스 연결은 그대로)."""
        with self._write(expect_generation):
            self._conn.execute(
                "UPDATE goals SET remote_id = NULL, remote_revision = NULL, sync_state = 'local_only', dirty = 0 "
                "WHERE id = ?",
                (goal_id,),
            )
            for listener in self._goal_listeners:
                listener.goal_became_local_only(goal_id)

    def apply_remote(
        self,
        goal_id: int,
        *,
        name: str,
        daily_target_minutes: int,
        weekdays: Collection[int],
        revision: int,
        start_date: str | None = None,
        end_date: str | None = None,
        expect_generation: int | None = None,
    ) -> bool:
        """서버의 값(이름·목표 시간·요일·기간)으로 이 목표를 맞춘다. 프로세스·사이트 연결은 그대로다. 맞췄으면 True.

        이 PC에서 고쳐 아직 서버에 보내지 않은 목표(dirty)면 **아무것도 바꾸지 않고 False** — 호출부가 연결 목록을 읽은 뒤에 사용자가 고쳤을
        수 있다. 확인과 저장은 같은 트랜잭션이다. 이 PC의 수정은 다음 주기에 서버의 최신 revision 위로 올라간다.

        서버의 값이 이 PC의 규칙에 맞지 않거나(목표 시간·요일) 같은 이름의 다른 목표가 이미 있으면 그 칸을 짚어 GoalValidationError를
        올린다(이름은 목표마다 하나뿐이다). 검사는 저장 전에 하므로 아무것도 바뀌지 않는다.
        """
        errors = _remote_value_errors(daily_target_minutes, weekdays)
        start, end = _remote_period(start_date, end_date, errors)
        if errors:
            raise GoalValidationError(errors)
        mask = _weekday_mask(frozenset(weekdays))
        with self._write(expect_generation):
            self._require_goal(goal_id)
            (dirty,) = self._conn.execute("SELECT dirty FROM goals WHERE id = ?", (goal_id,)).fetchone()
            if dirty:
                return False
            self._freeze_past_days()
            try:
                self._conn.execute(
                    "UPDATE goals SET name = ?, name_key = ?, daily_target_minutes = ?, weekdays = ?, start_date = ?, end_date = ?, "
                    "remote_revision = ?, dirty = 0, updated_at = ?, revision = revision + 1 WHERE id = ?",
                    (name, name_key(name), daily_target_minutes, mask, start, end, revision, self._timestamp(), goal_id),
                )
            except sqlite3.IntegrityError as error:
                raise GoalValidationError(_integrity_errors(error)) from None
            self._snapshot_after_change()
        return True

    def create_from_remote(
        self,
        *,
        remote_id: str,
        name: str,
        daily_target_minutes: int,
        weekdays: Collection[int],
        revision: int,
        start_date: str | None = None,
        end_date: str | None = None,
        expect_generation: int | None = None,
    ) -> Goal:
        """서버에만 있던 목표를 이 PC에 만든다(프로세스·사이트 연결은 비어 있다). 서버 값이 규칙에 맞지 않거나 이름이 겹치거나
        개수 상한을 넘으면 GoalValidationError."""
        errors = _remote_value_errors(daily_target_minutes, weekdays)
        start, end = _remote_period(start_date, end_date, errors)
        if errors:
            raise GoalValidationError(errors)
        with self._write(expect_generation):
            (count,) = self._conn.execute("SELECT COUNT(*) FROM goals").fetchone()
            if count >= MAX_GOALS:
                raise GoalValidationError([FieldError("goals", "too_many", f"목표는 {MAX_GOALS}개까지 만들 수 있어요.")])
            self._freeze_past_days()
            now = self._timestamp()
            try:
                goal_id = self._next_id("goals")
                self._conn.execute(
                    "INSERT INTO goals (id, name, name_key, daily_target_minutes, weekdays, start_date, end_date, created_at, updated_at, "
                    "remote_id, remote_revision, sync_state) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'sync')",
                    (goal_id, name, name_key(name), daily_target_minutes, _weekday_mask(frozenset(weekdays)), start, end, now, now, remote_id, revision),
                )
            except sqlite3.IntegrityError as error:
                raise GoalValidationError(_integrity_errors(error)) from None
            self._snapshot_after_change()
            created = self.get(goal_id)
        assert created is not None
        return created

    def pending_deletions(self) -> list[str]:
        """서버에 아직 알리지 못한 삭제(서버 목표 ID)."""
        return [row[0] for row in self._conn.execute("SELECT remote_id FROM sync_deletions ORDER BY remote_id")]

    def clear_deletion(self, remote_id: str, *, expect_generation: int | None = None) -> None:
        """서버에 삭제를 알렸다(또는 서버에 이미 없다)."""
        with self._write(expect_generation):
            self._conn.execute("DELETE FROM sync_deletions WHERE remote_id = ?", (remote_id,))

    def reset_sync(self) -> None:
        """서버와의 연결을 모두 끊는다(계정이 바뀌었을 때): 목표는 모두 `ask`·연결 없음이 되고, 보내지 못한 삭제와 동기화
        설정도 지운다. 이전 계정의 목표가 다른 계정에 올라가지 않게 한다. 프로세스·사이트 연결은 그대로다. 동기화 세대는 올라가고
        이 PC의 기기 ID는 남는다."""
        with self._write():
            generation = self._read_generation()
            device_id = self._get_meta(META_DEVICE_ID)
            self._conn.execute(
                "UPDATE goals SET remote_id = NULL, remote_revision = NULL, sync_state = 'ask', dirty = 0"
            )
            self._conn.execute("DELETE FROM sync_deletions")
            self._conn.execute("DELETE FROM sync_meta")
            # 세대는 올리고, 이 PC의 기기 ID는 남긴다(계정이 바뀌어도 같은 기기다). 세대가 올라가면 정리 전에 시작한 에이전트
            # 주기의 쓰기(연결 저장, 상태 기록)는 거절된다.
            self._conn.execute("INSERT INTO sync_meta (key, value) VALUES (?, ?)", (META_GENERATION, str(generation + 1)))
            if device_id is not None:
                self._conn.execute("INSERT INTO sync_meta (key, value) VALUES (?, ?)", (META_DEVICE_ID, device_id))

    @staticmethod
    def _require_today(start_date: Any, end_date: Any, today: date | None) -> None:
        """기간을 정했는데 today를 주지 않으면 ValueError — 오늘 이후인지 확인할 수 없는 호출은 호출부의 실수다."""
        if (start_date is not None or end_date is not None) and today is None:
            raise ValueError("기간(start_date·end_date)을 정하려면 today(이 PC의 로컬 날짜)가 필요해요.")
        if today is not None and (not isinstance(today, date) or isinstance(today, datetime)):
            raise ValueError("today는 날짜(date)여야 해요.")

    @staticmethod
    def _validate(
        name: Any,
        daily_target_minutes: Any,
        weekdays: Any,
        processes: Any,
        sites: Any,
        known_processes: Collection[str] | None,
        known_sites: Collection[tuple[str, str]] | None,
        known_browsers: Collection[str] | None,
        *,
        start_date: Any = None,
        end_date: Any = None,
        today: date | None = None,
        current_period: tuple[date | None, date | None] = (None, None),
        link_minutes: Any = (),
    ) -> tuple[GoalSpec | None, list[FieldError]]:
        """입력 형식 검증. 통과하면 (GoalSpec, []), 실패하면 (None, 오류들) — 충돌 검사와 합쳐 알리려고 예외 대신 돌려준다."""
        try:
            return (
                validate_goal(
                    name=name,
                    daily_target_minutes=daily_target_minutes,
                    weekdays=weekdays,
                    processes=processes,
                    sites=sites,
                    known_processes=known_processes,
                    known_sites=known_sites,
                    known_browsers=known_browsers,
                    start_date=start_date,
                    end_date=end_date,
                    today=today,
                    current_period=current_period,
                    link_minutes=link_minutes,
                ),
                [],
            )
        except GoalValidationError as error:
            return None, list(error.errors)

    def _kept_link_minutes(self, goal_id: int, spec: GoalSpec) -> tuple[tuple[str, str, int], ...]:
        """(트랜잭션 안, 연결을 다시 쓰기 전) 지금 정해 둔 하루 분 중 새 입력에도 남는 연결의 것 — 하루 분을 주지 않은 수정이 그대로 두는 값."""
        remaining = {(_KIND_PROCESS, key) for _, key in spec.processes} | {(_KIND_SITE, key) for _, key in spec.sites}
        rows = self._conn.execute(
            "SELECT kind, name_key, daily_minutes FROM goal_targets WHERE goal_id = ? AND daily_minutes IS NOT NULL", (goal_id,)
        ).fetchall()
        return tuple(sorted((kind, key, minutes) for kind, key, minutes in rows if (kind, key) in remaining))

    def _insert_targets(self, goal_id: int, spec: GoalSpec) -> None:
        """목표의 연결 프로세스와 사이트를 하루 분과 함께 저장한다."""
        minutes = {(kind, key): value for kind, key, value in spec.link_minutes}
        self._conn.executemany(
            "INSERT INTO goal_targets (goal_id, kind, name, name_key, daily_minutes) VALUES (?, ?, ?, ?, ?)",
            [(goal_id, _KIND_PROCESS, name, key, minutes.get((_KIND_PROCESS, key))) for name, key in spec.processes]
            + [(goal_id, _KIND_SITE, _site_name(site), key, minutes.get((_KIND_SITE, key))) for site, key in spec.sites],
        )

    def _conflicts(
        self,
        raw_name: Any,
        raw_processes: Any,
        raw_sites: Any,
        spec: GoalSpec | None,
        format_errors: list[FieldError],
        *,
        exclude_id: int | None,
    ) -> list[FieldError]:
        """다른 목표와 겹치는 것(같은 이름, 이미 다른 목표에 연결된 프로세스)을 오류로 모은다.

        형식 검증을 통과했으면 그 값을, 실패했으면 형식이 맞는 부분만(usable_keys) 확인해서 형식 오류와
        충돌을 같이 알릴 수 있게 한다.
        """
        if spec is not None:
            key, pairs, site_pairs = spec.name_key, list(spec.processes), list(spec.sites)
        else:
            key, pairs = usable_keys(raw_name, raw_processes, format_errors)
            site_pairs = usable_sites(raw_sites, format_errors)
        errors: list[FieldError] = []
        exclude = -1 if exclude_id is None else exclude_id
        if (
            key is not None
            and self._conn.execute(
                "SELECT 1 FROM goals WHERE name_key = ? AND id != ?", (key, exclude)
            ).fetchone()
        ):
            errors.append(FieldError("name", "duplicate", "같은 이름의 목표가 이미 있어요."))

        linked: list[str] = []
        for name, process in pairs:
            row = self._conn.execute(
                "SELECT goals.name FROM goal_targets JOIN goals ON goals.id = goal_targets.goal_id "
                "WHERE goal_targets.kind = ? AND goal_targets.name_key = ? AND goal_targets.goal_id != ?",
                (_KIND_PROCESS, process, exclude),
            ).fetchone()
            if row:
                linked.append(f"`{name}`(`{row[0]}` 목표)")
        if linked:
            errors.append(
                FieldError(
                    "processes",
                    "already_linked",
                    "이미 다른 목표에 연결된 프로세스예요: " + ", ".join(linked),
                )
            )

        # 브라우저 전체(프로세스)와 그 안의 사이트는 같은 시간을 두 번 세게 되므로, 서로 다른 목표에도 나눠 연결할 수 없다.
        for name, process in pairs:
            row = self._conn.execute(
                "SELECT goals.name FROM goal_targets JOIN goals ON goals.id = goal_targets.goal_id "
                "WHERE goal_targets.kind = ? AND substr(goal_targets.name_key, 1, ?) = ? AND goal_targets.goal_id != ?",
                (_KIND_SITE, len(process) + 1, process + "/", exclude),
            ).fetchone()
            if row:
                errors.append(
                    FieldError(
                        "processes",
                        "overlaps_site",
                        f"`{name}` 안의 사이트가 `{row[0]}` 목표에 연결돼 있어 브라우저 전체를 연결할 수 없어요.",
                    )
                )
        linked_sites: list[str] = []
        for site, key in site_pairs:
            row = self._conn.execute(
                "SELECT goals.name FROM goal_targets JOIN goals ON goals.id = goal_targets.goal_id "
                "WHERE goal_targets.kind = ? AND goal_targets.name_key = ? AND goal_targets.goal_id != ?",
                (_KIND_SITE, key, exclude),
            ).fetchone()
            if row:
                linked_sites.append(f"`{site.domain}`(`{row[0]}` 목표)")
            row = self._conn.execute(
                "SELECT goals.name FROM goal_targets JOIN goals ON goals.id = goal_targets.goal_id "
                "WHERE goal_targets.kind = ? AND goal_targets.name_key = ? AND goal_targets.goal_id != ?",
                (_KIND_PROCESS, process_key(site.browser), exclude),
            ).fetchone()
            if row:
                errors.append(
                    FieldError(
                        "sites",
                        "overlaps_process",
                        f"`{site.browser}` 전체가 `{row[0]}` 목표에 연결돼 있어 그 안의 `{site.domain}`은 따로 연결할 수 없어요.",
                    )
                )
        if linked_sites:
            errors.append(
                FieldError("sites", "already_linked", "이미 다른 목표에 연결된 사이트예요: " + ", ".join(linked_sites))
            )
        return errors

    # --- 하루 스냅샷 ---
    # 목표 설정(이름·목표 시간·요일·기간·연결)을 바꾸는 쓰기는 모두 같은 트랜잭션 안에서 두 가지를 한다(docs/goals.md):
    # 바꾸기 **직전**에 지난 날 중 기록이 없는 날을 그때의 설정으로 메우고(_freeze_past_days), 바꾼 **뒤**에 오늘을 새 설정으로 다시 쓴다
    # (_snapshot_after_change). 마지막으로 바꾼 뒤의 날은 기록이 없어도 지금 설정이 곧 그날의 설정이라(goals.targets가 그렇게 읽는다)
    # 하루마다 따로 기록할 필요가 없다 — 앱이 꺼져 있던 날도 다음에 바꿀 때 정확히 메워진다.

    def _local_today(self) -> date:
        """이 PC의 로컬 날짜(시계는 주입한 now). 하루 스냅샷의 "오늘"이다."""
        return self._now().astimezone().date()

    def _write_snapshot(self, day: date) -> None:
        """(쓰기 트랜잭션 안) day의 스냅샷을 지금 목표 설정으로 다시 쓴다. 그날 적용되지 않는 목표(요일·기간 밖)는 넣지 않는다."""
        key = day.isoformat()
        recorded_at = self._timestamp()
        self._conn.execute("INSERT OR IGNORE INTO goal_snapshot_days (day) VALUES (?)", (key,))
        self._conn.execute("DELETE FROM goal_snapshots WHERE day = ?", (key,))
        self._conn.execute("DELETE FROM goal_day_links WHERE day = ?", (key,))
        for goal in self.list_goals():
            if goal.covers(day):  # 그날의 연결은 요일과 무관하게 남긴다(수행 시간은 쉬는 날의 시간도 센다)
                self._conn.executemany(
                    "INSERT INTO goal_day_links (day, goal_id, kind, name, daily_minutes) VALUES (?, ?, ?, ?, ?)",
                    [(key, goal.id, kind, name, goal.minutes_for(kind, name)) for kind, name in goal.links()],
                )
            if not goal.applies_on(day):  # 요일이 아니거나 기간 밖이면 그날의 목표가 아니다
                continue
            self._conn.execute(
                "INSERT INTO goal_snapshots (day, goal_id, name, daily_target_minutes, recorded_at) VALUES (?, ?, ?, ?, ?)",
                (key, goal.id, goal.name, goal.daily_target_minutes, recorded_at),
            )
            self._conn.executemany(
                "INSERT INTO goal_snapshot_targets (day, goal_id, kind, name) VALUES (?, ?, ?, ?)",
                [(key, goal.id, kind, name) for kind, name in goal.links()],
            )

    def _latest_snapshot_day(self) -> date | None:
        """기록된 가장 늦은 스냅샷 날짜(없으면 None)."""
        (latest,) = self._conn.execute(
            "SELECT MAX(day) FROM (SELECT day FROM goal_snapshot_days UNION ALL SELECT day FROM goal_snapshots)"
        ).fetchone()
        return None if latest is None else date.fromisoformat(latest)

    def snapshot_recorded(self, day: date) -> bool:
        """그날의 스냅샷을 기록했는가. 기록했는데 목록이 비었으면 "그날 적용된 목표가 없었다"는 뜻이다(지금 설정으로 다시 계산하지 않는다)."""
        key = day.isoformat()
        row = self._conn.execute(
            "SELECT EXISTS(SELECT 1 FROM goal_snapshot_days WHERE day = ?) OR EXISTS(SELECT 1 FROM goal_snapshots WHERE day = ?)",
            (key, key),
        ).fetchone()
        return bool(row[0])

    def _freeze_past_days(self, until: date | None = None) -> None:
        """(쓰기 트랜잭션 안, 목표를 바꾸기 직전) 마지막 스냅샷 다음 날부터 어제까지를 **지금(바꾸기 전) 설정**으로 기록한다.

        그 사이에는 목표를 바꾼 적이 없으므로(바꿀 때마다 그날이 기록된다) 지금 설정이 곧 그날들의 설정이다 — 메운 기록은 정확하다.
        스냅샷이 하나도 없으면(이 기능 전의 데이터) 가장 먼저 만든 목표의 날부터 메운다. 그 전의 바뀐 이력은 알 수 없으니 지금 설정이 가장 나은
        추정이고, 지금까지 화면이 보여 주던 값과 같다 — 앞으로 바꿔도 그 날들은 더 바뀌지 않는다.
        """
        today = self._local_today() if until is None else until
        latest = self._latest_snapshot_day()
        if latest is not None:
            day = latest + timedelta(days=1)
        else:
            (earliest,) = self._conn.execute("SELECT MIN(created_at) FROM goals").fetchone()
            if earliest is None:
                return  # 목표가 없었다 — 지난 날에 적용된 목표도 없다
            day = datetime.fromisoformat(earliest).astimezone().date()
        while day < today:
            self._write_snapshot(day)
            day += timedelta(days=1)

    def _snapshot_after_change(self) -> None:
        """(쓰기 트랜잭션 안, 목표를 바꾼 뒤) 오늘의 스냅샷을 새 설정으로 다시 쓴다. 오늘은 그날 안에서 바꿀 때마다 다시 기록되고, 날짜가 지나면 확정된다.

        시계가 뒤로 가서 오늘보다 늦은 날의 기록이 이미 있으면 쓰지 않는다(확정된 날을 덮지 않는다) — 목표 저장 자체는 그대로 성공한다.
        """
        today = self._local_today()
        latest = self._latest_snapshot_day()
        if latest is None or latest <= today:
            self._write_snapshot(today)

    def snapshot_today(self, today: date) -> list[GoalSnapshot]:
        """오늘 적용되는 목표들의 현재 설정을 오늘의 스냅샷으로 기록한다(이미 있으면 덮어쓴다). 목표를 바꾸는 쓰기는 이것을 스스로 하므로
        보통은 부를 일이 없다. 호출부는 "오늘"을 **로컬 시간대**로 정해 넘긴다.

        잘못된 날짜가 확정된 기록을 덮어쓰지 못하게 두 가지를 막는다(ValueError):
        - 이미 기록된 가장 늦은 날짜보다 이른 날짜(지난 날은 확정이다).
        - 시계의 UTC 날짜와 하루를 넘게 차이 나는 날짜(어느 시간대의 "오늘"이어도 UTC 날짜와 하루
          안쪽이므로, 그보다 먼 날짜는 호출부의 실수다).
        """
        if not isinstance(today, date) or isinstance(today, datetime):
            raise ValueError("today는 날짜(date)여야 해요.")
        clock_day = self._now().astimezone(UTC).date()
        if abs((today - clock_day).days) > 1:
            raise ValueError("today가 시계의 날짜와 하루를 넘게 차이 나요. 로컬 날짜를 넘겨 주세요.")
        with self._write():
            latest = self._latest_snapshot_day()
            if latest is not None and today < latest:
                raise ValueError(f"{latest.isoformat()}까지 기록된 스냅샷이 있어 더 이른 날({today.isoformat()})은 바꿀 수 없어요(지난 날은 확정).")
            # 마지막 기록과 오늘 사이의 빈 날을 먼저 메운다 — 오늘을 먼저 쓰면 그 날들은 영영 "기록 없음"으로 남아 나중 설정으로 다시 계산된다.
            self._freeze_past_days(until=today)
            self._write_snapshot(today)
        return self.snapshots(today)

    def day_links(self, day: date) -> dict[int, tuple[tuple[str, ...], tuple[SiteTarget, ...]]] | None:
        """그날 목표마다의 연결(프로세스, 사이트). 그날을 기록하지 않았으면 None — 마지막으로 바꾼 뒤의 날이라 지금 연결이 곧 그날의 연결이다.

        기록한 날에 목표가 없으면(그날 기간 밖이었거나 연결이 없었거나 아직 없던 목표) 그 목표는 그날 센 것이 없다.
        """
        if not self.snapshot_recorded(day):
            return None
        grouped: dict[int, tuple[list[str], list[str]]] = {}
        for goal_id, kind, name in self._conn.execute(
            "SELECT goal_id, kind, name FROM goal_day_links WHERE day = ?", (day.isoformat(),)
        ):
            processes, sites = grouped.setdefault(goal_id, ([], []))
            (processes if kind == _KIND_PROCESS else sites).append(name)
        return {
            goal_id: (_sorted_by_key(processes), _sites_from_names(sites))
            for goal_id, (processes, sites) in grouped.items()
        }

    def snapshots(self, day: date) -> list[GoalSnapshot]:
        """그날의 스냅샷들(목표 id 순). 기록이 없거나 그날 적용된 목표가 없었으면 빈 목록 — 둘은 snapshot_recorded로 가린다.

        연결의 하루 분도 같은 문장으로 읽는다 — 오늘의 기록을 다시 쓰는 중에 읽어도 연결과 하루 분이 서로 다른 설정에서 오지 않는다.
        """
        rows = self._conn.execute(
            "SELECT s.goal_id, s.name, s.daily_target_minutes, t.kind, t.name, l.daily_minutes "
            "FROM goal_snapshots s "
            "LEFT JOIN goal_snapshot_targets t ON t.day = s.day AND t.goal_id = s.goal_id "
            "LEFT JOIN goal_day_links l ON l.day = t.day AND l.goal_id = t.goal_id AND l.kind = t.kind AND l.name = t.name "
            "WHERE s.day = ? ORDER BY s.goal_id",
            (day.isoformat(),),
        ).fetchall()
        grouped: dict[int, tuple[str, int, list[str], list[str], list[LinkMinutes]]] = {}
        for goal_id, name, minutes, kind, target, link_minutes in rows:
            _, _, processes, sites, per_link = grouped.setdefault(goal_id, (name, minutes, [], [], []))
            if kind == _KIND_PROCESS:
                processes.append(target)
            elif kind == _KIND_SITE:
                sites.append(target)
            if kind is not None and link_minutes is not None:
                per_link.append(LinkMinutes(kind, target, link_minutes))
        return [
            GoalSnapshot(
                day=day,
                goal_id=goal_id,
                name=name,
                daily_target_minutes=minutes,
                processes=_sorted_by_key(processes),
                sites=_sites_from_names(sites),
                link_minutes=_sorted_link_minutes(per_link),
            )
            for goal_id, (name, minutes, processes, sites, per_link) in grouped.items()
        ]
