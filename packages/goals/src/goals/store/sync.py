"""목표의 서버 연결 칸과 동기화 보조 값(docs/account-and-sync.md). 동기화(goalsync)와 hub의 확인 창이 쓴다.

서버로 가는 칸(이름·목표 시간·요일·기간)만 다루고 프로세스·사이트 연결은 건드리지 않는다. 쓰기는 모두 expect_generation을 받아,
계정 정리(reset) 전에 시작한 에이전트 주기의 쓰기를 거절할 수 있다.
"""

import copy
import sqlite3
from collections.abc import Callable, Collection
from typing import Any

from goals.errors import FieldError, GoalValidationError
from goals.models import SYNC_STATES, Goal, SyncLink
from goals.store.db import META_DEVICE_ID, META_GENERATION, GoalsDb
from goals.store.rows import iso, read_goal, weekday_mask
from goals.store.snapshots import SnapshotStore
from goals.validation import MAX_GOALS, check_period, name_key


def _remote_period(start_date: Any, end_date: Any, errors: list[FieldError]) -> tuple[str | None, str | None]:
    """모양·순서는 이 PC의 규칙으로 확인하되 "지난 날로는 정할 수 없다"는 보지 않는다 — 다른 기기에서 정한 기간은 이미 시작했거나 끝났을 수 있다."""
    found: list[FieldError] = []
    start, end = check_period(start_date, end_date, found)
    errors += [FieldError(error.field, error.code, f"서버의 기간이 올바르지 않아요: {error.message}") for error in found]
    return iso(start), iso(end)


def _remote_value_errors(daily_target_minutes: Any, weekdays: Any) -> list[FieldError]:
    """DB의 CHECK도 같은 값을 거부하지만 그 오류는 이름 중복과 구분되지 않아 원인이 가려진다 — 저장 전에 칸별로 알린다."""
    errors: list[FieldError] = []
    if isinstance(daily_target_minutes, bool) or not isinstance(daily_target_minutes, int) or not 1 <= daily_target_minutes <= 1440:
        errors.append(FieldError("daily_target_minutes", "range", "서버의 목표 시간이 1~1440분이 아니에요."))
    days = list(weekdays) if isinstance(weekdays, (list, tuple, set, frozenset)) else None
    if days is None or not days or not all(isinstance(day, int) and not isinstance(day, bool) and 0 <= day <= 6 for day in days):
        errors.append(FieldError("weekdays", "range", "서버의 요일이 비어 있거나 0(월)~6(일)이 아니에요."))
    return errors


def _integrity_errors(error: sqlite3.IntegrityError) -> list[FieldError]:
    """이름 충돌과 서버 목표 연결이 겹친 것만 칸별 오류로 바꾸고, 그 밖의 오류는 원인을 숨기지 않고 그대로 올린다."""
    message = str(error)
    if "name_key" in message:
        return [FieldError("name", "duplicate", "같은 이름의 목표가 이미 있어요.")]
    if "remote_id" in message:
        return [FieldError("remote_id", "duplicate", "이미 다른 목표가 이 서버 목표와 연결되어 있어요.")]
    raise error


