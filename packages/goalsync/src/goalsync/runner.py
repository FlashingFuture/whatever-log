"""한 번의 동기화 주기(`sync_once`): 목표를 올리고·지우고·내려받고, 달성도를 보낸다.

규칙은 docs/account-and-sync.md의 "에이전트가 주기마다 하는 일"이다. 순서가 중요하다: **로컬 수정을 먼저 올리고 나서 내려받는다**
(이 PC에서 방금 한 수정이 서버의 낡은 값에 덮이지 않게). 네트워크 실패(ServerUnreachable)는 호출부(에이전트)가 다음 주기로
미루고, 항목 하나의 실패는 보고서에 적고 나머지를 계속한다. 이 함수는 기록·집계 DB를 읽기만 한다.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from cloud import GoalConflict, ProgressEntry, ServerError
from goals import META_ACCOUNT_EMAIL, META_SYNC_ENABLED, GoalStore, GoalValidationError, StaleSyncError

from goalsync.daily import day_entries, recent_days
from goalsync.plan import ServerPort, ensure_account, goal_period
from goalsync.state import SyncState

NORMAL_DAYS = 8  # 오늘 + 지난 7일
FIRST_DAYS = 30  # 연결한 직후에는 한 달치를 보낸다
BATCH = 50  # 서버가 한 번에 받는 줄 수
REMOVABLE_DAYS = 400  # 서버가 지우기 요청에서 받는 날짜 범위(오늘부터 거슬러). 그보다 오래된 줄은 건드리지 않는다
# 서버에 알리는 이 기기의 종류(docs/server.md "기기"). 이 에이전트는 Windows에서만 돈다 — 다른 종류는 그 앱이 자기 값을 보낸다.
DEVICE_KIND = "windows"


class _GenerationGuard:
    """GoalStore를 감싸서, 연결·상태를 바꾸는 쓰기마다 주기 시작 때의 동기화 세대를 확인시킨다. 읽기와 나머지는 그대로 넘긴다.

    주기가 도는 사이에 계정이 정리되면(예: 화면에서 계정을 삭제) 그 뒤의 쓰기는 `StaleSyncError`로 거절된다 — 이전 계정에서 받은
    연결이나 상태가 정리된 DB에 되살아나지 않게 한다.
    """

    _GUARDED = frozenset({"link_remote", "mark_pushed", "unlink", "apply_remote", "clear_deletion", "set_sync_state", "set_meta", "create_from_remote"})

    def __init__(self, store: GoalStore, generation: int) -> None:
        self._store = store
        self._generation = generation

    def __getattr__(self, name: str):
        attribute = getattr(self._store, name)
        if name in self._GUARDED:
            return lambda *args, **kwargs: attribute(*args, expect_generation=self._generation, **kwargs)
        return attribute


def guarded_store(store: GoalStore) -> GoalStore:
    """지금의 동기화 세대로 쓰기를 확인하는 store. 서버를 부르기 **전에** 만들어야 한다 — 그 사이 계정이 정리되면 이후의 쓰기가
    `StaleSyncError`로 거절된다(화면의 "동기화 적용"이 이전 계정의 응답으로 새 계정의 DB를 쓰지 못하게)."""
    return _GenerationGuard(store, store.generation())  # type: ignore[return-value]


@dataclass
class SyncReport:
    """한 주기의 결과. skipped가 있으면 아무것도 하지 않았다(이유: not_enabled·account_changed).

    generation은 이 주기가 시작할 때의 동기화 세대다(상태를 적을 때 같은 세대인지 확인시키는 데 쓴다).
    """

    skipped: str | None = None
    generation: int | None = None
    created: int = 0
    pushed: int = 0
    deleted: int = 0
    pulled: int = 0
    unlinked: int = 0
    progress_sent: int = 0
    # 보낸 뒤에 목표에 들지 않게 된 날(기간·요일을 바꿨다)이라 서버에서 지운 줄 수
    progress_removed: int = 0
    problems: list[str] = field(default_factory=list)


def sync_once(
    store: GoalStore,
    state: SyncState,
    server,  # cloud.ServerApi 또는 같은 메서드를 가진 가짜
    recorder_db: Path,
    *,
    email: str | None,
    today: date,
    new_id: Callable[[], str] = lambda: str(uuid.uuid4()),
) -> SyncReport:
    """로그인된 사용자의 동기화를 한 번 한다. 동기화를 켜지 않았거나 계정이 바뀌었으면 아무것도 하지 않는다."""
    report = SyncReport()
    if ensure_account(store, email):
        state.forget_all()
        report.skipped = "account_changed"
        return report
    if store.get_meta(META_SYNC_ENABLED) != "1":
        report.skipped = "not_enabled"
        return report

    report.generation = store.generation()
    guarded = _GenerationGuard(store, report.generation)
    try:
        if email and store.get_meta(META_ACCOUNT_EMAIL) is None:
            guarded.set_meta(META_ACCOUNT_EMAIL, email)
        _delete_on_server(guarded, server, report)
        _upload_new_goals(guarded, server, report, new_id)
        _push_edits(guarded, server, report)
        _pull(guarded, state, server, report)
        # 목표를 맞춘 뒤 기기를 알린다(마지막 동기화 시각·종류) — 기기가 10대로 차서 거절돼도 목표 동기화는 이번 주기에 이미 끝났다.
        server.register_device(state.device_id(), DEVICE_KIND)
        _push_progress(guarded, state, server, recorder_db, today, report)
    except StaleSyncError:
        # 주기가 도는 사이에 계정이 정리되었다(화면에서 계정 삭제 등). 이번 주기의 나머지 결과는 버리고 다음 주기에 새로 시작한다.
        state.forget_all()
        # 세대는 그대로 들고 간다 — 호출부가 이 낡은 주기의 상태를 적으려 할 때 같은 세대 확인으로 거절되게 한다.
        return SyncReport(skipped="account_changed", generation=report.generation)
    return report


def _delete_on_server(store: GoalStore, server: ServerPort, report: SyncReport) -> None:
    """이 PC에서 지운 연결 목표를 서버에서도 지운다(이미 없어도 성공)."""
    for remote_id in store.pending_deletions():
        server.delete_goal(remote_id)
        store.clear_deletion(remote_id)
        report.deleted += 1


def _upload_new_goals(store: GoalStore, server: ServerPort, report: SyncReport, new_id: Callable[[], str]) -> None:
    """올리기로 정했지만 아직 서버에 없는 목표를 올린다."""
    for link in store.sync_links():
        if link.state != "sync" or link.remote_id is not None:
            continue
        goal = store.get(link.goal_id)
        if goal is None:
            continue
        start_date, end_date = goal_period(goal)
        try:
            created = server.put_goal(
                new_id(),
                name=goal.name,
                daily_target_minutes=goal.daily_target_minutes,
                weekdays=goal.weekdays,
                base_revision=0,
                start_date=start_date,
                end_date=end_date,
            )
        except GoalConflict as conflict:
            if conflict.code == "duplicate_name":
                # 서버에 같은 이름이 이미 있다(다른 기기에서 만든 목표). 조용히 합치지 않고 올리지 않는다.
                store.set_sync_state(link.goal_id, "local_only")
                report.problems.append(f"'{goal.name}': 서버에 같은 이름의 목표가 있어 올리지 않았습니다.")
            else:
                report.problems.append(f"'{goal.name}': {conflict.message}")
            continue
        store.link_remote(link.goal_id, created.id, created.revision)
        report.created += 1


def _push_edits(store: GoalStore, server: ServerPort, report: SyncReport) -> None:
    """이 PC에서 고친(dirty) 연결 목표를 서버에 보낸다. 다른 기기가 먼저 고쳤다면 서버의 최신 revision 위에 이 PC의 값을 다시 보낸다."""
    for link in store.sync_links():
        if not (link.dirty and link.remote_id and link.remote_revision is not None):
            continue
        goal = store.get(link.goal_id)
        if goal is None:
            continue
        revision = link.remote_revision
        start_date, end_date = goal_period(goal)
        for attempt in range(2):
            try:
                pushed = server.put_goal(
                    link.remote_id,
                    name=goal.name,
                    daily_target_minutes=goal.daily_target_minutes,
                    weekdays=goal.weekdays,
                    base_revision=revision,
                    start_date=start_date,
                    end_date=end_date,
                )
            except GoalConflict as conflict:
                if conflict.code == "goal_deleted":
                    store.unlink(link.goal_id)  # 다른 기기에서 지운 목표 — 이 PC에는 남기고 연결만 끊는다
                    report.unlinked += 1
                elif conflict.code == "conflict" and conflict.current is not None and attempt == 0:
                    revision = conflict.current.revision  # 이 PC의 값을 서버의 최신 위에 다시 보낸다
                    continue
                else:
                    report.problems.append(f"'{goal.name}': {conflict.message}")
                break
            except ServerError as error:
                if error.status == 404:
                    store.unlink(link.goal_id)
                    report.unlinked += 1
                else:
                    report.problems.append(f"'{goal.name}': {error.message}")
                break
            store.mark_pushed(link.goal_id, pushed.revision, sent=goal)
            report.pushed += 1
            break


def _pull(store: GoalStore, state: SyncState, server: ServerPort, report: SyncReport) -> None:
    """서버의 변경을 이 PC에 반영한다(서버에서 지워진 목표는 지우지 않고 연결만 끊는다)."""
    remote = {goal.id: goal for goal in server.list_goals()}
    for link in store.sync_links():
        if link.remote_id is None or link.dirty:
            continue
        theirs = remote.get(link.remote_id)
        if theirs is None or theirs.deleted:
            store.unlink(link.goal_id)
            state.forget(link.remote_id)
            report.unlinked += 1
        elif theirs.revision != link.remote_revision:
            try:
                applied = store.apply_remote(
                    link.goal_id,
                    name=theirs.name or "",
                    daily_target_minutes=theirs.daily_target_minutes or 0,
                    weekdays=theirs.weekdays,
                    revision=theirs.revision,
                    start_date=theirs.start_date,
                    end_date=theirs.end_date,
                )
            except GoalValidationError as error:
                report.problems.append(error.errors[0].message if error.errors else "서버의 변경을 반영하지 못했습니다.")
                continue
            # 목록을 읽은 뒤 이 PC에서 고쳤다면 적용되지 않는다(그 수정은 다음 주기에 서버로 올라간다).
            if applied:
                report.pulled += 1


def _push_progress(
    store: GoalStore,
    state: SyncState,
    server,
    recorder_db: Path,
    today: date,
    report: SyncReport,
) -> None:
    """연결된 목표의 최근 며칠 달성 분을 계산해, 마지막으로 보낸 값과 다른 줄만 서버에 보낸다.

    전에 보냈지만 이제 줄이 만들어지지 않는 날(기간 밖이 됐거나 적용 요일에서 빠졌고 시간도 없다)은 서버에서 그 줄을 지운다 — 그대로 두면
    서버의 합계에 옛 달성 분과 목표량이 남는다. 지우는 것은 이 기기가 보낸 줄뿐이다(다른 기기의 줄은 그 기기가 정리한다).
    """
    links = {link.goal_id: link for link in store.sync_links() if link.remote_id and link.state == "sync"}
    if not links or not recorder_db.exists():
        return
    fresh = [goal_id for goal_id, link in links.items() if not state.has_pushed_any(link.remote_id or "")]
    window = recent_days(today, FIRST_DAYS if fresh else NORMAL_DAYS)

    entries = day_entries(store, recorder_db, window, only_goal_ids=set(links))
    present = {(entry.goal_id, entry.day) for entry in entries}
    recomputed = {day.isoformat() for day in window[-NORMAL_DAYS:]}
    oldest = (today - timedelta(days=REMOVABLE_DAYS - 1)).isoformat()
    stale: list[tuple[str, str]] = []
    for goal_id, link in links.items():
        assert link.remote_id is not None
        goal = store.get(goal_id)
        for text in state.pushed_days(link.remote_id):
            if text in recomputed:
                # 다시 계산한 날: 이번에 줄이 만들어지지 않았으면(기간 밖, 적용 요일에서 빠졌고 시간도 없음) 지운다.
                gone = (goal_id, text) not in present
            else:
                # 다시 계산하지 않는 오래된 날: 지금 기간 밖이면 지운다(처음 연결 때 보낸 한 달치 등). 요일·시간은 다시 보지 않는다.
                gone = goal is not None and oldest <= text and not goal.covers(date.fromisoformat(text))
            if gone:
                stale.append((link.remote_id, text))
    for start in range(0, len(stale), BATCH):
        chunk = stale[start : start + BATCH]
        report.progress_removed += server.remove_progress(state.device_id(), chunk)
        # 서버에 이미 없던 줄도 보낸 기록에서는 지운다(서버는 없는 줄을 넘어가고 센 수에 넣지 않는다).
        for remote_id, day in chunk:
            state.forget_day(remote_id, day)

    pending: list[tuple[str, str, int, int]] = []
    for entry in entries:
        remote_id = links[entry.goal_id].remote_id
        assert remote_id is not None
        # 처음 연결한 목표는 긴 기간을, 그렇지 않은 목표는 최근 며칠만 본다(같은 창에서 오래된 날을 다시 보내지 않는다).
        if entry.goal_id not in fresh and entry.day < window[-NORMAL_DAYS].isoformat():
            continue
        if state.pushed(remote_id, entry.day) == (entry.minutes, entry.target_minutes):
            continue
        pending.append((remote_id, entry.day, entry.minutes, entry.target_minutes))

    for start in range(0, len(pending), BATCH):
        chunk = pending[start : start + BATCH]
        result = server.put_progress(
            state.device_id(), [ProgressEntry(remote_id, day, minutes, target) for remote_id, day, minutes, target in chunk]
        )
        ignored = set(result.ignored_goal_ids)
        for remote_id, day, minutes, target in chunk:
            if remote_id not in ignored:
                state.record_pushed(remote_id, day, minutes, target)
                report.progress_sent += 1
