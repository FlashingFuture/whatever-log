"""goals.db의 표와 마이그레이션. 옛 파일은 열 때 차례로 올린다 — 이 코드보다 새 버전의 파일은 거부한다.

규칙은 두 겹으로 지킨다: 입력은 validation이 엄격하게 검증하고, 스키마의 제약(CHECK·UNIQUE)이 마지막 방어선이다.
특히 "한 대상은 하나의 목표에만"은 UNIQUE (kind, name_key)로 막아, 검증을 거치지 않은 경로가 생겨도 지켜진다.
"""

from collections.abc import Mapping

from goals.errors import SchemaVersionError
from goals.links import LINK_KINDS_SQL
from goals.models import SYNC_STATES
from goals.store import tasks
from goals.store.db import GoalsDb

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

_SYNC_STATES_SQL = ", ".join(f"'{state}'" for state in SYNC_STATES)

# 연결 대상의 종류: 프로세스(`이름.exe`)와 사이트(`브라우저/도메인`). 종류 칸을 두되, CHECK로 허용 목록을 닫아
# 두어 모르는 종류가 들어오지 못한다. 사이트의 이름 칸은 `브라우저/도메인`으로 합쳐 저장한다(둘 다 `/`를 가질
# 수 없어 모호하지 않다) — 그래서 UNIQUE (kind, name_key) 하나로 "한 대상은 한 목표에만"이 지켜진다.

_DAILY_MINUTES_COLUMN = "INTEGER CHECK (daily_minutes IS NULL OR (typeof(daily_minutes) = 'integer' AND daily_minutes BETWEEN 1 AND 1440))"

_GOAL_TARGETS_DDL = f"""
CREATE TABLE IF NOT EXISTS goal_targets (
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ({LINK_KINDS_SQL})),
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
    kind TEXT NOT NULL CHECK (kind IN ({LINK_KINDS_SQL})),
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
ID_SOURCES: Mapping[str, tuple[tuple[str, str], ...]] = {
    "goals": (("goals", "id"), ("goal_snapshots", "goal_id"), ("goal_day_links", "goal_id"), ("daily_report_goals", "goal_id")),
    "goal_alerts": (("goal_alerts", "id"), ("goal_alert_log", "alert_id")),
    **tasks.ID_SOURCES,
}


# 숫자 칸의 CHECK는 범위뿐 아니라 저장 타입도 확인한다: SQLite는 INTEGER 열에 1.5 같은 값이 들어오면
# REAL로 그대로 보관해 범위 CHECK를 통과시키고, 읽을 때 정수를 기대하는 코드가 깨진다.
SCHEMA = f"""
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
    kind TEXT NOT NULL CHECK (kind IN ({LINK_KINDS_SQL})),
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

