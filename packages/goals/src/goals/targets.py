"""구간의 목표량 — 달성률(수행 시간 ÷ 목표량)의 분모. "그날 어떤 목표가 몇 분이었나"의 유일한 원본.

정의:
- 하루의 목표 설정 = 그날의 스냅샷을 기록했으면 그것(목표를 나중에 바꿔도 지난 날이 바뀌지 않는다. 그날 적용된 목표가 없었다는 기록이면
  목표 없음), 기록하지 않았으면 지금 목표 중
  그 요일(월=0 … 일=6)에 적용되고 **기간 안**인 것(`Goal.applies_on`). 서버로 올리는 날짜별 달성(`goalsync.daily`)과 같은 규칙이다.
- 구간의 목표량(분) = 구간의 각 날짜에 그날 적용된 목표의 하루 목표 분을 더한 것. 쉬는 요일(목표를 적용하지 않는 요일)은 더하지 않는다.
  아직 오지 않은 날(이번 주의 남은 날)도 그 요일에 적용되는 목표라면 더한다 — 구간 전체의 목표에 얼마나 다가갔는지를 보여 준다.
- 달성률 = 수행 시간 ÷ 구간의 목표량. 목표량이 0이면(구간에 적용되는 날이 없다) 달성률은 없다. 100%를 넘을 수 있다.

날짜의 경계는 이 PC의 로컬 시간대 자정이다(구간을 정하는 화면과 같은 시계).
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Protocol

from goals.daily_report import DAY_OFF, DAY_OUTSIDE, DAY_TARGET, ReportDay
from goals.models import Goal, GoalSnapshot, SiteTarget


class DayRecords(Protocol):
    """이 모듈이 읽는 하루 스냅샷(GoalStore가 갖췄다). 저장소 클래스를 가져오지 않아 저장소 안쪽(할 일 저장)도 이 규칙을 그대로 쓸 수 있다."""

    def list_goals(self) -> list[Goal]: ...

    def snapshot_recorded(self, day: date) -> bool: ...

    def snapshots(self, day: date) -> list[GoalSnapshot]: ...

    def day_links(self, day: date) -> dict[int, tuple[tuple[str, ...], tuple[SiteTarget, ...]]] | None: ...


def goals_for_day(store: DayRecords, day: date, current: Sequence[Goal]) -> list[Goal]:
    """그날 적용된 목표 설정. 스냅샷을 기록한 날이면 스냅샷(비어 있으면 그날은 목표가 없었다), 아니면 지금 목표 중 그 요일에 적용되는 것.

    기록하지 않은 날은 마지막으로 목표를 바꾼 뒤의 날이다 — 그 뒤로 바뀐 적이 없으니 지금 설정이 곧 그날의 설정이다(GoalStore의 하루 스냅샷).

    연결의 하루 분도 그날의 것이다(goals.tasks의 연결 줄이 지난 날을 그날의 값으로 판단한다).

    기간도 그날의 것이다: 기록은 그날 기간 안이던 목표만 담으므로, 기록한 날을 **지금 기간으로 다시 거르지 않는다** — 시작일을 오늘 이후로 옮겨도
    지난 날의 목표량은 그대로다(시작일을 오늘 이후로만 정하게 한 것과 같은 원칙). 기록하지 않은 날만 지금 목표의 요일·기간으로 정한다.
    지금 없는(지운) 목표의 스냅샷은 그대로 둔다.
    """
    if store.snapshot_recorded(day):
        snapshots = store.snapshots(day)
        return [
            Goal(
                id=snap.goal_id,
                name=snap.name,
                daily_target_minutes=snap.daily_target_minutes,
                weekdays=frozenset(range(7)),
                processes=snap.processes,
                created_at="",
                updated_at="",
                sites=snap.sites,
                link_minutes=snap.link_minutes,
            )
            for snap in snapshots
        ]
    return [goal for goal in current if goal.applies_on(day)]


def goals_counting_on(store: DayRecords, day: date, current: Sequence[Goal]) -> list[Goal]:
    """그날 수행 시간을 세는 목표와 **그날의 연결**(goals.progress의 분자). 요일과는 무관하다(쉬는 날의 시간도 센다).
    그날을 기록했으면 그날 기간 안이던 목표와 그날의 연결로(지금 기간으로 다시 거르지 않는다 — goals_for_day와 같다), 아니면(마지막으로 바꾼 뒤의 날)
    지금 목표 중 그날 기간 안인 것과 지금 연결로 센다.

    연결을 나중에 바꿔도 지난 날의 수행 시간이 바뀌지 않게 하려는 것이다 — 목표량(goals_for_day)과 같은 원칙. 그날 아직 없던 목표는 센 것이 없다.
    """
    links = store.day_links(day)
    counting: list[Goal] = []
    for goal in current:
        if links is None:
            if goal.covers(day):
                counting.append(goal)
        elif goal.id in links:
            processes, sites = links[goal.id]
            counting.append(replace(goal, processes=processes, sites=sites))
    return counting


def counting_segments(store: DayRecords, days: Sequence[date], current: Sequence[Goal]) -> list[tuple[list[date], list[Goal]]]:
    """연속된 날 중 세는 목표·연결이 같은 날끼리 묶는다(그날의 연결, goals_counting_on). 조각마다 활동 시간을 한 번만 재면 된다 —
    연결을 바꾼 적이 없는 구간은 한 조각이다."""
    segments: list[tuple[list[date], list[Goal]]] = []
    for day in days:
        counting = goals_counting_on(store, day, current)
        if segments and segments[-1][1] == counting and segments[-1][0][-1] + timedelta(days=1) == day:
            segments[-1][0].append(day)
        else:
            segments.append(([day], counting))
    return segments


def local_midnight(day: date, tz: tzinfo | None = None) -> datetime:
    """그날 0시(tz 기준, 기본은 이 PC의 시간대) — days_between과 같은 날짜 경계. 서머타임 날도 그날의 자정을 직접 구한다."""
    return local_time(day, time.min, tz)


def local_time(day: date, clock: time, tz: tzinfo | None = None) -> datetime:
    """그날의 벽시계 시각 clock(tz 기준, 기본은 이 PC의 시간대) — 보고서 알림처럼 "매일 이 시각"을 구할 때 쓴다.

    자정에 시간을 더하면 자정의 오프셋이 그대로 남아 서머타임이 바뀌는 날 한 시간 어긋나므로, 날짜와 시각을 먼저 합친 뒤 그 시각의 오프셋을 구한다.
    """
    return datetime.combine(day, clock, tzinfo=tz) if tz is not None else datetime.combine(day, clock).astimezone()


def days_between(start: datetime, end: datetime, tz: tzinfo | None = None) -> list[date]:
    """구간 [start, end)이 걸치는 날짜들(tz 기준, 기본은 이 PC의 시간대). 시각에는 타임존이 있어야 한다.

    끝은 포함하지 않는다 — 자정에 끝나는 구간은 마지막 날이 하루 전이다. 끝이 시작보다 앞서거나 같으면 시작한 날 하루로 본다.
    """
    first = start.astimezone(tz).date()
    last = (end - timedelta(microseconds=1)).astimezone(tz).date() if end > start else first
    return [first + timedelta(days=offset) for offset in range((last - first).days + 1)]


def period_target_minutes(store: DayRecords, days: Sequence[date]) -> dict[int, int]:
    """지금 있는 목표마다의 구간 목표량(분). 구간에 한 번도 적용되지 않은 목표는 0이다.

    지금 없는 목표(지운 목표)의 지난 스냅샷은 세지 않는다 — 화면이 보여 주는 목표는 지금 있는 것뿐이다.
    """
    current = store.list_goals()
    totals = {goal.id: 0 for goal in current}
    for day in days:
        for goal in goals_for_day(store, day, current):
            if goal.id in totals:
                totals[goal.id] += goal.daily_target_minutes
    return totals


def report_day(store: DayRecords, goal_id: int, day: date, current: Sequence[Goal], *, tz: tzinfo | None = None) -> ReportDay:
    """그날이 이 목표에 어떤 날이었는가(하루 스냅샷 기준).

    - 목표를 만들기 전(만든 시각을 tz의 날짜로 — None이면 이 PC의 시간대)이거나 기간 밖이면 DAY_OUTSIDE.
    - 그날 연결이 하나도 없었으면 DAY_OUTSIDE — 하루 스냅샷은 연결을 행으로만 남겨 기간 밖과 구별되지 않고, 어차피 잴 수 있는 시간이 없다.
    - 그날의 목표(`goals_for_day`)에 없으면 목표 없는 요일(DAY_OFF), 있으면 DAY_TARGET — 이름도 그날의 것이다(스냅샷이 없는 요일은 지금 이름).
    """
    goal = next((item for item in current if item.id == goal_id), None)
    if goal is None or day < datetime.fromisoformat(goal.created_at).astimezone(tz).date():
        return ReportDay(DAY_OUTSIDE, None, 0)
    counting = next((item for item in goals_counting_on(store, day, current) if item.id == goal_id), None)
    if counting is None or not (counting.processes or counting.sites):
        return ReportDay(DAY_OUTSIDE, None, 0)
    applied = next((item for item in goals_for_day(store, day, current) if item.id == goal_id), None)
    if applied is None:
        return ReportDay(DAY_OFF, counting, 0)
    return ReportDay(DAY_TARGET, replace(counting, name=applied.name), applied.daily_target_minutes)
