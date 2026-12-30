"""goals.db의 할 일 부분 — 그날 할 일(goal_tasks)과 연결 줄의 손 체크(goal_link_checks)를 쓰고 읽는다(docs/goals.md "할 일").

GoalStore가 `store.tasks`로 하나 만들어 갖는다(상속이 아니라 조합). 이 클래스가 GoalStore에서 받는 것은 `TaskDb` 하나뿐이다 —
연결·쓰기 트랜잭션·번호·시계·목표 조회. 그래서 GoalStore의 안쪽 이름이 바뀌어도 이 파일은 그대로이고, 이 계약만 갖춘 것이면 무엇으로든 만들 수 있다.
목표가 바뀌는 일(이 PC에만 두기로 함, 지우기 직전)은 GoalStore가 갈고리(`goal_became_local_only`·`goal_deleting`)로 알려 준다 — 목표 코드는 할 일을 모른다.
규칙(제목·날짜·개수, 그날의 줄)의 원본은 goals.tasks, 그날 적용된 목표 설정은 goals.targets.goals_for_day(TaskDb.goal_on)다.
"""

import sqlite3
import uuid
from contextlib import AbstractContextManager
from datetime import date
from typing import Any, Protocol

from goals.errors import FieldError, GoalValidationError, StaleRevisionError, TaskNotFoundError
from goals.links import KIND_PROCESS, KIND_SITE, LINK_KINDS, link_name_key
from goals.models import Goal, GoalTask
from goals.tasks import MAX_TASKS_PER_DAY, TITLE_MAX_CHARS, check_task_day, check_title
from goals.validation import check_date

_DAY_CHECK = "GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"

# 할 일 부분의 표. GoalStore의 스키마가 이어 붙여 만든다(새 표뿐이라 옛 파일은 열 때 생긴다).
SCHEMA = f"""
-- 연결 줄의 손 체크(하루 분을 정하지 않은 연결). 켜고 끄기라 체크를 풀면 줄을 지운다. 목표를 지우면 같이 지운다.
-- name은 그날 연결 줄의 이름(프로세스 이름, 사이트는 `브라우저/도메인`)이다.
CREATE TABLE IF NOT EXISTS goal_link_checks (
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    day TEXT NOT NULL CHECK (day {_DAY_CHECK}),
    kind TEXT NOT NULL CHECK (kind IN ('{KIND_PROCESS}', '{KIND_SITE}')),
    name TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    PRIMARY KEY (goal_id, day, kind, name)
);

-- 그날 할 일. goal_id가 NULL이면 "기타"다 — 목표를 지우면 그 목표의 할 일은 기타로 돌아간다(쓴 글을 잃지 않게).
-- 옮기면 옛 줄은 남고 moved_to(새 할 일의 번호 — 다시 쓰지 않는 번호다)와 moved_to_day를 적는다. 옮겨 간 할 일이 지워지면 옛 줄은 다시 살아 있는 할 일로 읽는다.
CREATE TABLE IF NOT EXISTS goal_tasks (
    id INTEGER PRIMARY KEY,
    uid TEXT NOT NULL UNIQUE CHECK (length(uid) = 32),
    goal_id INTEGER REFERENCES goals(id) ON DELETE SET NULL,
    day TEXT NOT NULL CHECK (day {_DAY_CHECK}),
    title TEXT NOT NULL CHECK (typeof(title) = 'text' AND length(title) BETWEEN 1 AND {TITLE_MAX_CHARS}),
    done_at TEXT,
    moved_to INTEGER CHECK (moved_to IS NULL OR typeof(moved_to) = 'integer'),
    moved_to_day TEXT CHECK (moved_to_day IS NULL OR moved_to_day {_DAY_CHECK}),
    local_only INTEGER NOT NULL DEFAULT 0 CHECK (local_only IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1 CHECK (typeof(revision) = 'integer' AND revision >= 1),
    CHECK ((moved_to IS NULL) = (moved_to_day IS NULL)),
    CHECK (moved_to IS NULL OR done_at IS NULL)
);

CREATE INDEX IF NOT EXISTS idx_goal_tasks_day ON goal_tasks(day, goal_id);
CREATE INDEX IF NOT EXISTS idx_goal_tasks_goal ON goal_tasks(goal_id);
CREATE INDEX IF NOT EXISTS idx_goal_tasks_moved_to ON goal_tasks(moved_to);
"""

