"""hub가 화면과 주고받는 JSON의 모양 — 원본은 여기 한 곳이다.

화면의 TS 선언(`apps/ui/src/api/types.ts`)은 이 파일에서 만든다(`uv run python -m hubapi --write`). hub는 경로 표의 줄마다 답하는 모양을 적고,
hub의 시험은 실제로 보낸 응답이 그 모양인지 본다(`hubapi.conformance`). 값은 모두 초 단위, 시각은 ISO 8601 문자열이다.

칸 아래의 문자열은 그 칸의 설명이다(TS 선언의 주석이 된다). 순서도 TS 선언에 그대로 옮겨진다.
"""

from typing import Literal, NotRequired, TypedDict

# --- 사용량 ---


class ProcessUsage(TypedDict):
    process: str
    active_seconds: float
    idle_seconds: float
    background_seconds: float
    total_seconds: float


class SiteUsage(TypedDict):
    """사이트(도메인) 하나의 사용 시간. 사이트는 foreground일 때만 알 수 있어 background가 없다."""

    domain: str
    active_seconds: float
    idle_seconds: float
    total_seconds: float


class SiteRangeUsage(TypedDict):
    start: str
    end: str
    by_site: list[SiteUsage]


class TopProcess(TypedDict):
    """집중 시간이 가장 긴 프로세스."""

    process: str
    active_seconds: float


class RangeSummary(TypedDict):
    """구간 전체의 요약. 서버(packages/aggregation)가 계산한 값을 그대로 보여 준다 — "총 사용 시간"이
    무엇의 합인지 같은 정의를 화면이 다시 계산하면 목표 달성률·보고서와 갈라질 수 있다."""

    active_seconds: float
    """집중(active) 시간의 합."""
    idle_seconds: float
    top: TopProcess | None
    """집중 시간이 가장 긴 프로세스(전부 0이면 null)."""


class RangeUsage(TypedDict):
    start: str
    end: str
    by_process: list[ProcessUsage]
    summary: RangeSummary


class BucketUsage(TypedDict):
    """한 프로세스의 칸 하나(시간 하나, 날짜 하나)의 사용 시간."""

    start: str
    end: str
    active_seconds: float
    idle_seconds: float
    background_seconds: float
    total_seconds: float


class ProcessSeries(TypedDict):
    process: str
    buckets: list[BucketUsage]


class TrackedProcesses(TypedDict):
    """목표에 연결할 수 있는 프로세스 이름들(`GET /api/processes` — 기록된 것 중 연결할 수 있는 것)."""

    processes: list[str]


class BrowserList(TypedDict):
    """사이트를 따로 집계하는 브라우저의 프로세스 이름들(`GET /api/browsers`)."""

    browsers: list[str]


class Launchable(TypedDict):
    """실행 가능 목록: 실행 단추를 그릴 이름들(`processes`)과, 그중 사용자가 실행 목록에서 숨긴 이름들(`hidden`)."""

    processes: list[str]
    hidden: list[str]


# --- 오류 ---


class FieldError(TypedDict):
    """입력 한 칸의 오류(서버 검증 결과). 화면이 그 칸 옆에 그대로 보여 준다."""

    field: str
    code: str
    message: str


class ApiErrorDetail(TypedDict):
    code: str
    message: str
    """화면이 그대로 보이는 문장(해요체, docs/architecture.md "API 에러 형식")."""
    fields: NotRequired[list[FieldError]]
    """입력 오류일 때 칸별 오류."""


class ApiErrorBody(TypedDict):
    """hub의 실패 응답(2xx가 아닌 JSON 응답 전부). 모양의 원본은 packages/common의 `api_error`다."""

    error: ApiErrorDetail


# --- 목표 ---


class SiteLink(TypedDict):
    """어느 브라우저(프로세스 이름)에서 본 어느 사이트(도메인)인지. 사용 시간이 브라우저별로 따로 집계돼서 둘을 함께 든다."""

    browser: str
    domain: str


