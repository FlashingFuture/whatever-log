"""저장 모양과 값 객체 사이의 변환 — 요일 비트 마스크, 날짜 글자, 연결 이름, 그리고 목표 읽기.

같은 설정이면 언제 읽어도 같은 값이 되게 연결은 비교 키 순으로 정렬한다(Goal과 GoalSnapshot이 같은 순서).
"""

import sqlite3
from datetime import date

from goals.links import KIND_PROCESS, KIND_SITE, link_name_key, process_key, site_key, site_link_name
from goals.models import Goal, LinkMinutes, SiteTarget


def iso(day: date | None) -> str | None:
    return None if day is None else day.isoformat()


def weekday_mask(weekdays: frozenset[int]) -> int:
    return sum(1 << day for day in weekdays)


def weekdays_from_mask(mask: int) -> frozenset[int]:
    return frozenset(day for day in range(7) if mask & (1 << day))


def sorted_processes(names: list[str]) -> tuple[str, ...]:
    return tuple(sorted(names, key=process_key))


def sorted_link_minutes(items: list[LinkMinutes]) -> tuple[LinkMinutes, ...]:
    return tuple(sorted(items, key=lambda item: (item.kind, link_name_key(item.kind, item.name))))


def site_name(site: SiteTarget) -> str:
    return site_link_name(site.browser, site.domain)


def sites_from_names(names: list[str]) -> tuple[SiteTarget, ...]:
    sites = [SiteTarget(browser, domain) for browser, _, domain in (name.partition("/") for name in names)]
    return tuple(sorted(sites, key=lambda site: site_key(site.browser, site.domain)))


def read_goals(conn: sqlite3.Connection) -> list[Goal]:
    """목표와 연결을 한 문장으로 읽는다 — 다른 프로세스의 쓰기가 끼어도 한쪽만 바뀐 결과를 보지 않는다. 만든 순서."""
    rows = conn.execute(
        "SELECT g.id, g.name, g.daily_target_minutes, g.weekdays, g.created_at, g.updated_at, g.start_date, g.end_date, g.revision, "
        "t.kind, t.name, t.daily_minutes "
        "FROM goals g LEFT JOIN goal_targets t ON t.goal_id = g.id "
        "ORDER BY g.id"
    ).fetchall()
    goals: dict[int, tuple[tuple, list[str], list[str], list[LinkMinutes]]] = {}
    for goal_id, name, minutes, weekdays, created_at, updated_at, start_date, end_date, revision, kind, target, link_minutes in rows:
        _, processes, sites, per_link = goals.setdefault(
            goal_id, ((goal_id, name, minutes, weekdays, created_at, updated_at, start_date, end_date, revision), [], [], [])
        )
        if kind == KIND_PROCESS:
            processes.append(target)
        elif kind == KIND_SITE:
            sites.append(target)
        if kind is not None and link_minutes is not None:
            per_link.append(LinkMinutes(kind, target, link_minutes))
    return [
        Goal(
            id=head[0],
            name=head[1],
            daily_target_minutes=head[2],
            weekdays=weekdays_from_mask(head[3]),
            processes=sorted_processes(processes),
            created_at=head[4],
            updated_at=head[5],
            sites=sites_from_names(sites),
            start_date=None if head[6] is None else date.fromisoformat(head[6]),
            end_date=None if head[7] is None else date.fromisoformat(head[7]),
            revision=head[8],
            link_minutes=sorted_link_minutes(per_link),
        )
        for head, processes, sites, per_link in goals.values()
    ]


def read_goal(conn: sqlite3.Connection, goal_id: int) -> Goal | None:
    return next((goal for goal in read_goals(conn) if goal.id == goal_id), None)