# 다시 쓰지 않는 번호(GoalStore의 id_counters)를 받는 이름과, 카운터가 없던 파일에서 이미 쓴 번호를 찾을 칸들.
ID_SOURCES = {"goal_tasks": (("goal_tasks", "id"), ("goal_tasks", "moved_to"))}

# 옮김은 옮겨 간 할 일이 있을 때만 옮김이다 — 그 할 일을 지웠으면 옛 줄은 다시 못 끝낸 할 일로 읽는다(다시 옮기거나 체크할 수 있다).
# 지운 할 일을 같은 번호로 되살리면 옛 줄은 다시 옮김으로 읽힌다.
_LIVE_MOVE = "EXISTS (SELECT 1 FROM goal_tasks target WHERE target.id = t.moved_to)"
_TASK_SELECT = (
    "SELECT t.id, t.uid, t.goal_id, t.day, t.title, t.done_at, "
    f"CASE WHEN {_LIVE_MOVE} THEN t.moved_to END, CASE WHEN {_LIVE_MOVE} THEN t.moved_to_day END, "
    "t.local_only, t.created_at, t.updated_at, t.revision FROM goal_tasks t"
)


class TaskDb(Protocol):
    """TaskStore가 저장소에서 받는 것 전부. GoalStore가 갖춰 넘긴다(store.py의 `_StoreTaskDb`)."""

    @property
    def conn(self) -> sqlite3.Connection:
        """goals.db 연결(쓰기는 write() 안에서만)."""
        ...

    def write(self) -> AbstractContextManager[None]:
        """쓰기 트랜잭션. 실패하면 전부 되돌린다."""
        ...

    def next_id(self, name: str) -> int:
        """(트랜잭션 안) 다시 쓰지 않는 새 번호."""
        ...

    def timestamp(self) -> str:
        """지금 시각(UTC ISO 8601)."""
        ...

    def local_today(self) -> date:
        """이 PC의 오늘(로컬 날짜)."""
        ...

    def require_goal(self, goal_id: int) -> None:
        """목표가 없으면 GoalNotFoundError."""
        ...

    def goal_is_local_only(self, goal_id: int) -> bool:
        """이 PC에만 두기로 한 목표인가."""
        ...

    def goal_on(self, goal_id: int, day: date) -> Goal | None:
        """그날 적용된 그 목표의 설정(그날의 연결·하루 분). 그날 적용되지 않았으면 None."""
        ...


def _task_from_row(row: tuple[Any, ...]) -> GoalTask:
    """할 일 한 줄(_TASK_SELECT의 칸 순서)을 값 객체로."""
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


def _refuse_moved(task: GoalTask) -> None:
    """옮긴 줄은 고치지 않는다 — 그날 무엇을 하려 했는지의 기록이고, 할 일은 옮겨 간 날에서 이어 간다."""
    if task.moved:
        raise GoalValidationError([FieldError("task", "moved", "다른 날로 옮긴 할 일이에요. 옮겨 간 날에서 고쳐 주세요.")])