class TrackedSites(TypedDict):
    """목표에 연결할 수 있는 사이트들(`GET /api/tracked-sites` — 기록된 것 중 연결할 수 있는 것)."""

    sites: list[SiteLink]


type LinkKind = Literal["process", "site"]
"""연결의 종류: 프로세스, 사이트(이름은 `브라우저/도메인`)."""


class LinkMinutes(TypedDict):
    """연결 하나에 정한 하루 분. 그날 그 대상의 시간이 이만큼 되면 그 연결 줄(할 일)이 저절로 완료된다."""

    kind: LinkKind
    name: str
    """프로세스 이름이나 사이트의 `브라우저/도메인`."""
    minutes: int


class LinkMinutesInput(TypedDict):
    kind: str
    name: str
    minutes: int | str


class Goal(TypedDict):
    """사용자의 목표 하나. 규칙의 원본은 packages/goals다."""

    id: int
    name: str
    daily_target_minutes: int
    weekdays: list[int]
    """적용 요일(월=0 … 일=6)."""
    processes: list[str]
    """연결된 프로세스 이름들. 한 프로세스는 하나의 목표에만 연결된다."""
    sites: list[SiteLink]
    """연결된 브라우저 사이트(세부 페이지). 브라우저 전체와 그 안의 사이트는 함께 연결할 수 없다."""
    start_date: str | None
    """기간(이 PC의 로컬 날짜 `YYYY-MM-DD`, 양끝 포함). 둘 다 null이면 기간 없음(무기한)."""
    end_date: str | None
    link_minutes: list[LinkMinutes]
    """연결마다 정한 하루 분(정한 연결만, 종류·이름 순). 정하지 않은 연결 줄은 손으로 체크한다."""
    created_at: str
    updated_at: str
    revision: int
    """이 PC 안의 판 번호. 고칠 때 읽은 판을 함께 보내 그사이 다른 창·탭의 변경을 덮지 않게 한다(아니면 409)."""


class GoalList(TypedDict):
    goals: list[Goal]


class GoalInput(TypedDict):
    """목표를 만들거나 바꿀 때 보내는 값. 화면은 값을 고쳐 주지 않고 사용자가 넣은 그대로 보낸다 —
    형식 검증은 서버가 엄격하게 하므로 숫자 칸에 문자열이 올 수도 있다(그러면 서버가 칸별로 알려 준다)."""

    name: str
    daily_target_minutes: int | str
    weekdays: list[int]
    processes: list[str]
    sites: list[SiteLink]
    start_date: str | None
    """기간. 둘 다 null이면 기간 없음. 하나만 보내면 서버가 칸별로 알려 준다."""
    end_date: str | None
    link_minutes: NotRequired[list[LinkMinutesInput]]
    """연결마다의 하루 분(정할 연결만). 보내지 않으면 만들 때는 없음, 고칠 때는 지금 값을 그대로 둔다 — 빈 목록이면 모두 지운다."""


class ProcessTime(TypedDict):
    process: str
    active_seconds: float


class SiteTime(TypedDict):
    browser: str
    domain: str
    active_seconds: float


class TopTarget(TypedDict):
    """가장 길게 수행한 연결 대상. 사이트면 site에 도메인이 있고 process는 그 사이트를 본 브라우저다."""

    process: str
    active_seconds: float
    site: str | None


class GoalProgress(TypedDict):
    """목표 하나의 구간 수행 시간(연결한 프로세스·사이트의 활성 시간 합)."""

    id: int
    name: str
    active_seconds: float
    target_minutes: int
    """이 구간의 목표량(분): 구간의 각 날짜에 그날 적용된 목표의 하루 목표를 더한 것. 달성률(수행 시간 ÷ 이 값)의 분모다. 구간에 목표를
    적용하는 날이 없으면 0(달성률 없음). 정의는 서버(packages/goals의 targets)가 갖고 있다."""
    processes: list[ProcessTime]
    sites: list[SiteTime]
    start_date: str | None
    """목표의 기간(없으면 null) — 홈 캐러셀이 종료된 목표를 거르는 데 쓴다."""
    end_date: str | None


