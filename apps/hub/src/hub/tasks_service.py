"""목표 할 일 API의 HTTP와 무관한 부분 — 본문 해석과 응답 모양(소켓 없이 시험한다).

무엇이 그날의 줄이고 언제 완료인지는 packages/goals(`tasks`)가 정하고, 여기는 그 결과를 응답 모양(hubapi의 `DayTasks`·`GoalTasks`·`Task`)으로 옮긴다.
입력 값 자체의 검사(제목·날짜·30개 한도)도 goals가 하고, 여기는 본문이 어느 요청인지와 칸의 타입만 본다. 요청의 검사(출처·본문 형식)는 request_checks다.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import date
from typing import Any

from common import api_error
from goals import DayItem, Goal, GoalTask, TaskStore, day_items, task_counts

from hub.goals_service import take_base_revision
from hub.request_checks import BadRequest

_TASK_FIELDS = {"goal_id", "day", "title"}
_LINK_CHECK_FIELDS = {"day", "kind", "name", "checked"}
# SQLite 정수의 상한 — 넘는 번호는 저장소에 넘기면 OverflowError(500)가 난다
_MAX_ID = 2**63 - 1


def _bad(message: str) -> BadRequest:
    return BadRequest(400, api_error.INVALID_REQUEST, message)


def _goal_id(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= _MAX_ID:
        raise _bad("goal_id는 목표 번호(양의 정수)여야 해요.")
    return value


def _flag(body: dict[str, Any], name: str) -> bool:
    value = body[name]
    if not isinstance(value, bool):
        raise _bad(f"{name}은 true나 false여야 해요.")
    return value


def task_create_fields(body: dict[str, Any]) -> dict[str, Any]:
    """`POST /api/tasks`의 세 칸. goal_id는 목표 번호나 null(기타)이다. 제목·날짜는 goals가 칸별로 검사하도록 그대로 넘긴다."""
    if set(body) != _TASK_FIELDS:
        raise _bad("goal_id·day·title 세 칸을 보내야 해요.")
    goal_id = body["goal_id"]
    return {"goal_id": None if goal_id is None else _goal_id(goal_id), "day": body["day"], "title": body["title"]}


def task_change(body: dict[str, Any]) -> Callable[[TaskStore, int], GoalTask]:
    """`PATCH /api/tasks/<id>`의 본문이 어느 고치기인지 읽어, 할 일 저장소에 그것을 하는 함수로 돌려준다.

    본문은 {title, base_revision}(제목 — 읽은 판이 꼭 필요하다), {done}(완료 켜고 끄기), {goal_id}(기타를 목표에 연결) 중 하나다 — 섞으면 한쪽만 되고
    다른 쪽이 실패할 수 있어 받지 않는다.
    """
    fields = set(body)
    if fields == {"title", "base_revision"}:
        revision = take_base_revision(body)
        title = body["title"]
        return lambda tasks, task_id: tasks.rename(task_id, title, base_revision=revision)
    if fields == {"done"}:
        done = _flag(body, "done")
        return lambda tasks, task_id: tasks.set_done(task_id, done)
    if fields == {"goal_id"}:
        goal_id = _goal_id(body["goal_id"])
        return lambda tasks, task_id: tasks.link_to_goal(task_id, goal_id)
    raise _bad("고칠 칸은 {title, base_revision}, {done}, {goal_id} 중 하나여야 해요.")


def move_day(body: dict[str, Any]) -> Any:
    """`POST /api/tasks/<id>/move`의 옮겨 갈 날(검사는 goals)."""
    if set(body) != {"day"}:
        raise _bad("day(옮겨 갈 날) 한 칸만 보내야 해요.")
    return body["day"]


def link_check_fields(body: dict[str, Any]) -> dict[str, Any]:
    """`PUT /api/goals/<id>/link-checks`의 네 칸. 날·연결은 goals가 그날의 설정과 맞춰 검사한다."""
    if set(body) != _LINK_CHECK_FIELDS:
        raise _bad("day·kind·name·checked 네 칸을 보내야 해요.")
    return {"day": body["day"], "kind": body["kind"], "name": body["name"], "checked": _flag(body, "checked")}


def task_json(task: GoalTask) -> dict[str, Any]:
    return {
        "id": task.id,
        "goal_id": task.goal_id,
        "day": task.day.isoformat(),
        "title": task.title,
        "done": task.done,
        "done_at": task.done_at,
        "moved_to_day": None if task.moved_to_day is None else task.moved_to_day.isoformat(),
        "local_only": task.local_only,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
        "revision": task.revision,
    }


def _line_json(item: DayItem) -> dict[str, Any]:
    return {
        "kind": item.kind,
        "name": item.name,
        "done": item.done,
        "done_reason": item.done_reason,
        "active_seconds": item.seconds,
        "daily_minutes": item.daily_minutes,
        "task": None if item.task is None else task_json(item.task),
    }


def goal_day_json(
    goal_id: int | None,
    applied: Goal | None,
    tasks: Sequence[GoalTask],
    checks: Collection[tuple[str, str]],
    by_process: Mapping[str, float],
    by_site: Mapping[tuple[str, str], float],
) -> dict[str, Any]:
    """목표 하나(goal_id가 None이면 기타)의 그날 줄 목록. applied는 그날 적용된 그 목표의 설정(적용되지 않았거나 기타면 None)이다."""
    items = day_items(applied, tasks, checks=checks, by_process=by_process, by_site=by_site)
    done, total = task_counts(items)
    return {
        "goal_id": goal_id,
        "applied": applied is not None,
        "items": [_line_json(item) for item in items],
        "done": done,
        "total": total,
    }


def day_tasks_payload(
    day: date,
    current: Sequence[Goal],
    applied: Sequence[Goal],
    tasks: Sequence[GoalTask],
    checks: Mapping[int, Collection[tuple[str, str]]],
    by_process: Mapping[str, float],
    by_site: Mapping[tuple[str, str], float],
) -> dict[str, Any]:
    """모든 목표와 기타의 그날 줄 목록. 목표는 지금 목표 중 그날 적용되거나 그날 할 일이 있는 것(만든 순서) — 지운 목표는 그날 적용됐어도 뺀다
    (그 목표의 할 일은 이미 기타로 왔다)."""
    applied_by_id = {goal.id: goal for goal in applied}
    tasks_by_goal: dict[int | None, list[GoalTask]] = {}
    for task in tasks:
        tasks_by_goal.setdefault(task.goal_id, []).append(task)
    shown = [goal for goal in current if goal.id in applied_by_id or goal.id in tasks_by_goal]
    return {
        "day": day.isoformat(),
        "goals": [
            goal_day_json(
                goal.id, applied_by_id.get(goal.id), tasks_by_goal.get(goal.id, []), checks.get(goal.id, ()), by_process, by_site
            )
            for goal in shown
        ],
        "other": goal_day_json(None, None, tasks_by_goal.get(None, []), (), by_process, by_site),
    }