class SyncStore:
    def __init__(
        self, db: GoalsDb, snapshots: SnapshotStore, became_local_only: Callable[[int], None], *, generation: int | None = None
    ) -> None:
        """became_local_only는 목표가 이 PC에만 두는 목표가 됐을 때 목표에 딸린 부분(할 일)에 알리는 갈고리다(쓰기 트랜잭션 안).
        generation을 주면 쓰기마다 그 세대인지 확인한다(at)."""
        self._db = db
        self._snapshots = snapshots
        self._became_local_only = became_local_only
        self._generation = generation

    def at(self, generation: int) -> "SyncStore":
        """쓰기마다 이 세대인지 확인하는 SyncStore. 서버를 부르기 **전에** 만든다 — 응답을 기다리는 사이 계정이 정리되면 이후의 쓰기가
        StaleSyncError로 거절된다(이전 계정의 응답이 정리된 DB에 되살아나지 않게)."""
        view = copy.copy(self)
        view._generation = generation
        return view

    def _write(self, expect_generation: int | None):
        return self._db.write(self._generation if expect_generation is None else expect_generation)

    # --- 동기화 보조 값(sync_meta) ---

    def generation(self) -> int:
        """에이전트는 주기 시작 때 읽어 두고 쓸 때마다 `expect_generation`으로 확인시킨다."""
        return self._db.generation()

    def get_meta(self, key: str) -> str | None:
        return self._db.meta(key)

    def set_meta(self, key: str, value: str, *, expect_generation: int | None = None) -> None:
        with self._write(expect_generation):
            self._db.conn.execute(
                "INSERT INTO sync_meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value)
            )

    # --- 목표의 연결 ---

    def links(self) -> list[SyncLink]:
        rows = self._db.conn.execute("SELECT id, sync_state, remote_id, remote_revision, dirty FROM goals ORDER BY id").fetchall()
        return [SyncLink(goal_id, state, remote_id, revision, bool(dirty)) for goal_id, state, remote_id, revision, dirty in rows]

    def set_state(self, goal_id: int, state: str, *, expect_generation: int | None = None) -> None:
        """아직 연결되지 않은 목표의 선택(`sync` 올리기, `local_only` 올리지 않기, `ask` 다시 묻기). 이미 연결된 목표는 바꾸지 않는다(끊으려면 unlink)."""
        if state not in SYNC_STATES:
            raise ValueError(f"알 수 없는 동기화 상태예요: {state!r}")
        with self._write(expect_generation):
            self._db.require_goal(goal_id)
            changed = self._db.conn.execute("UPDATE goals SET sync_state = ? WHERE id = ? AND remote_id IS NULL", (state, goal_id)).rowcount
            if changed and state == "local_only":
                self._became_local_only(goal_id)

    def link_remote(self, goal_id: int, remote_id: str, revision: int, *, expect_generation: int | None = None) -> None:
        with self._write(expect_generation):
            self._db.require_goal(goal_id)
            self._db.conn.execute(
                "UPDATE goals SET remote_id = ?, remote_revision = ?, sync_state = 'sync', dirty = 0 WHERE id = ?", (remote_id, revision, goal_id)
            )

    def mark_pushed(self, goal_id: int, revision: int, *, sent: Goal | None = None, expect_generation: int | None = None) -> None:
        """서버가 돌려준 revision을 적고 밀린 수정 표시를 지운다. sent(보낸 값)를 주면 **지금 값이 보낸 값과 같을 때만** 지운다 —
        응답을 기다리는 사이 이 PC에서 다시 고쳤다면 그 수정은 아직 서버에 가지 않았으니 표시를 남겨 다음 주기에 보낸다."""
        with self._write(expect_generation):
            if sent is None:
                self._db.conn.execute("UPDATE goals SET remote_revision = ?, dirty = 0 WHERE id = ?", (revision, goal_id))
                return
            self._db.conn.execute(
                "UPDATE goals SET remote_revision = ?, dirty = CASE WHEN name = ? AND daily_target_minutes = ? AND weekdays = ? "
                "AND start_date IS ? AND end_date IS ? THEN 0 ELSE dirty END WHERE id = ?",
                (
                    revision,
                    sent.name,
                    sent.daily_target_minutes,
                    weekday_mask(frozenset(sent.weekdays)),
                    iso(sent.start_date),
                    iso(sent.end_date),
                    goal_id,
                ),
            )

    def unlink(self, goal_id: int, *, expect_generation: int | None = None) -> None:
        """이 PC에만 두는 목표로 만든다."""
        with self._write(expect_generation):
            self._db.conn.execute(
                "UPDATE goals SET remote_id = NULL, remote_revision = NULL, sync_state = 'local_only', dirty = 0 WHERE id = ?", (goal_id,)
            )
            self._became_local_only(goal_id)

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
        """서버의 값으로 맞췄으면 True. 이 PC에서 고쳐 아직 보내지 않은 목표(dirty)면 **아무것도 바꾸지 않고 False** — 호출부가 연결 목록을
        읽은 뒤에 사용자가 고쳤을 수 있다(확인과 저장은 같은 트랜잭션). 서버 값이 규칙에 맞지 않거나 이름이 겹치면 저장 전에 GoalValidationError."""
        errors = _remote_value_errors(daily_target_minutes, weekdays)
        start, end = _remote_period(start_date, end_date, errors)
        if errors:
            raise GoalValidationError(errors)
        with self._write(expect_generation):
            self._db.require_goal(goal_id)
            (dirty,) = self._db.conn.execute("SELECT dirty FROM goals WHERE id = ?", (goal_id,)).fetchone()
            if dirty:
                return False
            self._snapshots.freeze_past_days()
            try:
                self._db.conn.execute(
                    "UPDATE goals SET name = ?, name_key = ?, daily_target_minutes = ?, weekdays = ?, start_date = ?, end_date = ?, "
                    "remote_revision = ?, dirty = 0, updated_at = ?, revision = revision + 1 WHERE id = ?",
                    (name, name_key(name), daily_target_minutes, weekday_mask(frozenset(weekdays)), start, end, revision, self._db.timestamp(), goal_id),
                )
            except sqlite3.IntegrityError as error:
                raise GoalValidationError(_integrity_errors(error)) from None
            self._snapshots.after_change()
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
        """서버에만 있던 목표를 만든다(연결은 비어 있다). 서버 값이 규칙에 맞지 않거나 이름이 겹치거나 개수 상한을 넘으면 GoalValidationError."""
        errors = _remote_value_errors(daily_target_minutes, weekdays)
        start, end = _remote_period(start_date, end_date, errors)
        if errors:
            raise GoalValidationError(errors)
        with self._write(expect_generation):
            (count,) = self._db.conn.execute("SELECT COUNT(*) FROM goals").fetchone()
            if count >= MAX_GOALS:
                raise GoalValidationError([FieldError("goals", "too_many", f"목표는 {MAX_GOALS}개까지 만들 수 있어요.")])
            self._snapshots.freeze_past_days()
            now = self._db.timestamp()
            try:
                goal_id = self._db.next_id("goals")
                self._db.conn.execute(
                    "INSERT INTO goals (id, name, name_key, daily_target_minutes, weekdays, start_date, end_date, created_at, updated_at, "
                    "remote_id, remote_revision, sync_state) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'sync')",
                    (goal_id, name, name_key(name), daily_target_minutes, weekday_mask(frozenset(weekdays)), start, end, now, now, remote_id, revision),
                )
            except sqlite3.IntegrityError as error:
                raise GoalValidationError(_integrity_errors(error)) from None
            self._snapshots.after_change()
            created = read_goal(self._db.conn, goal_id)
        assert created is not None
        return created

    # --- 서버에 알릴 삭제 ---

    def pending_deletions(self) -> list[str]:
        return [row[0] for row in self._db.conn.execute("SELECT remote_id FROM sync_deletions ORDER BY remote_id")]

    def clear_deletion(self, remote_id: str, *, expect_generation: int | None = None) -> None:
        with self._write(expect_generation):
            self._db.conn.execute("DELETE FROM sync_deletions WHERE remote_id = ?", (remote_id,))

    def reset(self) -> None:
        """계정이 바뀌었을 때 연결을 모두 끊는다 — 목표는 모두 `ask`·연결 없음, 보내지 못한 삭제와 동기화 설정도 지운다(이전 계정의 목표가
        다른 계정에 올라가지 않게). 세대는 올라가 정리 전에 시작한 주기의 쓰기를 거절하고, 이 PC의 기기 ID는 남는다."""
        with self._db.write():
            conn = self._db.conn
            generation = self._db.generation()
            device_id = self._db.meta(META_DEVICE_ID)
            conn.execute("UPDATE goals SET remote_id = NULL, remote_revision = NULL, sync_state = 'ask', dirty = 0")
            conn.execute("DELETE FROM sync_deletions")
            conn.execute("DELETE FROM sync_meta")
            conn.execute("INSERT INTO sync_meta (key, value) VALUES (?, ?)", (META_GENERATION, str(generation + 1)))
            if device_id is not None:
                conn.execute("INSERT INTO sync_meta (key, value) VALUES (?, ?)", (META_DEVICE_ID, device_id))