class GoalProgressSummary(TypedDict):
    active_seconds: float
    """모든 목표의 수행 시간 합."""
    target_minutes: int
    """모든 목표의 구간 목표량(분) 합."""
    top: TopTarget | None
    """연결된 프로세스·사이트 중 활성 시간이 가장 긴 것(전부 0이면 null)."""


class GoalProgressResponse(TypedDict):
    """구간의 목표별 수행 시간과 요약. 계산(정의)은 서버(packages/goals)가 한다."""

    start: str
    end: str
    goals: list[GoalProgress]
    summary: GoalProgressSummary


class GoalTotal(TypedDict):
    id: int
    minutes: int


class GoalTotals(TypedDict):
    """목표별 **모든 기기의 합계**(`GET /api/goals/all-devices`). state: local(다른 기기의 기록을 받을 수 없는 상태 — 로그인 전·동기화 꺼짐,
    이 PC의 값이 곧 전체다) / synced(서버 합계) / unavailable(받으려 했지만 실패). goals의 id는 이 PC의 목표 id이고, 서버에 연결된
    목표만 들어 있다(없는 목표는 이 PC의 값이 전체다)."""

    state: Literal["local", "synced", "unavailable"]
    goals: list[GoalTotal]


# --- 할 일 ---


class Task(TypedDict):
    """그날 할 일 하나(사용자가 글로 적은 것). goal_id가 null이면 목표 없는 "기타" 할 일이다."""

    id: int
    goal_id: int | None
    day: str
    """할 일의 날(이 PC의 로컬 날짜 `YYYY-MM-DD`)."""
    title: str
    done: bool
    done_at: str | None
    moved_to_day: str | None
    """다른 날로 옮겼으면 옮겨 간 날. 옮긴 줄은 그날 하려던 기록이라 체크·고치기·옮기기를 하지 않는다(옮겨 간 날에서 한다)."""
    local_only: bool
    """공유하지 않는 할 일(이 PC에만 두는 목표의 할 일)."""
    created_at: str
    updated_at: str
    revision: int
    """이 PC 안의 판 번호. 제목을 고칠 때 읽은 판을 함께 보낸다(아니면 409). 완료 체크는 판을 받지 않는다."""


class TaskLine(TypedDict):
    """그날 목록의 한 줄. 연결 줄(kind가 process·site — 목표에 연결한 대상마다 저절로 있다)이나 그날 할 일(kind가 task)이다.
    판단(완료·까닭)은 서버(packages/goals의 tasks)가 한다."""

    kind: Literal["process", "site", "task"]
    name: str
    """연결 줄이면 프로세스 이름이나 사이트의 `브라우저/도메인`, 할 일이면 제목."""
    done: bool
    done_reason: Literal["auto", "manual"] | None
    """완료의 까닭: auto(하루 분에 닿음 — 손 체크를 보지 않는다) / manual(손 체크). 완료가 아니면 null."""
    active_seconds: float | None
    """연결 줄의 그날 활성 시간(이 PC). 할 일 줄은 null."""
    daily_minutes: int | None
    """연결 줄에 정한 하루 분(없으면 null — 손으로 체크한다)."""
    task: Task | None
    """할 일 줄의 저장된 값(연결 줄은 null)."""


class GoalDayTasks(TypedDict):
    """목표 하나(또는 기타)의 그날 줄 목록. 연결 줄(연결 순서)이 위, 그날 할 일(만든 순서)이 아래."""

    goal_id: int | None
    """기타면 null."""
    applied: bool
    """그날 이 목표가 적용되는가(쉬는 요일·기간 밖이면 false — 연결 줄 없이 할 일만 있다). 기타는 늘 false."""
    items: list[TaskLine]
    done: int
    """완료한 줄 수(옮긴 줄은 세지 않는다)."""
    total: int
    """전체 줄 수(옮긴 줄은 세지 않는다) — 화면의 "할 일 3/5"."""


