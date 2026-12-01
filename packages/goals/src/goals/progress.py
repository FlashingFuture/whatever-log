"""목표별 수행 시간 — "연결한 프로세스의 활성 시간 합"이라는 정의의 유일한 원본.

화면(홈 요약)·서버로 보낼 달성 수치·메일 리포트가 같은 뜻의 숫자를 쓰도록, 계산을 여기 한곳에 둔다.
입력은 목표 목록과 "프로세스 이름 → 구간의 활성(active) 시간(초)"이다(aggregation의 usage_by_range
결과에서 뽑는다) — 이 패키지는 기록 DB를 읽지 않는다.

정의:
- 목표의 수행 시간 = 그 목표에 연결된 프로세스들과 사이트들의 활성 시간 합(유휴·백그라운드는 세지 않는다).
  사이트의 시간은 그 브라우저가 foreground였던 시간 중 그 도메인에 쓴 시간이다.
- 요일은 곱하지 않는다: 어느 요일에 쌓인 시간이든 구간 안의 연결 프로세스 활성 시간을 센다(요일은
  목표량 계산에만 쓰인다 — 구간의 목표량과 달성률의 정의는 `goals.targets`).
- 한 프로세스(사이트)는 하나의 목표에만 연결돼 있고, 브라우저 전체와 그 안의 사이트는 함께 연결할 수
  없어서(저장소가 보장) 같은 시간이 두 번 세어지지 않는다.
- 프로세스 이름은 대소문자를 구분하지 않고 맞춰 본다(process_key).
- **기간이 있는 목표는 기간 안의 날만 센다**(목표량·수행 시간 모두): 입력으로 주는 활동 시간은 목표마다 그 목표의 기간과 구간의 교집합(`period_window`)에서 잰 것이어야 한다.
  기간이 없으면 구간 전체다.
- **연결은 날마다 그날의 것**이다: 구간 안에서 연결을 바꿨으면 날마다 그때 연결했던 것의 시간만 센다(`compute_progress_by_segments`, 조각은 `goals.targets.counting_segments`).
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time, timedelta

from goals.models import Goal, SiteTarget
from goals.validation import process_key, site_key


@dataclass(frozen=True)
class ProcessTime:
    """프로세스 하나의 활성 시간(초)."""

    process: str
    active_seconds: float


@dataclass(frozen=True)
class SiteTime:
    """브라우저에서 본 사이트 하나의 활성 시간(초)."""

    browser: str
    domain: str
    active_seconds: float


@dataclass(frozen=True)
class GoalProgress:
    """목표 하나의 수행 시간. processes·sites는 연결된 것 전부(시간이 0이어도)를 연결 목록 순서로 담는다."""

    goal_id: int
    name: str
    active_seconds: float
    processes: tuple[ProcessTime, ...]
    sites: tuple[SiteTime, ...] = ()


@dataclass(frozen=True)
class ProgressSummary:
    """모든 목표를 합친 요약. top은 연결된 프로세스·사이트 중 활성 시간이 가장 긴 것(전부 0이면 None).

    top이 사이트면 TopTarget.site에 도메인이 들어가고 process는 그 사이트를 본 브라우저다.
    """

    active_seconds: float
    top: "TopTarget | None"


@dataclass(frozen=True)
class TopTarget:
    """가장 길게 수행한 연결 대상. 프로세스면 site가 None, 사이트면 site가 도메인이고 process는 브라우저."""

    process: str
    active_seconds: float
    site: str | None = None


PairOfMaps = tuple[Mapping[str, float], Mapping[tuple[str, str], float] | None]


def period_window(goal: Goal, start: datetime, end: datetime) -> tuple[datetime, datetime] | None:
    """구간 [start, end)와 목표의 기간(로컬 날짜, 양끝 포함)이 겹치는 부분. 기간이 없으면 구간 그대로, 겹치지 않으면 None.

    기간의 경계는 이 PC의 로컬 시간대 자정이다(구간을 정하는 화면과 같은 시계). 돌려주는 시각은 start·end와 같은 시간대의 값이다.
    """
    if goal.start_date is None or goal.end_date is None:
        return start, end
    first = datetime.combine(goal.start_date, time.min).astimezone().astimezone(UTC)
    after = datetime.combine(goal.end_date + timedelta(days=1), time.min).astimezone().astimezone(UTC)
    window_start = max(start.astimezone(UTC), first)
    window_end = min(end.astimezone(UTC), after)
    return (window_start, window_end) if window_start < window_end else None


def compute_progress(
    goals: Sequence[Goal],
    active_seconds_by_process: Mapping[str, float],
    active_seconds_by_site: Mapping[tuple[str, str], float] | None = None,
) -> tuple[list[GoalProgress], ProgressSummary]:
    """목표들의 수행 시간과 전체 요약을 계산한다(모든 목표가 같은 활동 시간 표를 쓴다).

    active_seconds_by_process의 키는 기록된 프로세스 이름이다. 대소문자만 다른 이름이 따로 기록돼
    있으면(Windows 파일 이름은 대소문자를 구분하지 않는다) 같은 프로세스로 보고 합친다. 시간이 같은
    대상끼리는 이름(대소문자 무시) 순서로 먼저 오는 쪽이 top이다.

    active_seconds_by_site의 키는 (브라우저 프로세스 이름, 도메인)이다. 사이트 연결이 없으면 생략한다.
    """
    return compute_progress_per_goal(goals, lambda _goal: (active_seconds_by_process, active_seconds_by_site))


Segment = tuple[Sequence[Goal], Mapping[str, float], Mapping[tuple[str, str], float]]


def compute_progress_by_segments(
    goals: Sequence[Goal], segments: Iterable[Segment]
) -> tuple[list[GoalProgress], ProgressSummary]:
    """구간을 나눈 조각마다(그 조각에서 세는 목표와 **그 조각의 연결**, 그 조각의 활동 시간 표) 연결한 대상의 시간만 더해 목표마다 하나의 수행
    시간으로 합친다(goals.targets.counting_segments). 연결을 바꾼 목표는 조각마다 그때 연결했던 것의 시간만 센다.

    goals는 지금 목표들이다. 목표마다의 연결 목록(화면의 "연결한 프로세스·사이트")은 지금 연결에, 구간 안에서 예전에 연결했던 것을 덧붙인 것이다
    (지금 연결은 시간이 0이어도 보인다). 조각에 없는 목표(그 날들에 기간 밖이었거나 아직 없던 목표)는 그 날들의 시간을 세지 않는다.
    """
    by_process: dict[int, dict[str, float]] = {goal.id: {} for goal in goals}
    by_site: dict[int, dict[tuple[str, str], float]] = {goal.id: {} for goal in goals}
    earlier_processes: dict[int, dict[str, str]] = {goal.id: {} for goal in goals}
    earlier_sites: dict[int, dict[str, SiteTarget]] = {goal.id: {} for goal in goals}
    for counting, active, active_sites in segments:
        for goal in counting:
            if goal.id not in by_process:
                continue  # 지금 없는(지운) 목표
            keys = {process_key(process) for process in goal.processes}
            table = by_process[goal.id]
            for name, seconds in active.items():
                if process_key(name) in keys:
                    table[name] = table.get(name, 0.0) + seconds
            site_keys = {site_key(site.browser, site.domain) for site in goal.sites}
            site_table = by_site[goal.id]
            for (browser, domain), seconds in active_sites.items():
                if site_key(browser, domain) in site_keys:
                    site_table[(browser, domain)] = site_table.get((browser, domain), 0.0) + seconds
            for process in goal.processes:
                earlier_processes[goal.id].setdefault(process_key(process), process)
            for site in goal.sites:
                earlier_sites[goal.id].setdefault(site_key(site.browser, site.domain), site)

    def with_earlier_links(goal: Goal) -> Goal:
        """지금 연결 뒤에, 구간 안에서 예전에 연결했던 것(지금은 없는 것)을 덧붙인다."""
        now_keys = {process_key(process) for process in goal.processes}
        now_site_keys = {site_key(site.browser, site.domain) for site in goal.sites}
        return replace(
            goal,
            processes=goal.processes
            + tuple(name for key, name in earlier_processes[goal.id].items() if key not in now_keys),
            sites=goal.sites + tuple(site for key, site in earlier_sites[goal.id].items() if key not in now_site_keys),
        )

    return compute_progress_per_goal(
        [with_earlier_links(goal) for goal in goals], lambda goal: (by_process[goal.id], by_site[goal.id])
    )


def compute_progress_per_goal(
    goals: Sequence[Goal],
    source: Callable[[Goal], PairOfMaps],
) -> tuple[list[GoalProgress], ProgressSummary]:
    """목표마다 **자기 활동 시간 표**로 수행 시간을 계산한다. 기간이 있는 목표는 기간 안에서만 잰 표를 받는다(`period_window`)."""
    progress: list[GoalProgress] = []
    for goal in goals:
        by_process, by_site = source(goal)
        seconds_by_key: dict[str, float] = {}
        for name, seconds in by_process.items():
            key = process_key(name)
            seconds_by_key[key] = seconds_by_key.get(key, 0.0) + seconds
        site_seconds_by_key: dict[str, float] = {}
        for (browser, domain), seconds in (by_site or {}).items():
            key = site_key(browser, domain)
            site_seconds_by_key[key] = site_seconds_by_key.get(key, 0.0) + seconds
        times = tuple(
            ProcessTime(process, seconds_by_key.get(process_key(process), 0.0)) for process in goal.processes
        )
        site_times = tuple(
            SiteTime(site.browser, site.domain, site_seconds_by_key.get(site_key(site.browser, site.domain), 0.0))
            for site in goal.sites
        )
        progress.append(
            GoalProgress(
                goal_id=goal.id,
                name=goal.name,
                active_seconds=sum(time.active_seconds for time in times) + sum(time.active_seconds for time in site_times),
                processes=times,
                sites=site_times,
            )
        )

    candidates = [
        (TopTarget(time.process, time.active_seconds), process_key(time.process))
        for item in progress
        for time in item.processes
    ] + [
        (TopTarget(time.browser, time.active_seconds, time.domain), site_key(time.browser, time.domain))
        for item in progress
        for time in item.sites
    ]
    # 밀리초로 반올림해 비교한다(float 합 오차로 동률 판정이 깨지지 않게 — aggregation과 같은 이유).
    ranked = sorted(candidates, key=lambda pair: (-round(pair[0].active_seconds, 3), pair[1]))
    top = ranked[0][0] if ranked and ranked[0][0].active_seconds > 0 else None
    return progress, ProgressSummary(
        active_seconds=sum(item.active_seconds for item in progress), top=top
    )
