"""goals.db의 할 일 부분 — 그날 할 일(goal_tasks)과 연결 줄의 손 체크(goal_link_checks)를 쓰고 읽는다.

GoalStore가 이 클래스를 함께 물려받는다(store.py가 너무 길어지지 않게 나눈 것이고, 연결·트랜잭션·번호는 GoalStore의 것을 쓴다).
규칙(제목·날짜·개수)의 원본은 goals.tasks다. 날짜의 "오늘"은 스냅샷과 같이 저장소 시계의 로컬 날짜다.
"""

import sqlite3
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from datetime import date
from typing import Any

from goals.errors import FieldError, GoalValidationError, StaleRevisionError, TaskNotFoundError
from goals.models import Goal, GoalTask
from goals.tasks import ITEM_PROCESS, ITEM_SITE, MAX_TASKS_PER_DAY, check_task_day, check_title
from goals.validation import check_date, link_name_key

_TASK_COLUMNS = "id, uid, goal_id, day, title, done_at, moved_to, moved_to_day, local_only, created_at, updated_at, revision"


def _task_from_row(row: tuple[Any, ...]) -> GoalTask:
    """goal_tasks 한 줄을 값 객체로."""
    task_id, uid, goal_id, day, title, done_at, moved_to, moved_to_day, local_only, created_at, updated_at, revision = row
    return GoalTask(
        id=task_id,
        uid=uid,
        goal_id=goal_id,
        day=date.fromisoformat(day),
        title=title,
        done_at=done_at,
        moved_to=moved_to,
        moved_to_day=None if moved_to_day is None else date.fromisoformat(moved_to_day),
        local_only=bool(local_only),
        created_at=created_at,
        updated_at=updated_at,
        revision=revision,
    )