class GoalTasks(GoalDayTasks):
    """목표 하나의 그날 줄 목록(`GET /api/goals/<id>/tasks?day=`)."""

    day: str


class DayTasks(TypedDict):
    """모든 목표와 기타의 그날 줄 목록(`GET /api/tasks?day=` — 목표 전체·홈 카드·보고서 화면). goals는 그날 적용되거나 그날 할 일이 있는
    지금 목표들(만든 순서)이고, 기타는 늘 있다."""

    day: str
    goals: list[GoalDayTasks]
    other: GoalDayTasks


class TaskInput(TypedDict):
    """그날 할 일 만들기(`POST /api/tasks`). 날은 오늘부터 앞으로 30일까지."""

    goal_id: int | None
    day: str
    title: str


class TaskTitleInput(TypedDict):
    """할 일 고치기(`PATCH /api/tasks/<id>`) — 제목. 본문은 이것, TaskDoneInput, TaskGoalInput 중 하나다."""

    title: str
    base_revision: int


class TaskDoneInput(TypedDict):
    done: bool


class TaskGoalInput(TypedDict):
    """기타 할 일을 목표에 연결한다(같은 날, 같은 할 일)."""

    goal_id: int


class TaskMoveInput(TypedDict):
    """다른 날로 옮기기(`POST /api/tasks/<id>/move`) — 오늘로 가져오기·날짜 다시 정하기. 옮겨 간 새 할 일을 답한다."""

    day: str


class LinkCheckInput(TypedDict):
    """하루 분을 정하지 않은 연결 줄의 손 체크(`PUT /api/goals/<id>/link-checks`). 켜고 끄기라 같은 요청을 두 번 보내도 같다."""

    day: str
    kind: LinkKind
    name: str
    checked: bool


# --- 계정 ---


class LoginProvider(TypedDict):
    """로그인 방식 하나(화면의 로그인 버튼 하나). id는 요청에 쓰고 label은 버튼에 보인다."""

    id: str
    label: str


class LoginState(TypedDict):
    state: Literal["idle", "pending", "failed"]
    message: str | None


class AccountSnapshot(TypedDict):
    """hub가 알려 주는 로그인 상태(`GET /api/account`). 로그인 토큰은 여기에 없다 — 토큰은 이 PC의 자격 증명
    관리자에만 있고 화면은 보지 못한다. login.state: idle(진행 안 함) / pending(브라우저에서 로그인 중) /
    failed(직전 시도가 실패, message에 사유)."""

    available: bool
    """false면 이 설치에서는 로그인 기능을 쓸 수 없다(나머지 기능은 그대로 동작한다)."""
    signed_in: bool
    email: str | None
    login: LoginState
    providers: list[LoginProvider]
    provider: str | None
    """지금 로그인의 방식(providers의 id 중 하나). 로그인하지 않았거나 모르면 null."""
    sync_enabled: bool
    """사용자가 확인 창에서 목표 동기화를 켰는지(이 PC의 설정). 켜기 전에 만든 목표는 서버로 가지 않는다."""
    session: str | None
    """지금 로그인을 가리키는 불투명한 키(토큰이 아니다). 확인 창에서 받아 되돌려 보내, 그 사이 로그인이 바뀌면 hub가 거절하게 한다."""
    deletion_uncertain: bool
    """이 로그인에서 보낸 계정 삭제의 결과를 알 수 없는 채로 남아 있는가(서버에서 지워졌을 수 있다). 다시 시도하면 확인된다."""


class LogoutResponse(AccountSnapshot):
    """로그아웃 응답: 상태에 더해, 서버의 토큰까지 폐기됐는지."""

    revoked_on_server: bool


type ExternalLink = Literal["privacy", "releases", "update"]
"""화면이 시스템 브라우저로 열어 달라고 요청할 수 있는 링크의 이름(hub가 고정 목록으로 주소를 정한다)."""


