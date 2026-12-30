"""목표 저장소(goals.db) — 목표 CRUD와, 목표에 딸린 부분들을 묶는 곳.

recorder.db와 파일을 나눈다: recorder.db는 recorder만 쓰고 hub는 읽기만 하는데, 목표는 hub와 동기화 에이전트가 쓰기도 하는 사용자 설정이라
쓰기 주체가 섞이지 않게 따로 둔다. 목표 밖의 일은 부분마다 따로 맡는다 — `store.days`(하루 스냅샷), `store.alerts`(알림 규칙),
`store.reports`(하루 보고서·메일 일정), `store.sync`(서버 연결 칸), `store.tasks`(할 일). 모두 같은 연결(GoalsDb) 하나를 나눠 쓴다.
목표의 변화는 갈고리(GoalListener)로 딸린 부분에 알린다 — 목표 코드는 그 부분의 표를 모른다.
"""

import copy
from collections.abc import Callable, Collection
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Protocol

from goals.errors import FieldError, GoalNotFoundError, GoalValidationError, StaleRevisionError
from goals.links import KIND_PROCESS, KIND_SITE
from goals.models import Goal, GoalSnapshot, SiteTarget
from goals.store import schema
from goals.store.alerts import AlertStore
from goals.store.db import META_SYNC_ENABLED, GoalsDb
from goals.store.legacy_names import LegacyNames
from goals.store.reports import ReportStore
from goals.store.rows import iso, read_goal, read_goals, site_name, weekday_mask
from goals.store.snapshots import SnapshotStore
from goals.store.sync import SyncStore
from goals.store.tasks import TaskStore
from goals.targets import goals_for_day
from goals.validation import MAX_GOALS, GoalSpec, process_key, usable_keys, usable_sites, validate_goal


class GoalListener(Protocol):
    """목표에 딸린 부분이 목표의 변화를 받는 갈고리. 둘 다 그 쓰기 트랜잭션 안에서 불린다."""

    def goal_became_local_only(self, goal_id: int) -> None: ...

    def goal_deleting(self, goal_id: int) -> None:
        """아직 목표 줄이 있다."""
        ...


