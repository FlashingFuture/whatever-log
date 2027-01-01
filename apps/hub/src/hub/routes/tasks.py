"""hub API: 목표 할 일 — `/api/tasks`·`/api/tasks/<id>`·`/api/tasks/<id>/move`·`/api/goals/<id>/tasks`·`/api/goals/<id>/link-checks`.

규칙의 원본은 goals(`tasks`·`store.tasks`)이고 여기서는 노출만 한다. 이 PC의 DB만 읽고 서버를 부르지 않는다.
연결 줄의 시간은 그날 0시~24시(오늘이면 지금까지)의 이 PC 기록으로 잰다(aggregation.active_seconds_by_target).
"""

import re
import sqlite3
from collections.abc import Callable
from datetime import date, timedelta
from typing import ClassVar
from urllib.parse import parse_qs

from aggregation import active_seconds_by_target
from common import api_error
from goals import (
    Goal,
    GoalNotFoundError,
    GoalStore,
    GoalTask,
    GoalValidationError,
    SchemaVersionError,
    StaleRevisionError,
    TaskNotFoundError,
    goals_for_day,
    local_midnight,
)
from hubapi import shapes

from hub.goals_service import browsers_with_sites, validation_error_body
from hub.http_base import GOAL_NOT_FOUND, HandlerBase, Route, exact
from hub.query_params import one_day
from hub.request_checks import BadRequest, check_write_origin, read_json_object, reject_body
from hub.tasks_service import day_tasks_payload, goal_day_json, link_check_fields, move_day, task_change, task_create_fields, task_json

_TASK_PATH = re.compile(r"/api/tasks/(\d{1,9})")
_TASK_MOVE_PATH = re.compile(r"/api/tasks/(\d{1,9})/move")
_GOAL_TASKS_PATH = re.compile(r"/api/goals/(\d{1,9})/tasks")
_LINK_CHECKS_PATH = re.compile(r"/api/goals/(\d{1,9})/link-checks")

TASK_NOT_FOUND = "할 일이 없어요. 그사이 지워졌을 수 있어요."

type Seconds = tuple[dict[str, float], dict[tuple[str, str], float]]