class TaskStore:
    """그날 할 일과 연결 줄 체크의 쓰기·읽기. GoalStore가 `store.tasks`로 만들어 준다."""

    def __init__(self, db: TaskDb) -> None:
        """db는 연결·트랜잭션·번호·시계·목표 조회를 주는 저장소 쪽 계약이다."""
        self._db = db

    # --- 목표 쪽 갈고리(GoalStore가 부른다, 쓰기 트랜잭션 안) ---

    def goal_became_local_only(self, goal_id: int) -> None:
        """목표가 이 PC에만 두는 목표가 됐다(고르기·연결 끊기) — 그 할 일을 공유하지 않는 할 일로 표시한다. 표시는 풀지 않는다
        (다시 공유할지는 공유를 켤 때의 확인을 거친다)."""
        self._db.conn.execute("UPDATE goal_tasks SET local_only = 1 WHERE goal_id = ?", (goal_id,))

    def goal_deleting(self, goal_id: int) -> None:
        """목표를 지우기 직전. 할 일은 외래 키로 기타로 가고 체크는 같이 지워진다. 이 PC에만 두던 목표의 할 일은 기타에서도 공유하지 않게 먼저 표시한다
        (표시를 잊은 경로가 있어도 여기가 마지막 방어선이다)."""
        if self._db.goal_is_local_only(goal_id):
            self.goal_became_local_only(goal_id)

    # --- 읽기 ---

    def get(self, task_id: int) -> GoalTask | None:
        """id로 할 일 하나. 없으면 None."""
        row = self._db.conn.execute(f"{_TASK_SELECT} WHERE t.id = ?", (task_id,)).fetchone()
        return None if row is None else _task_from_row(row)

    def on_day(self, day: date) -> list[GoalTask]:
        """그날의 모든 할 일(모든 목표와 기타, 옮겨 간 줄 포함, 만든 순서). 화면은 목표마다 나눠 goals.tasks.day_items에 넣는다."""
        rows = self._db.conn.execute(f"{_TASK_SELECT} WHERE t.day = ? ORDER BY t.id", (day.isoformat(),)).fetchall()
        return [_task_from_row(row) for row in rows]

    def link_checks(self, day: date) -> dict[int, set[tuple[str, str]]]:
        """그날 목표마다 손 체크한 연결 (종류, 이름)들. goals.tasks.day_items의 checks로 넣는다."""
        checks: dict[int, set[tuple[str, str]]] = {}
        for goal_id, kind, name in self._db.conn.execute(
            "SELECT goal_id, kind, name FROM goal_link_checks WHERE day = ?", (day.isoformat(),)
        ):
            checks.setdefault(goal_id, set()).add((kind, name))
        return checks

    # --- 그날 할 일 ---

    def _require(self, task_id: int) -> GoalTask:
        """(트랜잭션 안) 할 일을 읽는다. 없으면 TaskNotFoundError."""
        task = self.get(task_id)
        if task is None:
            raise TaskNotFoundError(task_id)
        return task

    def _for_change(self, task_id: int) -> GoalTask:
        """(쓰기 트랜잭션 안) 고칠 할 일을 읽는다. 옮겨 간 할 일이 지워진 옛 줄이면 남은 옮김 칸을 비워 살아 있는 할 일로 되돌린 뒤 고친다."""
        self._db.conn.execute(
            f"UPDATE goal_tasks AS t SET moved_to = NULL, moved_to_day = NULL WHERE t.id = ? AND t.moved_to IS NOT NULL AND NOT {_LIVE_MOVE}",
            (task_id,),
        )
        return self._require(task_id)

    def _check_room(self, goal_id: int | None, day: date, errors: list[FieldError]) -> None:
        """그 목표(기타)의 그날에 할 일을 하나 더 둘 수 있는지. 옮겨 간 줄은 세지 않는다."""
        (count,) = self._db.conn.execute(
            f"SELECT COUNT(*) FROM goal_tasks t WHERE t.goal_id IS ? AND t.day = ? AND NOT (t.moved_to IS NOT NULL AND {_LIVE_MOVE})",
            (goal_id, day.isoformat()),
        ).fetchone()
        if count >= MAX_TASKS_PER_DAY:
            errors.append(FieldError("tasks", "too_many", f"한 목표에는 하루에 할 일을 {MAX_TASKS_PER_DAY}개까지 둘 수 있어요."))

    def _insert(self, goal_id: int | None, day: date, title: str, local_only: bool) -> int:
        """(트랜잭션 안) 할 일 한 줄을 새 번호·새 uid로 넣고 번호를 돌려준다."""
        task_id = self._db.next_id("goal_tasks")
        now = self._db.timestamp()
        self._db.conn.execute(
            "INSERT INTO goal_tasks (id, uid, goal_id, day, title, local_only, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (task_id, uuid.uuid4().hex, goal_id, day.isoformat(), title, int(local_only), now, now),
        )
        return task_id

    def create(self, *, goal_id: int | None, day: Any, title: Any) -> GoalTask:
        """그날 할 일을 만든다. goal_id가 None이면 기타다. 날은 오늘부터 앞으로 30일까지(`YYYY-MM-DD`).

        없는 목표면 GoalNotFoundError, 제목·날짜가 틀리거나 그날 30개가 차 있으면 오류를 모아 GoalValidationError.
        """
        errors: list[FieldError] = []
        checked_title = check_title(title, errors)
        with self._db.write():
            if goal_id is not None:
                self._db.require_goal(goal_id)
            checked_day = check_task_day(day, self._db.local_today(), errors)
            if checked_day is not None:
                self._check_room(goal_id, checked_day, errors)
            if errors or checked_title is None or checked_day is None:
                raise GoalValidationError(errors)
            local_only = goal_id is not None and self._db.goal_is_local_only(goal_id)
            return self._require(self._insert(goal_id, checked_day, checked_title, local_only))

    def rename(self, task_id: int, title: Any, *, base_revision: int | None = None) -> GoalTask:
        """할 일의 제목을 고친다. 판 번호가 1 오른다.

        없으면 TaskNotFoundError, base_revision(고치는 쪽이 읽은 판)이 지금 판과 다르면 StaleRevisionError(다른 창에서 먼저 고쳤다),
        옮긴 줄이거나 제목이 틀리면 GoalValidationError.
        """
        with self._db.write():
            task = self._for_change(task_id)
            if base_revision is not None and base_revision != task.revision:
                raise StaleRevisionError(f"할 일 {task_id}의 판이 {base_revision}에서 {task.revision}로 바뀌었어요.")
            _refuse_moved(task)
            errors: list[FieldError] = []
            checked_title = check_title(title, errors)
            if checked_title is None:
                raise GoalValidationError(errors)
            self._db.conn.execute(
                "UPDATE goal_tasks SET title = ?, updated_at = ?, revision = revision + 1 WHERE id = ?",
                (checked_title, self._db.timestamp(), task_id),
            )
            return self._require(task_id)

    def set_done(self, task_id: int, done: bool) -> GoalTask:
        """완료를 체크하거나 푼다. 켜고 끄기라 판을 받지도 올리지도 않는다 — 이미 완료면 처음 완료한 시각을 그대로 둔다.

        지난 날의 할 일도 체크할 수 있다(늦게 체크). 없으면 TaskNotFoundError, 옮긴 줄이면 GoalValidationError.
        """
        if not isinstance(done, bool):
            raise ValueError("done은 True나 False여야 해요.")
        with self._db.write():
            task = self._for_change(task_id)
            _refuse_moved(task)
            if task.done != done:
                now = self._db.timestamp()
                self._db.conn.execute(
                    "UPDATE goal_tasks SET done_at = ?, updated_at = ? WHERE id = ?", (now if done else None, now, task_id)
                )
            return self._require(task_id)

    def link_to_goal(self, task_id: int, goal_id: int) -> GoalTask:
        """할 일을 목표로 옮긴다(기타의 "목표에 연결") — 같은 날, 같은 번호, 목표 칸만 바뀐다.

        이 PC에만 두기로 한 목표로 오면 공유하지 않는 할 일로 표시한다. 없는 할 일·목표면 TaskNotFoundError·GoalNotFoundError,
        옮긴 줄이거나 그 목표의 그날이 30개로 차 있으면 GoalValidationError.
        """
        with self._db.write():
            task = self._for_change(task_id)
            self._db.require_goal(goal_id)
            _refuse_moved(task)
            if task.goal_id == goal_id:
                return task
            errors: list[FieldError] = []
            self._check_room(goal_id, task.day, errors)
            if errors:
                raise GoalValidationError(errors)
            self._db.conn.execute(
                "UPDATE goal_tasks SET goal_id = ?, local_only = MAX(local_only, ?), updated_at = ? WHERE id = ?",
                (goal_id, int(self._db.goal_is_local_only(goal_id)), self._db.timestamp(), task_id),
            )
            return self._require(task_id)

    def move(self, task_id: int, day: Any) -> GoalTask:
        """못 끝낸 할 일을 다른 날로 옮긴다(오늘로 가져오기·날짜 다시 정하기). 옮겨 간 새 할 일을 돌려준다.

        한 트랜잭션에서 같은 목표·제목·공유 표시로 새 할 일을 만들고, 옛 줄에는 옮겨 간 번호와 날을 적는다(옛 줄은 지우지 않는다 — 그날 하려던 기록).
        날은 오늘부터 앞으로 30일까지이고 원래 날과 달라야 한다. 없으면 TaskNotFoundError, 옮긴 줄(옮겨 간 할 일이 남아 있을 때)이거나
        완료했거나 날이 틀리면 GoalValidationError.
        """
        with self._db.write():
            task = self._for_change(task_id)
            _refuse_moved(task)
            if task.done:
                raise GoalValidationError([FieldError("task", "done", "완료한 할 일은 옮기지 않아요.")])
            errors: list[FieldError] = []
            target = check_task_day(day, self._db.local_today(), errors)
            if target is not None and target == task.day:
                errors.append(FieldError("day", "same_day", "원래 날과 다른 날을 골라 주세요."))
            elif target is not None:
                self._check_room(task.goal_id, target, errors)
            if errors or target is None:
                raise GoalValidationError(errors)
            new_id = self._insert(task.goal_id, target, task.title, task.local_only)
            self._db.conn.execute(
                "UPDATE goal_tasks SET moved_to = ?, moved_to_day = ?, updated_at = ? WHERE id = ?",
                (new_id, target.isoformat(), self._db.timestamp(), task_id),
            )
            return self._require(new_id)

    def delete(self, task_id: int) -> None:
        """할 일을 지운다. 이 할 일로 옮겨 온 옛 줄은 다시 못 끝낸 할 일로 읽힌다(다시 옮기거나 체크할 수 있다). 없으면 TaskNotFoundError."""
        with self._db.write():
            if self._db.conn.execute("DELETE FROM goal_tasks WHERE id = ?", (task_id,)).rowcount == 0:
                raise TaskNotFoundError(task_id)

    # --- 연결 줄의 손 체크 ---

    def set_link_check(self, goal_id: int, *, day: Any, kind: Any, name: Any, checked: bool) -> None:
        """하루 분을 정하지 않은 연결 줄을 손으로 체크하거나 푼다(`YYYY-MM-DD`의 그날). 켜고 끄기라 같은 요청을 두 번 받아도 같다.

        오늘과 지난 날, 그날 목표가 적용된 날만 체크한다(그날의 설정 — goals_for_day). 이름은 대소문자를 무시하고 그날의 연결과 맞추며 체크는 그날의 이름으로
        남긴다 — 풀 때는 표기가 달라도 같은 연결의 체크를 모두 지운다. 없는 목표면 GoalNotFoundError, 그날 적용되지 않았거나 그날 그 목표의 연결이
        아니거나 하루 분을 정한 연결(저절로 완료)이면 GoalValidationError.
        """
        if not isinstance(checked, bool):
            raise ValueError("checked는 True나 False여야 해요.")
        with self._db.write():
            self._db.require_goal(goal_id)
            errors: list[FieldError] = []
            checked_day = check_date("day", "날짜", day, errors)
            if checked_day is not None and checked_day > self._db.local_today():
                errors.append(FieldError("day", "future", "아직 오지 않은 날의 연결은 체크할 수 없어요."))
            if kind not in LINK_KINDS or not isinstance(name, str):
                errors.append(FieldError("name", "type", "`kind`는 `process`나 `site`, `name`은 문자열이어야 해요."))
            if errors or checked_day is None:
                raise GoalValidationError(errors)
            applied = self._db.goal_on(goal_id, checked_day)
            if applied is None:
                raise GoalValidationError([FieldError("day", "not_applied", "그날은 이 목표가 적용되는 날이 아니라 연결 줄이 없어요.")])
            key = link_name_key(kind, name)
            link_name = next((linked for linked_kind, linked in applied.links() if linked_kind == kind and link_name_key(kind, linked) == key), None)
            if link_name is None:
                raise GoalValidationError([FieldError("name", "not_linked", f"`{name}`는 그날 이 목표에 연결된 대상이 아니에요.")])
            if applied.minutes_for(kind, link_name) is not None:
                raise GoalValidationError([FieldError("name", "auto", f"`{name}`는 하루 분을 정한 연결이라 시간이 차면 저절로 완료돼요.")])
            self._write_link_check(goal_id, checked_day, kind, link_name, checked)

    def _write_link_check(self, goal_id: int, day: date, kind: str, link_name: str, checked: bool) -> None:
        """(쓰기 트랜잭션 안) 같은 연결의 체크를 표기와 상관없이 지우고, 켜는 것이면 그날의 이름으로 하나 남긴다."""
        key, day_key = link_name_key(kind, link_name), day.isoformat()
        stored_names = self._db.conn.execute(
            "SELECT name FROM goal_link_checks WHERE goal_id = ? AND day = ? AND kind = ?", (goal_id, day_key, kind)
        ).fetchall()
        for (stored,) in stored_names:
            if link_name_key(kind, stored) == key and (not checked or stored != link_name):
                self._db.conn.execute(
                    "DELETE FROM goal_link_checks WHERE goal_id = ? AND day = ? AND kind = ? AND name = ?", (goal_id, day_key, kind, stored)
                )
        if checked:
            self._db.conn.execute(
                "INSERT OR IGNORE INTO goal_link_checks (goal_id, day, kind, name, checked_at) VALUES (?, ?, ?, ?, ?)",
                (goal_id, day_key, kind, link_name, self._db.timestamp()),
            )