class GoalStore(LegacyNames):
    """쓰고 나면 close()(또는 with)로 닫는다. now는 시각을 만드는 함수다(테스트가 시계를 고정한다)."""

    def __init__(self, path: Path, *, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._db = GoalsDb(path, now, schema.ID_SOURCES)
        try:
            schema.prepare(self._db)
        except BaseException:
            self._db.close()
            raise
        self.days = SnapshotStore(self._db)
        self.alerts = AlertStore(self._db)
        self.reports = ReportStore(self._db)
        self.tasks = TaskStore(self._db, self._goal_on)
        self._goal_listeners: tuple[GoalListener, ...] = (self.tasks,)
        self.sync = SyncStore(self._db, self.days, self._goal_became_local_only)

    def close(self) -> None:
        self._db.close()

    def at_generation(self, generation: int) -> "GoalStore":
        """같은 연결을 쓰되 `sync`의 쓰기가 이 세대를 확인하는 보기(SyncStore.at). 동기화 한 주기 동안 이것을 넘긴다.
        연결을 원래 저장소와 함께 쓰므로 보기를 `with`로 쓰거나 닫지 않는다(원래 저장소의 연결이 닫힌다)."""
        view = copy.copy(self)
        view.sync = self.sync.at(generation)
        return view

    def __enter__(self) -> "GoalStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _goal_became_local_only(self, goal_id: int) -> None:
        for listener in self._goal_listeners:
            listener.goal_became_local_only(goal_id)

    def _goal_on(self, goal_id: int, day: date) -> Goal | None:
        return next((goal for goal in goals_for_day(self, day, self.list_goals()) if goal.id == goal_id), None)

    # --- 조회 ---

    def get(self, goal_id: int) -> Goal | None:
        return read_goal(self._db.conn, goal_id)

    def list_goals(self) -> list[Goal]:
        """만든 순서."""
        return read_goals(self._db.conn)

    # --- 그날의 기록(goals.targets.DayRecords) ---

    def snapshot_recorded(self, day: date) -> bool:
        return self.days.recorded(day)

    def snapshots(self, day: date) -> list[GoalSnapshot]:
        return self.days.snapshots(day)

    def day_links(self, day: date) -> dict[int, tuple[tuple[str, ...], tuple[SiteTarget, ...]]] | None:
        return self.days.day_links(day)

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
        with self._db.write():
            self.days.freeze_past_days()
            errors += self._conflicts(name, processes, sites, spec, errors, exclude_id=None)
            (count,) = self._db.conn.execute("SELECT COUNT(*) FROM goals").fetchone()
            if count >= MAX_GOALS:
                errors.append(FieldError("goals", "too_many", f"목표는 {MAX_GOALS}개까지 만들 수 있어요."))
            if errors or spec is None:
                raise GoalValidationError(errors)
            now = self._db.timestamp()
            # 동기화를 켠 뒤 만든 목표는 처음부터 서버와 맞출 목표다(켤 때 한 번 확인받았다).
            state = "sync" if self._db.meta(META_SYNC_ENABLED) == "1" else "ask"
            goal_id = self._db.next_id("goals")
            self._db.conn.execute(
                "INSERT INTO goals (id, name, name_key, daily_target_minutes, weekdays, created_at, updated_at, sync_state, "
                "start_date, end_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    goal_id,
                    spec.name,
                    spec.name_key,
                    spec.daily_target_minutes,
                    weekday_mask(spec.weekdays),
                    now,
                    now,
                    state,
                    iso(spec.start_date),
                    iso(spec.end_date),
                ),
            )
            self._insert_targets(goal_id, spec)
            self.days.after_change()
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
        with self._db.write():
            row = self._db.conn.execute("SELECT start_date, end_date, revision FROM goals WHERE id = ?", (goal_id,)).fetchone()
            if row is None:
                raise GoalNotFoundError(goal_id)
            if base_revision is not None and base_revision != row[2]:
                raise StaleRevisionError(f"목표 {goal_id}의 판이 {base_revision}에서 {row[2]}로 바뀌었어요.")
            self.days.freeze_past_days()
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
            mask = weekday_mask(spec.weekdays)
            self._db.conn.execute(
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
                    iso(spec.start_date),
                    iso(spec.end_date),
                    spec.name,
                    spec.name_key,
                    spec.daily_target_minutes,
                    mask,
                    iso(spec.start_date),
                    iso(spec.end_date),
                    self._db.timestamp(),
                    goal_id,
                ),
            )
            self._db.conn.execute("DELETE FROM goal_targets WHERE goal_id = ?", (goal_id,))
            self._insert_targets(goal_id, spec)
            self.days.after_change()
            updated = self.get(goal_id)
        assert updated is not None
        return updated

    def delete(self, goal_id: int) -> None:
        """목표를 지운다(연결 정보·연결 줄의 체크도 같이). 지난 날의 스냅샷은 남고, 그 목표의 할 일은 "기타"로 돌아간다. 없는 id면 GoalNotFoundError."""
        with self._db.write():
            self.days.freeze_past_days()
            # 서버에 연결된 목표면 서버 삭제를 나중에 알릴 수 있게 ID를 남긴다(오프라인에서 지워도 사라지지 않는다).
            self._db.conn.execute(
                "INSERT OR IGNORE INTO sync_deletions (remote_id) SELECT remote_id FROM goals "
                "WHERE id = ? AND remote_id IS NOT NULL",
                (goal_id,),
            )
            for listener in self._goal_listeners:
                listener.goal_deleting(goal_id)
            deleted = self._db.conn.execute("DELETE FROM goals WHERE id = ?", (goal_id,)).rowcount
            if deleted == 0:
                raise GoalNotFoundError(goal_id)
            self.days.after_change()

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
        remaining = {(KIND_PROCESS, key) for _, key in spec.processes} | {(KIND_SITE, key) for _, key in spec.sites}
        rows = self._db.conn.execute(
            "SELECT kind, name_key, daily_minutes FROM goal_targets WHERE goal_id = ? AND daily_minutes IS NOT NULL", (goal_id,)
        ).fetchall()
        return tuple(sorted((kind, key, minutes) for kind, key, minutes in rows if (kind, key) in remaining))

    def _insert_targets(self, goal_id: int, spec: GoalSpec) -> None:
        """목표의 연결 프로세스와 사이트를 하루 분과 함께 저장한다."""
        minutes = {(kind, key): value for kind, key, value in spec.link_minutes}
        self._db.conn.executemany(
            "INSERT INTO goal_targets (goal_id, kind, name, name_key, daily_minutes) VALUES (?, ?, ?, ?, ?)",
            [(goal_id, KIND_PROCESS, name, key, minutes.get((KIND_PROCESS, key))) for name, key in spec.processes]
            + [(goal_id, KIND_SITE, site_name(site), key, minutes.get((KIND_SITE, key))) for site, key in spec.sites],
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
            and self._db.conn.execute(
                "SELECT 1 FROM goals WHERE name_key = ? AND id != ?", (key, exclude)
            ).fetchone()
        ):
            errors.append(FieldError("name", "duplicate", "같은 이름의 목표가 이미 있어요."))

        linked: list[str] = []
        for name, process in pairs:
            row = self._db.conn.execute(
                "SELECT goals.name FROM goal_targets JOIN goals ON goals.id = goal_targets.goal_id "
                "WHERE goal_targets.kind = ? AND goal_targets.name_key = ? AND goal_targets.goal_id != ?",
                (KIND_PROCESS, process, exclude),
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
            row = self._db.conn.execute(
                "SELECT goals.name FROM goal_targets JOIN goals ON goals.id = goal_targets.goal_id "
                "WHERE goal_targets.kind = ? AND substr(goal_targets.name_key, 1, ?) = ? AND goal_targets.goal_id != ?",
                (KIND_SITE, len(process) + 1, process + "/", exclude),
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
            row = self._db.conn.execute(
                "SELECT goals.name FROM goal_targets JOIN goals ON goals.id = goal_targets.goal_id "
                "WHERE goal_targets.kind = ? AND goal_targets.name_key = ? AND goal_targets.goal_id != ?",
                (KIND_SITE, key, exclude),
            ).fetchone()
            if row:
                linked_sites.append(f"`{site.domain}`(`{row[0]}` 목표)")
            row = self._db.conn.execute(
                "SELECT goals.name FROM goal_targets JOIN goals ON goals.id = goal_targets.goal_id "
                "WHERE goal_targets.kind = ? AND goal_targets.name_key = ? AND goal_targets.goal_id != ?",
                (KIND_PROCESS, process_key(site.browser), exclude),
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