class TaskRoutes(HandlerBase):
    """목표 할 일의 처리 함수."""

    def _open_goals(self) -> GoalStore:
        """할 일의 "오늘"(적거나 옮길 수 있는 날, 체크할 수 있는 날)을 연결 줄의 시간을 재는 시계(local_now)와 같은 시계로 정한다."""
        return GoalStore(self.goals_db_path, now=self.local_now)

    def _read_day(self, raw_query: str) -> date | None:
        try:
            # 빈 값(`day=…&day=`, `x=`)도 남겨 한 칸만 받는 검사가 보게 한다
            return one_day(parse_qs(raw_query, keep_blank_values=True))
        except ValueError as exc:
            self._send_error(400, api_error.INVALID_REQUEST, str(exc))
            return None

    def _day_seconds(self, day: date, applied: list[Goal]) -> Seconds | None:
        """그날 적용된 목표들의 연결 대상별 활성 시간. 연결이 없거나 아직 오지 않은 날이면 기록 DB를 열지 않는다.
        기록 DB를 못 읽으면 503, 이 PC의 시간대로 바꿀 수 없는 먼 날이면 400을 보내고 None."""
        now = self.local_now()
        if day > now.date() or not any(goal.links() for goal in applied):
            return {}, {}
        try:
            start = local_midnight(day)
            end = min(local_midnight(day + timedelta(days=1)), now)
        except (OverflowError, OSError, ValueError):
            # Windows는 1970년 이전도 OSError다. 처리하지 않으면 500이 된다.
            self._send_error(400, api_error.INVALID_REQUEST, "day가 이 PC의 시간대로 바꿀 수 있는 날짜 범위를 벗어났어요.")
            return None
        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                return active_seconds_by_target(conn, start, end, browsers_with_sites(applied))
            finally:
                conn.close()
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return None

    def _get_day_tasks(self, raw_query: str) -> None:
        """GET /api/tasks?day=YYYY-MM-DD — 모든 목표와 기타의 그날 줄 목록(목표 전체·홈 카드·보고서 화면)."""
        day = self._read_day(raw_query)
        if day is None:
            return
        try:
            with self._open_goals() as store:
                current = store.list_goals()
                # 지운 목표의 그날 설정은 응답에 없으니 재지도 않는다(기록 DB를 못 읽어도 기타 할 일은 보인다)
                current_ids = {goal.id for goal in current}
                applied = [goal for goal in goals_for_day(store, day, current) if goal.id in current_ids]
                tasks = store.tasks.on_day(day)
                checks = store.tasks.link_checks(day)
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        seconds = self._day_seconds(day, applied)
        if seconds is None:
            return
        self._send_json(200, day_tasks_payload(day, current, applied, tasks, checks, *seconds))

    def _get_goal_tasks(self, goal_id: int, raw_query: str) -> None:
        """GET /api/goals/<id>/tasks?day=YYYY-MM-DD — 목표 하나의 그날 줄 목록(목표 화면의 할 일 구역)."""
        day = self._read_day(raw_query)
        if day is None:
            return
        try:
            with self._open_goals() as store:
                current = store.list_goals()
                if not any(goal.id == goal_id for goal in current):
                    self._not_found(GOAL_NOT_FOUND)
                    return
                applied = next((goal for goal in goals_for_day(store, day, current) if goal.id == goal_id), None)
                tasks = [task for task in store.tasks.on_day(day) if task.goal_id == goal_id]
                checks = store.tasks.link_checks(day).get(goal_id, set())
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        seconds = self._day_seconds(day, [] if applied is None else [applied])
        if seconds is None:
            return
        self._send_json(200, {"day": day.isoformat(), **goal_day_json(goal_id, applied, tasks, checks, *seconds)})

    def _write_task(self, read_body: Callable[[dict], Callable[[GoalStore], GoalTask | None]], status: int) -> None:
        """할 일 쓰기의 공통 흐름: 출처·본문 검사 → 본문을 읽어 만든 쓰기를 한 번 → 실패는 goals의 오류마다 정한 응답. 할 일을 돌려주면 그것을, 아니면 204."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            write = read_body(read_json_object(self.headers, self.rfile))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        self._run_write(write, status)

    def _run_write(self, write: Callable[[GoalStore], GoalTask | None], status: int) -> None:
        try:
            with self._open_goals() as store:
                task = write(store)
        except TaskNotFoundError:
            self._not_found(TASK_NOT_FOUND)
            return
        except GoalNotFoundError:
            self._not_found(GOAL_NOT_FOUND)
            return
        except StaleRevisionError:
            self._send_error(409, api_error.CONFLICT, "다른 곳에서 이 할 일을 먼저 고쳤어요. 다시 불러와 주세요.")
            return
        except GoalValidationError as error:
            self._send_json(400, validation_error_body(error))
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        if task is None:
            self._send_empty(204)
        else:
            self._send_json(status, task_json(task))

    def _create_task(self) -> None:
        def read(body: dict) -> Callable[[GoalStore], GoalTask]:
            fields = task_create_fields(body)
            return lambda store: store.tasks.create(**fields)

        self._write_task(read, 201)

    def _change_task(self, task_id: int) -> None:
        def read(body: dict) -> Callable[[GoalStore], GoalTask]:
            change = task_change(body)
            return lambda store: change(store.tasks, task_id)

        self._write_task(read, 200)

    def _move_task(self, task_id: int) -> None:
        """옮겨 간 새 할 일을 201로 답한다(옛 줄은 그날에 "옮김"으로 남는다)."""

        def read(body: dict) -> Callable[[GoalStore], GoalTask]:
            day = move_day(body)
            return lambda store: store.tasks.move(task_id, day)

        self._write_task(read, 201)

    def _set_link_check(self, goal_id: int) -> None:
        def read(body: dict) -> Callable[[GoalStore], None]:
            fields = link_check_fields(body)
            return lambda store: store.tasks.set_link_check(goal_id, **fields)

        self._write_task(read, 204)

    def _delete_task(self, task_id: int) -> None:
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            reject_body(self.headers)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        self._run_write(lambda store: store.tasks.delete(task_id), 204)

    # 이 영역의 경로 → 처리 함수(전체 일치). `__main__`이 영역마다 이 표를 모은다.
    ROUTES: ClassVar[tuple[Route, ...]] = (
        Route("GET", exact("/api/tasks"), lambda h, m, q: h._get_day_tasks(q), answers=shapes.DayTasks),
        Route("POST", exact("/api/tasks"), lambda h, m, q: h._create_task(), answers=shapes.Task),
        Route("PATCH", _TASK_PATH, lambda h, m, q: h._change_task(int(m[1])), answers=shapes.Task),
        Route("DELETE", _TASK_PATH, lambda h, m, q: h._delete_task(int(m[1])), answers=None),
        Route("POST", _TASK_MOVE_PATH, lambda h, m, q: h._move_task(int(m[1])), answers=shapes.Task),
        Route("GET", _GOAL_TASKS_PATH, lambda h, m, q: h._get_goal_tasks(int(m[1]), q), answers=shapes.GoalTasks),
        Route("PUT", _LINK_CHECKS_PATH, lambda h, m, q: h._set_link_check(int(m[1])), answers=None),
    )