# --- 새 버전 ---


class LatestRelease(TypedDict):
    version: str
    url: str
    published_at: str
    setup: bool
    """그 릴리스에 설치 프로그램(setup)이 올라가 있는지."""
    download_url: str
    """"받기"가 여는 주소(그 버전의 설치 파일, 없으면 릴리스 페이지)."""


class UpdateState(TypedDict):
    """새 버전 확인의 상태(`GET /api/update`, docs/install-and-run.md). supported가 false면 개발 모양이라 확인하지 않는다."""

    supported: bool
    enabled: bool
    current: str
    latest: LatestRelease | None
    """지금보다 높은 가장 새 버전(없으면 null)."""
    available: bool
    checked_at: str | None
    error: str | None
    """마지막 확인이 실패했으면 그 사유(사용자용 문장)."""
    dismissed: str | None
    """사용자가 "나중에"로 넘긴 버전(hub가 기억한다 — 화면의 저장소는 실행마다 바뀐다)."""
    releases_url: str


# --- 목표 동기화 ---


class SyncItem(TypedDict):
    """동기화 확인 창의 한 줄(`GET /api/sync/plan`). 올라가는 값(이름·목표 시간·요일)만 있고, 프로세스·사이트 연결은 없다.
    kind: upload(이 PC에만 있는 목표를 서버에 추가) / merge(서버의 같은 이름 목표와 합침) / download(서버에만 있는 목표를
    이 PC에 추가). merge에서만 local_*에 이 PC의 값이 있다. declined는 전에 "올리지 않기"를 골랐던 목표다."""

    key: str
    kind: Literal["upload", "merge", "download"]
    name: str
    daily_target_minutes: int
    weekdays: list[int]
    local_daily_target_minutes: int | None
    local_weekdays: list[int] | None
    start_date: str | None
    """목표 기간(`YYYY-MM-DD`, 둘 다 null이면 기간 없음). merge에서는 서버의 기간이고, 이 PC의 기간은 local_*에 있다."""
    end_date: str | None
    local_start_date: str | None
    local_end_date: str | None
    declined: bool


class SyncPlan(TypedDict):
    email: str | None
    session: str | None
    enabled: bool
    """이 계정에서 이미 한 번 확인을 마쳤는지(처음이면 로그인 직후 자동으로 창을 연다)."""
    items: list[SyncItem]


class SyncError(TypedDict):
    key: str
    message: str


class SyncResult(TypedDict):
    """적용 결과(`POST /api/sync/apply`): 항목별 개수와 실패한 항목(key와 사용자용 사유)."""

    uploaded: int
    merged: int
    downloaded: int
    kept_local: int
    errors: list[SyncError]


class SyncStatus(TypedDict):
    """동기화가 잘 되고 있는지(`GET /api/sync/status`). off(켜지 않음) / waiting(켰지만 에이전트가 아직 한 번도 안 돎) / pending(방금
    로그인해서 에이전트의 다음 주기를 기다림) / ok / error(마지막 시도가 실패, result가 종류) / stale(에이전트가 한동안 돌지 않음).
    목표 이름·프로세스는 없다 — 개수와 종류와 시각뿐이다."""

    enabled: bool
    state: Literal["off", "waiting", "pending", "ok", "error", "stale"]
    result: str | None
    """마지막 시도의 결과 종류(ok, signed_out, not_enabled, account_changed, unreachable, not_authorized, server_error, internal)."""
    last_attempt_at: str | None
    last_success_at: str | None
    problems: int
    """이번 주기에 올리지 못한 항목 수."""
    interval_seconds: float | None
    """에이전트가 몇 초마다 동기화하는지. 기록이 없으면 null."""


# --- 기기 ---


