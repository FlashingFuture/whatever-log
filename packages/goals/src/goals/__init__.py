"""목표와 연결 프로세스의 모델·검증·저장.

이 패키지가 "목표가 무엇이고 무엇이 올바른 입력인지"의 유일한 원본이다. 화면은 입력을 받아 보여 줄
뿐이고, hub(/api/goals)와 나중의 전송 에이전트가 같은 코드를 그대로 쓴다. 목표 설정은 이 PC의
goals.db에만 저장되고, 그중 어떤 프로세스가 어느 목표에 속하는지(연결 프로세스)는 서버로 보내지 않는다.
보고서 요청 때 서버로 가는 것은 목표 이름, 설정 목표량, 달성 시간, 달성률뿐이다
(docs/data-handling.md, docs/goals.md).

- models: Goal, GoalSnapshot (읽기 전용 값 객체)
- validation: 입력 검증(엄격). 규칙의 상수도 여기 있다
- store: goals.db(SQLite) 저장소 — CRUD, 하루 스냅샷, 서버 연결 칸(docs/account-and-sync.md)
- progress: 목표별 수행 시간(연결 프로세스의 활성 시간 합)의 정의
- targets: 구간의 목표량(분)과 달성률의 정의 — 달성률의 분모
- links: 연결의 종류(process·site)와 비교 키 — 모든 모듈이 여기서 가져다 쓴다
- tasks: 목표 할 일의 규칙 — 제목·날짜 검사와 그날의 줄 목록(연결 줄·그날 할 일, 완료 판단)
- task_store: 할 일 저장(TaskStore). GoalStore가 `store.tasks`로 만들어 TaskDb 계약과 목표 갈고리(GoalListener)로 잇는다
- errors: 검증·조회 실패
"""

from goals.errors import (
    FieldError,
    GoalNotFoundError,
    GoalValidationError,
    SchemaVersionError,
    StaleRevisionError,
    StaleSyncError,
    TaskNotFoundError,
)
from goals.models import SYNC_STATES, Goal, GoalSnapshot, GoalTask, LinkMinutes, SiteTarget, SyncLink
from goals.alerts import (
    ALERT_MET,
    ALERT_MISSED,
    ALERT_PENDING,
    FREQUENCIES,
    MAX_ALERTS_PER_GOAL,
    AlertState,
    DueAlert,
    GoalAlert,
    ReportSchedule,
    alert_states,
    due_alerts,
)
from goals.daily_report import (
    DAY_OFF,
    DAY_OUTSIDE,
    DAY_TARGET,
    DEFAULT_SEND_TIME,
    DEFAULT_SETTINGS,
    EARLIEST_WRITE_TIME,
    MAX_REFLECTION_LENGTH,
    REPORT_LOOKBACK_DAYS,
    STREAK_MET,
    STREAK_MISSED,
    STREAK_SKIP,
    STREAK_STOP,
    DailyReport,
    ReportDay,
    ReportGoal,
    ReportSettings,
    count_streak,
)
from goals.progress import (
    GoalProgress,
    ProcessTime,
    ProgressSummary,
    SiteTime,
    TopTarget,
    compute_progress,
    compute_progress_by_segments,
    compute_progress_per_goal,
    period_window,
)
from goals import sync_status
from goals.store import META_ACCOUNT_EMAIL, META_DEVICE_ID, META_GENERATION, META_SYNC_ENABLED, GoalListener, GoalStore
from goals.task_store import TaskDb, TaskStore
from goals.links import KIND_PROCESS, KIND_SITE, LINK_KINDS, link_name_key
from goals.tasks import (
    DONE_AUTO,
    DONE_MANUAL,
    ITEM_PROCESS,
    ITEM_SITE,
    ITEM_TASK,
    MAX_TASKS_PER_DAY,
    TASK_DAYS_AHEAD,
    TITLE_MAX_CHARS,
    DayItem,
    day_items,
    task_counts,
)
from goals.targets import (
    counting_segments,
    days_between,
    goals_counting_on,
    goals_for_day,
    local_midnight,
    local_time,
    period_target_minutes,
    report_day,
)
from goals.validation import (
    MAX_GOALS,
    MAX_PROCESSES_PER_GOAL,
    MAX_SITES_PER_GOAL,
    is_valid_domain,
    is_valid_process_name,
    process_key,
    site_key,
    validate_goal,
)

__all__ = [
    "DAY_OFF",
    "DAY_OUTSIDE",
    "DAY_TARGET",
    "DEFAULT_SEND_TIME",
    "DEFAULT_SETTINGS",
    "EARLIEST_WRITE_TIME",
    "MAX_REFLECTION_LENGTH",
    "REPORT_LOOKBACK_DAYS",
    "STREAK_MET",
    "STREAK_MISSED",
    "STREAK_SKIP",
    "STREAK_STOP",
    "DailyReport",
    "ReportDay",
    "ReportGoal",
    "ReportSettings",
    "count_streak",
    "report_day",
    "ALERT_MET",
    "ALERT_MISSED",
    "ALERT_PENDING",
    "FREQUENCIES",
    "MAX_ALERTS_PER_GOAL",
    "AlertState",
    "DueAlert",
    "GoalAlert",
    "ReportSchedule",
    "alert_states",
    "due_alerts",
    "MAX_GOALS",
    "MAX_PROCESSES_PER_GOAL",
    "MAX_SITES_PER_GOAL",
    "META_ACCOUNT_EMAIL",
    "META_DEVICE_ID",
    "META_GENERATION",
    "META_SYNC_ENABLED",
    "SYNC_STATES",
    "FieldError",
    "Goal",
    "GoalNotFoundError",
    "GoalProgress",
    "GoalSnapshot",
    "GoalStore",
    "GoalValidationError",
    "ProcessTime",
    "ProgressSummary",
    "SchemaVersionError",
    "StaleRevisionError",
    "StaleSyncError",
    "SiteTarget",
    "SiteTime",
    "SyncLink",
    "TopTarget",
    "DONE_AUTO",
    "DONE_MANUAL",
    "ITEM_PROCESS",
    "ITEM_SITE",
    "ITEM_TASK",
    "MAX_TASKS_PER_DAY",
    "TASK_DAYS_AHEAD",
    "TITLE_MAX_CHARS",
    "DayItem",
    "GoalTask",
    "LinkMinutes",
    "TaskNotFoundError",
    "GoalListener",
    "TaskDb",
    "TaskStore",
    "KIND_PROCESS",
    "KIND_SITE",
    "LINK_KINDS",
    "link_name_key",
    "day_items",
    "task_counts",
    "process_key",
    "sync_status",
    "compute_progress",
    "compute_progress_by_segments",
    "compute_progress_per_goal",
    "counting_segments",
    "goals_counting_on",
    "local_midnight",
    "local_time",
    "period_window",
    "days_between",
    "goals_for_day",
    "period_target_minutes",
    "is_valid_domain",
    "is_valid_process_name",
    "site_key",
    "validate_goal",
]
