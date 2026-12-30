"""목표 할 일의 규칙 — 그날 할 일의 입력 검사와 "그날의 줄 목록" 판단의 유일한 원본(docs/goals.md "할 일").

목표 하나의 그날 목록은 두 종류의 줄이다.

- **연결 줄**: 목표에 연결한 프로세스·사이트마다 한 줄. 그날 목표가 적용되는 날에만 있다(쉬는 요일·기간 밖은 없다). 연결에 하루 분을 정해 두면
  그날 그 대상의 활성 시간이 그만큼 되면 저절로 완료(`auto`)이고 손 체크는 보지 않는다. 정하지 않았으면 손으로 체크한다(`manual`).
- **그날 할 일**: 사용자가 그날 그 목표로 적은 할 일(`GoalTask`). 손으로 체크한다. 다른 날로 옮긴 줄은 완료가 아니고 옮겨 간 날이 붙는다.

"기타"(목표 없는 할 일)는 그날 할 일만 있다. 목표의 달성률은 지금처럼 시간 기준이고 할 일의 완료와 섞지 않는다(`task_counts`는 따로 보인다).
이 모듈은 저장소·기록 DB를 읽지 않는다 — 그날의 목표 설정(goals.targets.goals_for_day)과 활성 시간(aggregation.active_seconds_by_target)을 받는다.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from goals.errors import FieldError
from goals.models import Goal, GoalTask
from goals.validation import check_date, check_text, link_name_key, process_key, site_key

TITLE_MAX_CHARS = 100
# 목표(기타 포함)마다 하루에 둘 수 있는 할 일 수. 옮겨 간 줄(지난 날에 남은 기록)은 세지 않는다.
MAX_TASKS_PER_DAY = 30
# 할 일을 적거나 옮길 수 있는 날: 오늘부터 앞으로 이만큼까지.
TASK_DAYS_AHEAD = 30

ITEM_PROCESS = "process"
ITEM_SITE = "site"
ITEM_TASK = "task"
DONE_AUTO = "auto"
DONE_MANUAL = "manual"


def check_title(value: Any, errors: list[FieldError]) -> str | None:
    """할 일 제목을 검사해 통과하면 NFC로 정규화한 제목, 아니면 errors에 한 건을 더하고 None. 목표 이름과 같은 검사이고 중복은 허용한다."""
    return check_text(value, errors, field="title", label="할 일", max_chars=TITLE_MAX_CHARS)


def check_task_day(value: Any, today: date, errors: list[FieldError], *, field: str = "day") -> date | None:
    """할 일을 적거나 옮길 날(`YYYY-MM-DD`)을 검사한다 — 오늘부터 앞으로 TASK_DAYS_AHEAD일까지. 통과하면 date, 아니면 errors에 한 건을 더하고 None."""
    day = check_date(field, "날짜", value, errors)
    if day is None:
        return None
    if not today <= day <= today + timedelta(days=TASK_DAYS_AHEAD):
        errors.append(FieldError(field, "range", f"할 일은 오늘부터 {TASK_DAYS_AHEAD}일 뒤까지의 날에 둘 수 있어요."))
        return None
    return day


@dataclass(frozen=True)
class DayItem:
    """그날 목록의 한 줄.

    kind는 `process`·`site`(연결 줄)나 `task`(그날 할 일). name은 연결 줄이면 프로세스 이름·사이트의 `브라우저/도메인`, 할 일이면 제목이다.
    seconds는 연결 줄의 그날 활성 시간(할 일은 None), daily_minutes는 연결 줄에 정한 하루 분(없으면 None).
    done_reason은 완료일 때 `auto`(하루 분에 닿음)나 `manual`(손 체크). task는 할 일 줄의 저장된 값(옮김·판 번호·id를 담는다).
    """

    kind: str
    name: str
    done: bool
    done_reason: str | None
    seconds: float | None = None
    daily_minutes: int | None = None
    task: GoalTask | None = None


def _seconds_by_key(by_process: Mapping[str, float], by_site: Mapping[tuple[str, str], float]) -> tuple[dict[str, float], dict[str, float]]:
    """기록의 이름별 시간을 비교 키별 합으로(goals.progress와 같은 맞춤 — 대소문자가 다르게 기록된 이름도 한 연결로 센다)."""
    processes: dict[str, float] = {}
    for name, seconds in by_process.items():
        key = process_key(name)
        processes[key] = processes.get(key, 0.0) + seconds
    sites: dict[str, float] = {}
    for (browser, domain), seconds in by_site.items():
        key = site_key(browser, domain)
        sites[key] = sites.get(key, 0.0) + seconds
    return processes, sites


def _link_item(kind: str, name: str, seconds: float, minutes: int | None, checked: bool) -> DayItem:
    """연결 줄 하나. 하루 분이 있으면 시간으로만 판단하고(손 체크는 보지 않는다), 없으면 손 체크를 따른다."""
    if minutes is not None:
        done = seconds >= minutes * 60
        return DayItem(kind, name, done, DONE_AUTO if done else None, seconds, minutes)
    return DayItem(kind, name, checked, DONE_MANUAL if checked else None, seconds, None)


def _task_item(task: GoalTask) -> DayItem:
    """그날 할 일 줄 하나. 옮긴 줄은 완료가 아니다(옮겨 간 날에서 체크한다)."""
    return DayItem(ITEM_TASK, task.title, task.done, DONE_MANUAL if task.done else None, task=task)


def day_items(
    applied: Goal | None,
    tasks: Sequence[GoalTask],
    *,
    checks: Collection[tuple[str, str]] = (),
    by_process: Mapping[str, float] | None = None,
    by_site: Mapping[tuple[str, str], float] | None = None,
) -> list[DayItem]:
    """목표 하나(또는 기타)의 그날 줄 목록: 연결 줄(프로세스, 사이트 순 — 연결 목록 순서)이 위, 그날 할 일(만든 순서)이 아래.

    applied는 **그날 적용된** 목표 설정이다(goals.targets.goals_for_day의 것 — 지난 날은 그날의 연결·하루 분). 그날 목표가 적용되지 않았거나 기타면 None이고
    연결 줄 없이 할 일만 있다. tasks는 그 목표(기타)의 그날 할 일, checks는 그날 손 체크한 연결 (종류, 이름)들,
    by_process·by_site는 그날(0시~24시) 활성 시간(초, aggregation.active_seconds_by_target의 모양)이다.
    """
    items: list[DayItem] = []
    if applied is not None:
        processes, sites = _seconds_by_key(by_process or {}, by_site or {})
        # 체크는 대소문자를 무시하는 연결 키로 맞춘다 — 같은 날 연결 이름의 표기만 바꿔 저장해도 체크가 남는다.
        checked = {(kind, link_name_key(kind, name)) for kind, name in checks}
        for process in applied.processes:
            items.append(
                _link_item(
                    ITEM_PROCESS,
                    process,
                    processes.get(process_key(process), 0.0),
                    applied.minutes_for(ITEM_PROCESS, process),
                    (ITEM_PROCESS, process_key(process)) in checked,
                )
            )
        for site in applied.sites:
            name = f"{site.browser}/{site.domain}"
            items.append(
                _link_item(
                    ITEM_SITE,
                    name,
                    sites.get(site_key(site.browser, site.domain), 0.0),
                    applied.minutes_for(ITEM_SITE, name),
                    (ITEM_SITE, site_key(site.browser, site.domain)) in checked,
                )
            )
    items.extend(_task_item(task) for task in sorted(tasks, key=lambda task: task.id))
    return items


def task_counts(items: Sequence[DayItem]) -> tuple[int, int]:
    """그날 목록의 (완료 수, 전체 수) — 화면의 "할 일 3/5". 옮겨 간 줄은 그날 할 일이 아니라 세지 않는다(옮겨 간 날에서 센다)."""
    counted = [item for item in items if item.task is None or not item.task.moved]
    return sum(1 for item in counted if item.done), len(counted)