class DeviceRow(TypedDict):
    """동기화하는 기기 하나(docs/account-and-sync.md "기기"). 기기 ID는 무작위 UUID이고, 이름은 사용자가 붙인 것(서버에 저장된다)이다.
    응답에 모르는 칸이 더 와도 화면은 아는 칸만 쓴다(새 종류의 기기가 칸을 더할 수 있다)."""

    device_id: str
    kind: str | None
    """기기 종류(`windows` 등). 종류를 알리기 전의 옛 앱이면 null, 이 화면이 모르는 종류일 수도 있다."""
    name: str | None
    """사용자가 붙인 이름. 없으면 null(화면이 종류로 이름을 만든다)."""
    first_seen_at: str
    last_seen_at: str
    """마지막으로 동기화한 시각."""
    reappeared_at: str | None
    """지운 뒤 다시 동기화한 시각(아니면 null)."""
    last_sent_at: str
    rows: int
    """서버에 있는 이 기기의 달성 줄(목표·날짜) 수."""
    is_this_device: bool


class DeviceList(TypedDict):
    """기기 목록과, 목록을 받은 계정(지우기 요청에 되돌려 보내 그 사이 계정이 바뀌면 거절하게 한다)."""

    email: str | None
    session: str | None
    devices: list[DeviceRow]


class DeleteAccountResult(TypedDict):
    """계정 삭제 결과: 서버에서 지웠고, 이 PC의 정리가 어디까지 됐는지. 삭제 뒤 계정 상태를 읽었으면(state_known) 계정 상태의
    칸(`AccountSnapshot`)도 함께 온다 — 읽지 못했으면 그 칸들이 없고, 화면이 다시 읽어야 한다."""

    deleted_on_server: bool
    signed_out: bool
    connections_cleared: bool
    state_known: bool
    """false면 삭제 뒤 계정 상태를 읽지 못한 것이다(아래 계정 상태의 칸들이 없다)."""
    sync_enabled: bool
    deletion_uncertain: bool
    available: NotRequired[bool]
    signed_in: NotRequired[bool]
    email: NotRequired[str | None]
    login: NotRequired[LoginState]
    providers: NotRequired[list[LoginProvider]]
    provider: NotRequired[str | None]
    session: NotRequired[str | None]


# --- 알림 ---

type TodayAlertState = Literal["met", "pending", "missed"]
"""오늘 적용되는 알림 규칙의 지금 상태: 채움 / 진행 중(마감 전이고 모자람) / 놓침(마감이 지났고 모자람). 규칙의 원본은 packages/goals(`alert_states`)."""


class TodayAlert(TypedDict):
    """홈 "오늘의 알림"의 한 줄(`GET /api/alerts/today`, 마감 시각 순)."""

    id: int
    goal_id: int
    goal_name: str
    target_process: str | None
    """대상 프로세스. null이면 목표 전체."""
    deadline: str
    """`HH:MM`(24시간)."""
    min_minutes: int
    active_minutes: int
    """대상의 오늘 활성 시간(분, 내림)."""
    state: TodayAlertState
    notified: bool
    """오늘 이미 알렸는지."""


class TodayAlerts(TypedDict):
    alerts: list[TodayAlert]
    goals_with_rules: list[int]
    """규칙이 하나라도 있는 목표의 id들(꺼졌거나 오늘이 적용 요일이 아닌 규칙 포함)."""
    notifier_running: bool
    """알림 에이전트가 돌고 있는지(멈췄으면 알림이 가지 않는다)."""


class GoalAlert(TypedDict):
    """목표의 알림 규칙: 마감 시각까지 대상의 오늘 활성 시간이 min_minutes에 못 미치면 알린다. target_process가 null이면 목표 전체가 대상이다."""

    id: int
    goal_id: int
    target_process: str | None
    deadline: str
    """`HH:MM`(24시간)."""
    min_minutes: int
    weekdays: list[int]
    """적용 요일(월=0 … 일=6)."""
    enabled: bool
    created_at: str
    updated_at: str
    revision: int
    """이 PC 안의 판 번호(Goal.revision과 같은 뜻)."""