class TaskRecords:
    """GoalStore의 할 일 쓰기·읽기. 혼자 쓰지 않는다 — GoalStore가 연결과 아래 도구를 준다."""

    _conn: sqlite3.Connection
    _write: Callable[..., AbstractContextManager[None]]
    _next_id: Callable[[str], int]
    _timestamp: Callable[[], str]
    _local_today: Callable[[], date]
    _require_goal: Callable[[int], None]
    get: Callable[[int], Goal | None]

    # --- 읽기 ---

    def get_task(self, task_id: int) -> GoalTask | None:
        """id로 할 일 하나. 없으면 None."""
        row = self._conn.execute(f"SELECT {_TASK_COLUMNS} FROM goal_tasks WHERE id = ?", (task_id,)).fetchone()
        return None if row is None else _task_from_row(row)

    def tasks_on(self, day: date) -> list[GoalTask]:
        """그날의 모든 할 일(모든 목표와 기타, 옮겨 간 줄 포함, 만든 순서). 화면은 목표마다 나눠 goals.tasks.day_items에 넣는다."""
        rows = self._conn.execute(f"SELECT {_TASK_COLUMNS} FROM goal_tasks WHERE day = ? ORDER BY id", (day.isoformat(),)).fetchall()
        return [_task_from_row(row) for row in rows]

    def link_checks(self, day: date) -> dict[int, set[tuple[str, str]]]:
        """그날 목표마다 손 체크한 연결 (종류, 이름)들. goals.tasks.day_items의 checks로 넣는다."""
        checks: dict[int, set[tuple[str, str]]] = {}
        for goal_id, kind, name in self._conn.execute(
            "SELECT goal_id, kind, name FROM goal_link_checks WHERE day = ?", (day.isoformat(),)
        ):
            checks.setdefault(goal_id, set()).add((kind, name))
        return checks

    # --- 그날 할 일 ---

    def _require_task(self, task_id: int) -> GoalTask:
        """(트랜잭션 안) 할 일을 읽는다. 없으면 TaskNotFoundError."""
        task = self.get_task(task_id)
        if task is None:
            raise TaskNotFoundError(task_id)
        return task

    def _goal_local_only(self, goal_id: int | None) -> bool:
        """그 목표가 이 PC에만 두기로 한 목표인가(기타는 아니다). 그 목표로 들어오는 할 일에 공유하지 않음 표시를 붙이는 데 쓴다."""
        if goal_id is None:
            return False
        row = self._conn.execute("SELECT sync_state FROM goals WHERE id = ?", (goal_id,)).fetchone()
        return row is not None and row[0] == "local_only"

    def _check_room(self, goal_id: int | None, day: date, errors: list[FieldError]) -> None:
        """그 목표(기타)의 그날에 할 일을 하나 더 둘 수 있는지. 옮겨 간 줄은 세지 않는다."""
        (count,) = self._conn.execute(
            "SELECT COUNT(*) FROM goal_tasks WHERE goal_id IS ? AND day = ? AND moved_to IS NULL", (goal_id, day.isoformat())
        ).fetchone()
        if count >= MAX_TASKS_PER_DAY:
            errors.append(FieldError("tasks", "too_many", f"한 목표에는 하루에 할 일을 {MAX_TASKS_PER_DAY}개까지 둘 수 있어요."))

    @staticmethod
    def _refuse_moved(task: GoalTask) -> None:
        """옮긴 줄은 고치지 않는다 — 그날 무엇을 하려 했는지의 기록이고, 할 일은 옮겨 간 날에서 이어 간다."""
        if task.moved:
            raise GoalValidationError([FieldError("task", "moved", "다른 날로 옮긴 할 일이에요. 옮겨 간 날에서 고쳐 주세요.")])

    def _insert_task(self, goal_id: int | None, day: date, title: str, local_only: bool) -> int:
        """(트랜잭션 안) 할 일 한 줄을 새 번호·새 uid로 넣고 번호를 돌려준다."""
        task_id = self._next_id("goal_tasks")
        now = self._timestamp()
        self._conn.execute(
            "INSERT INTO goal_tasks (id, uid, goal_id, day, title, local_only, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (task_id, uuid.uuid4().hex, goal_id, day.isoformat(), title, int(local_only), now, now),
        )
        return task_id

    def create_task(self, *, goal_id: int | None, day: Any, title: Any) -> GoalTask:
        """그날 할 일을 만든다. goal_id가 None이면 기타다. 날은 오늘부터 앞으로 30일까지(`YYYY-MM-DD`).

        없는 목표면 GoalNotFoundError, 제목·날짜가 틀리거나 그날 30개가 차 있으면 오류를 모아 GoalValidationError.
        """
        errors: list[FieldError] = []
        checked_title = check_title(title, errors)
        with self._write():
            if goal_id is not None:
                self._require_goal(goal_id)
            checked_day = check_task_day(day, self._local_today(), errors)
            if checked_day is not None:
                self._check_room(goal_id, checked_day, errors)
            if errors or checked_title is None or checked_day is None:
                raise GoalValidationError(errors)
            task_id = self._insert_task(goal_id, checked_day, checked_title, self._goal_local_only(goal_id))
            return self._require_task(task_id)

    def rename_task(self, task_id: int, title: Any, *, base_revision: int | None = None) -> GoalTask:
        """할 일의 제목을 고친다. 판 번호가 1 오른다.

        없으면 TaskNotFoundError, base_revision(고치는 쪽이 읽은 판)이 지금 판과 다르면 StaleRevisionError(다른 창에서 먼저 고쳤다),
        옮긴 줄이거나 제목이 틀리면 GoalValidationError.
        """
        with self._write():
            task = self._require_task(task_id)
            if base_revision is not None and base_revision != task.revision:
                raise StaleRevisionError(f"할 일 {task_id}의 판이 {base_revision}에서 {task.revision}로 바뀌었어요.")
            self._refuse_moved(task)
            errors: list[FieldError] = []
            checked_title = check_title(title, errors)
            if checked_title is None:
                raise GoalValidationError(errors)
            self._conn.execute(
                "UPDATE goal_tasks SET title = ?, updated_at = ?, revision = revision + 1 WHERE id = ?",
                (checked_title, self._timestamp(), task_id),
            )
            return self._require_task(task_id)

    def set_task_done(self, task_id: int, done: bool) -> GoalTask:
        """완료를 체크하거나 푼다. 켜고 끄기라 판을 받지도 올리지도 않는다 — 이미 완료면 처음 완료한 시각을 그대로 둔다.

        지난 날의 할 일도 체크할 수 있다(늦게 체크). 없으면 TaskNotFoundError, 옮긴 줄이면 GoalValidationError.
        """
        if not isinstance(done, bool):
            raise ValueError("done은 True나 False여야 해요.")
        with self._write():
            task = self._require_task(task_id)
            self._refuse_moved(task)
            if task.done != done:
                self._conn.execute(
                    "UPDATE goal_tasks SET done_at = ?, updated_at = ? WHERE id = ?",
                    (self._timestamp() if done else None, self._timestamp(), task_id),
                )
            return self._require_task(task_id)

    def link_task(self, task_id: int, goal_id: int) -> GoalTask:
        """할 일을 목표로 옮긴다(기타의 "목표에 연결") — 같은 날, 같은 번호, 목표 칸만 바뀐다.

        이 PC에만 두기로 한 목표로 오면 공유하지 않는 할 일로 표시한다. 없는 할 일·목표면 TaskNotFoundError·GoalNotFoundError,
        옮긴 줄이거나 그 목표의 그날이 30개로 차 있으면 GoalValidationError.
        """
        with self._write():
            task = self._require_task(task_id)
            self._require_goal(goal_id)
            self._refuse_moved(task)
            if task.goal_id == goal_id:
                return task
            errors: list[FieldError] = []
            self._check_room(goal_id, task.day, errors)
            if errors:
                raise GoalValidationError(errors)
            self._conn.execute(
                "UPDATE goal_tasks SET goal_id = ?, local_only = MAX(local_only, ?), updated_at = ? WHERE id = ?",
                (goal_id, int(self._goal_local_only(goal_id)), self._timestamp(), task_id),
            )
            return self._require_task(task_id)

    def move_task(self, task_id: int, day: Any) -> GoalTask:
        """못 끝낸 할 일을 다른 날로 옮긴다(오늘로 가져오기·날짜 다시 정하기). 옮겨 간 새 할 일을 돌려준다.

        한 트랜잭션에서 같은 목표·제목·공유 표시로 새 할 일을 만들고, 옛 줄에는 옮겨 간 번호와 날을 적는다(옛 줄은 지우지 않는다 — 그날 하려던 기록).
        날은 오늘부터 앞으로 30일까지이고 원래 날과 달라야 한다. 없으면 TaskNotFoundError, 이미 옮겼거나 완료했거나 날이 틀리면 GoalValidationError.
        """
        with self._write():
            task = self._require_task(task_id)
            self._refuse_moved(task)
            if task.done:
                raise GoalValidationError([FieldError("task", "done", "완료한 할 일은 옮기지 않아요.")])
            errors: list[FieldError] = []
            target = check_task_day(day, self._local_today(), errors)
            if target is not None and target == task.day:
                errors.append(FieldError("day", "same_day", "원래 날과 다른 날을 골라 주세요."))
            elif target is not None:
                self._check_room(task.goal_id, target, errors)
            if errors or target is None:
                raise GoalValidationError(errors)
            new_id = self._insert_task(task.goal_id, target, task.title, task.local_only)
            self._conn.execute(
                "UPDATE goal_tasks SET moved_to = ?, moved_to_day = ?, updated_at = ? WHERE id = ?",
                (new_id, target.isoformat(), self._timestamp(), task_id),
            )
            return self._require_task(new_id)

    def delete_task(self, task_id: int) -> None:
        """할 일을 지운다. 이 할 일로 옮겨 온 옛 줄은 "N일로 옮김"을 그대로 남긴다(번호를 다시 쓰지 않아 다른 할 일을 가리키지 않는다).
        없으면 TaskNotFoundError."""
        with self._write():
            if self._conn.execute("DELETE FROM goal_tasks WHERE id = ?", (task_id,)).rowcount == 0:
                raise TaskNotFoundError(task_id)

    # --- 연결 줄의 손 체크 ---

    def _links_on(self, goal_id: int, day: date) -> dict[tuple[str, str], tuple[str, int | None]] | None:
        """(트랜잭션 안) 그날 그 목표의 연결 줄: (종류, 비교 키) → (그날의 이름, 하루 분). 그날 목표가 적용되지 않았으면 None — 연결 줄이 없는 날이다.

        그날을 기록했으면 그날의 스냅샷(적용 여부는 goal_snapshots, 연결·하루 분은 goal_day_links), 아니면 지금 목표의 요일·기간과 연결이다
        (goals.targets.goals_for_day와 같은 원칙).
        """
        key = day.isoformat()
        recorded = self._conn.execute(
            "SELECT EXISTS(SELECT 1 FROM goal_snapshot_days WHERE day = ?) OR EXISTS(SELECT 1 FROM goal_snapshots WHERE day = ?)",
            (key, key),
        ).fetchone()[0]
        if recorded:
            if self._conn.execute("SELECT 1 FROM goal_snapshots WHERE day = ? AND goal_id = ?", (key, goal_id)).fetchone() is None:
                return None
            rows: Iterator[tuple[str, str, int | None]] = self._conn.execute(
                "SELECT kind, name, daily_minutes FROM goal_day_links WHERE goal_id = ? AND day = ?", (goal_id, key)
            )
        else:
            goal = self.get(goal_id)
            if goal is None or not goal.applies_on(day):
                return None
            rows = self._conn.execute("SELECT kind, name, daily_minutes FROM goal_targets WHERE goal_id = ?", (goal_id,))
        return {(kind, link_name_key(kind, name)): (name, minutes) for kind, name, minutes in rows}

    def set_link_check(self, goal_id: int, *, day: Any, kind: Any, name: Any, checked: bool) -> None:
        """하루 분을 정하지 않은 연결 줄을 손으로 체크하거나 푼다(`YYYY-MM-DD`의 그날). 켜고 끄기라 같은 요청을 두 번 받아도 같다.

        오늘과 지난 날, 그날 목표가 적용된 날만 체크한다. 이름은 대소문자를 무시하고 그날의 연결과 맞추며 체크는 그날의 이름으로 남긴다 —
        풀 때는 표기가 달라도 같은 연결의 체크를 모두 지운다. 없는 목표면 GoalNotFoundError, 그날 적용되지 않았거나 그날 그 목표의 연결이 아니거나
        하루 분을 정한 연결(저절로 완료)이면 GoalValidationError.
        """
        if not isinstance(checked, bool):
            raise ValueError("checked는 True나 False여야 해요.")
        with self._write():
            self._require_goal(goal_id)
            errors: list[FieldError] = []
            checked_day = check_date("day", "날짜", day, errors)
            if checked_day is not None and checked_day > self._local_today():
                errors.append(FieldError("day", "future", "아직 오지 않은 날의 연결은 체크할 수 없어요."))
            if kind not in (ITEM_PROCESS, ITEM_SITE) or not isinstance(name, str):
                errors.append(FieldError("name", "type", "`kind`는 `process`나 `site`, `name`은 문자열이어야 해요."))
            if errors or checked_day is None:
                raise GoalValidationError(errors)
            links = self._links_on(goal_id, checked_day)
            if links is None:
                raise GoalValidationError([FieldError("day", "not_applied", "그날은 이 목표가 적용되는 날이 아니라 연결 줄이 없어요.")])
            link_key = link_name_key(kind, name)
            if (kind, link_key) not in links:
                raise GoalValidationError([FieldError("name", "not_linked", f"`{name}`는 그날 이 목표에 연결된 대상이 아니에요.")])
            link_name, minutes = links[(kind, link_key)]
            if minutes is not None:
                raise GoalValidationError([FieldError("name", "auto", f"`{name}`는 하루 분을 정한 연결이라 시간이 차면 저절로 완료돼요.")])
            day_key = checked_day.isoformat()
            # 같은 연결의 체크를 표기와 상관없이 지운다(연결 이름의 대소문자만 바꿔 저장한 뒤에도 한 줄로 남게).
            for (stored,) in self._conn.execute(
                "SELECT name FROM goal_link_checks WHERE goal_id = ? AND day = ? AND kind = ?", (goal_id, day_key, kind)
            ).fetchall():
                if link_name_key(kind, stored) == link_key and (not checked or stored != link_name):
                    self._conn.execute(
                        "DELETE FROM goal_link_checks WHERE goal_id = ? AND day = ? AND kind = ? AND name = ?", (goal_id, day_key, kind, stored)
                    )
            if checked:
                self._conn.execute(
                    "INSERT OR IGNORE INTO goal_link_checks (goal_id, day, kind, name, checked_at) VALUES (?, ?, ?, ?, ?)",
                    (goal_id, day_key, kind, link_name, self._timestamp()),
                )