{tasks.SCHEMA}
"""


def prepare(db: GoalsDb) -> None:
    (version,) = db.conn.execute("PRAGMA user_version").fetchone()
    if version > SCHEMA_VERSION:
        raise SchemaVersionError(
            f"goals.db가 더 새로운 버전({version})으로 만들어졌어요. 이 프로그램은 {SCHEMA_VERSION}까지 다뤄요."
        )
    if version == 1:
        _migrate_1_to_2(db)
    if version in (1, 2):
        _migrate_2_to_3(db)
    if 1 <= version <= 4:
        _migrate_4_to_5(db)
    if version == 6:
        _migrate_6_to_7(db)
    if 1 <= version <= 7:
        _migrate_7_to_8(db)
    if 1 <= version <= 8:
        _migrate_8_to_9(db)
    db.conn.executescript(SCHEMA)
    db.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _migrate_1_to_2(db: GoalsDb) -> None:
    """대상 테이블의 종류 CHECK에 `site`를 허용하게 다시 만든다(SQLite는 CHECK를 고칠 수 없다). 한 트랜잭션이다."""
    with db.write():
        for table in ("goal_targets", "goal_snapshot_targets"):
            db.conn.execute(f"ALTER TABLE {table} RENAME TO {table}_v1")
        db.conn.execute(_GOAL_TARGETS_DDL)
        db.conn.execute(_SNAPSHOT_TARGETS_DDL)
        # 칸을 적어 옮긴다 — 지금의 goal_targets에는 1에 없던 칸(하루 분)이 있다.
        for table, columns in (("goal_targets", "goal_id, kind, name, name_key"), ("goal_snapshot_targets", "day, goal_id, kind, name")):
            db.conn.execute(f"INSERT INTO {table} ({columns}) SELECT {columns} FROM {table}_v1")
            db.conn.execute(f"DROP TABLE {table}_v1")


def _migrate_2_to_3(db: GoalsDb) -> None:
    """goals에 서버 연결 칸을 더한다(기존 목표는 `ask`, 연결 없음). 한 트랜잭션이다."""
    columns = {
        "remote_id": "TEXT",
        "remote_revision": "INTEGER",
        "sync_state": f"TEXT NOT NULL DEFAULT 'ask' CHECK (sync_state IN ({_SYNC_STATES_SQL}))",
        "dirty": "INTEGER NOT NULL DEFAULT 0 CHECK (dirty IN (0, 1))",
    }
    with db.write():
        existing = {row[1] for row in db.conn.execute("PRAGMA table_info(goals)")}
        for column, definition in columns.items():
            if column not in existing:  # 이미 있으면(다시 실행된 마이그레이션) 건너뛴다
                db.conn.execute(f"ALTER TABLE goals ADD COLUMN {column} {definition}")


def _migrate_4_to_5(db: GoalsDb) -> None:
    """goals에 기간 칸을 더한다(기존 목표는 기간 없음). 한 트랜잭션이다."""
    columns = {
        "start_date": "TEXT CHECK (start_date IS NULL OR start_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')",
        "end_date": "TEXT CHECK (end_date IS NULL OR end_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')",
    }
    with db.write():
        existing = {row[1] for row in db.conn.execute("PRAGMA table_info(goals)")}
        for column, definition in columns.items():
            if column not in existing:
                db.conn.execute(f"ALTER TABLE goals ADD COLUMN {column} {definition}")


def _migrate_6_to_7(db: GoalsDb) -> None:
    """보고서 칸에서 단계·문장·문장 id 칸을 지운다(보고서는 지표만 담는다). 칸을 지우는 것은 행을 고치는 UPDATE가 아니라 트리거가 막지 않는다. 한 트랜잭션이다."""
    with db.write():
        existing = {row[1] for row in db.conn.execute("PRAGMA table_info(daily_report_goals)")}
        for column in ("tier", "sentence", "template_ids"):
            if column in existing:
                db.conn.execute(f"ALTER TABLE daily_report_goals DROP COLUMN {column}")


def _migrate_7_to_8(db: GoalsDb) -> None:
    """목표·알림 규칙에 판 번호 칸을 더한다(기존 것은 1). 알림 테이블이 아직 없는 옛 파일(4 전)은 뒤의 스키마가 칸째로 만든다. 한 트랜잭션이다."""
    with db.write():
        for table in ("goals", "goal_alerts"):
            existing = {row[1] for row in db.conn.execute(f"PRAGMA table_info({table})")}
            if existing and "revision" not in existing:
                db.conn.execute(f"ALTER TABLE {table} ADD COLUMN revision {_REVISION_COLUMN}")


def _migrate_8_to_9(db: GoalsDb) -> None:
    """연결의 하루 분 칸을 더하고(기존 연결은 없음), id_counters를 이름 CHECK 없이 다시 만든다. 새 표(할 일·연결 체크)는 뒤의 스키마가 만든다.
    칸이나 표가 아직 없는 옛 파일(그 표가 생기기 전)은 뒤의 스키마가 새 모양으로 만든다. 한 트랜잭션이다."""
    with db.write():
        for table in ("goal_targets", "goal_day_links"):
            existing = {row[1] for row in db.conn.execute(f"PRAGMA table_info({table})")}
            if existing and "daily_minutes" not in existing:
                db.conn.execute(f"ALTER TABLE {table} ADD COLUMN daily_minutes {_DAILY_MINUTES_COLUMN}")
        if db.conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'id_counters'").fetchone():
            db.conn.execute("ALTER TABLE id_counters RENAME TO id_counters_v8")
            db.conn.execute(_ID_COUNTERS_DDL)
            db.conn.execute("INSERT INTO id_counters (name, last_id) SELECT name, last_id FROM id_counters_v8")
            db.conn.execute("DROP TABLE id_counters_v8")