class GoalAlertList(TypedDict):
    """한 목표의 알림 규칙들(`GET /api/goals/<id>/alerts`)."""

    alerts: list[GoalAlert]


class AllAlerts(TypedDict):
    """모든 목표의 알림 규칙과 알림 에이전트 상태(`GET /api/alerts` — 목표 설정 화면)."""

    alerts: list[GoalAlert]
    notifier_running: bool
    """알림 에이전트가 돌고 있는지. 멈췄으면 알림이 가지 않는다."""


class GoalAlertInput(TypedDict):
    """알림 규칙을 만들거나 바꿀 때 보내는 값. 숫자 칸에 문자열이 올 수도 있다(그러면 서버가 칸별로 알려 준다)."""

    target_process: str | None
    deadline: str
    min_minutes: int | str
    weekdays: list[int]
    enabled: bool


# --- 보고서 ---


class DailyReportSettings(TypedDict):
    """하루 보고서 알림 설정(앱 전체). is_default면 한 번도 정하지 않은 기본값(켜짐, 09:00)이다."""

    enabled: bool
    send_time: str
    """`HH:MM`(24시간, 이 PC의 시간대)."""
    updated_at: str | None
    is_default: bool


class DailyReportSettingsInput(TypedDict):
    """하루 보고서 알림 설정을 바꿀 때 보내는 칸."""

    enabled: bool
    send_time: str


class ReportLink(TypedDict):
    """연결(프로세스·사이트) 하나의 시간."""

    name: str
    minutes: int


class DailyReportGoal(TypedDict):
    """보고서의 목표 한 칸(작성한 그대로 — 바뀌지 않는다). 지표만 담고, 시간은 모두 이 PC의 분이다."""

    goal_id: int
    goal_name: str
    """그날의 목표 이름."""
    minutes: int
    target_minutes: int
    """그날의 목표량. 목표 없는 요일은 0."""
    rate: int | None
    """목표 대비 %(내림). 목표 없는 요일은 null."""
    streak: int
    """그날까지 이어 달성한 날 수(이 PC 기록, 목표 없는 요일은 건너뛴다)."""
    links: list[ReportLink]
    """연결(프로세스·사이트)별 시간, 긴 것부터."""


class DailyReport(TypedDict):
    written_at: str
    notified_at: str | None
    reflection: str | None
    """사용자가 쓴 회고(없으면 null) — 보고서에서 바꿀 수 있는 것은 이것뿐이다."""
    reflection_updated_at: str | None
    goals: list[DailyReportGoal]


class ReflectionSaved(TypedDict):
    """회고를 저장한 결과(`PUT /api/daily-reports/<날짜>/reflection`)."""

    reflection: str | None
    reflection_updated_at: str | None


class DailyReportDay(TypedDict):
    """그날의 보고서(`GET /api/daily-reports/<날짜>`). status: ready(있다) / none(그날 들어갈 목표가 없었다) / not_ready(어제지만 아직 00:05 전) /
    out_of_range(오늘 이후이거나 60일보다 앞). first_day~last_day는 새로 볼 수 있는 날의 범위."""

    day: str
    status: Literal["ready", "none", "not_ready", "out_of_range"]
    first_day: str
    last_day: str
    report: DailyReport | None


class PeriodReportGoal(TypedDict):
    """구간 보고서의 목표 한 칸: 구간 안 그 목표가 들어간 날들의 합(이 PC 기록). 이름·연속 달성은 마지막 날의 것."""

    goal_id: int | None
    """지금 없는 목표(지운 목표, 같은 id를 먼저 쓰던 옛 목표)의 칸이면 null — 목표 하나를 보는 화면에는 들어가지 않는다."""
    goal_name: str
    minutes: int
    target_minutes: int
    """목표가 있던 날들의 목표량 합. 모두 목표 없는 요일이면 0."""
    rate: int | None
    """목표 대비 %(내림). target_minutes가 0이면 null."""
    met_days: int
    """달성한 날 수."""
    target_days: int
    """목표량이 있던 날 수(목표 없는 요일은 빼고)."""
    streak: int
    """구간 마지막 날까지 이어 달성한 날 수."""
    links: list[ReportLink]


class PeriodReport(TypedDict):
    """구간(주·월) 보고서(`GET /api/period-reports`). 저장하지 않고 하루 보고서를 합친 것이다. days는 구간 안에서 어제까지의 날 수, counted_days는
    그중 보고서로 센 날 수(오래돼 쓸 수 없는 날은 빠진다), waiting은 어제를 아직 쓸 수 없어(00:05 전) 뺐는지."""

    start: str
    end: str
    days: int
    counted_days: int
    waiting: bool
    goals: list[PeriodReportGoal]


# --- 보고서 메일 ---


class ReportSchedule(TypedDict):
    """목표의 보고서 메일 일정(설정). weekday는 weekly일 때만, day_of_month는 monthly일 때만 있다. 실제 발송은 서버가 연결되면 붙는다."""

    goal_id: int
    enabled: bool
    frequency: Literal["daily", "weekly", "monthly"] | str
    weekday: int | None
    day_of_month: int | None
    send_time: str
    created_at: str
    updated_at: str


class ReportScheduleAnswer(TypedDict):
    """목표의 옛 보고서 일정(`GET /api/goals/<id>/report-schedule`). 정하지 않았으면 null."""

    schedule: ReportSchedule | None


class ReportScheduleInput(TypedDict):
    enabled: bool
    frequency: str
    weekday: int | None
    day_of_month: int | None
    send_time: str


class MailScheduleFields(TypedDict):
    """보고서 메일 구독의 주기 칸(신청 폼과 같은 모양). weekday는 매주일 때만(월=0 … 일=6), day_of_month는 매월일 때만(1~28)."""

    frequency: Literal["daily", "weekly", "monthly"]
    weekday: int | None
    day_of_month: int | None
    send_time: str
    """`HH:MM`(시간대 기준)"""


class MailSubscriptionView(MailScheduleFields):
    """서버의 보고서 메일 구독(사용자당 하나). goal_id·goal_name은 이 PC의 목표(이 PC에 없는 목표면 null — 다른 PC에서 신청했다)."""

    goal_id: int | None
    goal_name: str | None
    timezone: str
    status: Literal["active", "paused", "ended"]
    ended_reason: Literal["goal_deleted", "goal_ended", "unsubscribed", "suppressed"] | None
    updated_at: str


class MailSubscriptionState(TypedDict):
    subscription: MailSubscriptionView | None
    daily_available: bool
    """매일 보고서를 더 신청할 수 있는가(무료 요금제의 매일 구독자 상한)."""
    email: str | None
    """이 상태를 읽은 로그인(되돌릴 수 없는 동작 — 옮기기·그만 받기 — 에 함께 보내 hub가 그사이 계정이 바뀌지 않았는지 확인한다)."""
    session: str | None


class MailSubscriptionInput(MailScheduleFields):
    goal_id: int
    """이 PC의 목표 id."""
    timezone: str
    replace: bool
    """다른 목표를 구독 중이면 이 목표로 옮긴다."""
    email: str | None
    """확인한 로그인 — 구독 상태(MailSubscriptionState)를 읽었을 때의 email·session. 그사이 계정이 바뀌었으면 hub가 거절한다."""
    session: str | None


type WelcomeOutcome = Literal["sent", "already", "suppressed", "not_configured", "limited", "failed"]
"""첫 신청 확인 메일의 결과(서버)."""


class MailSubscriptionSaved(TypedDict):
    subscription: MailSubscriptionView
    created: bool
    welcome: WelcomeOutcome | str


class MailStatusSaved(TypedDict):
    """구독을 켜거나 끈 결과(`POST /api/mail/subscription/status`)."""

    subscription: MailSubscriptionView


class TestMailResult(TypedDict):
    to: str
    """가린 주소(예: p***@example.com)."""
    mode: str
