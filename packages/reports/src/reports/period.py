"""구간(주·월) 보고서: 구간 안의 하루 보고서들을 합친 지표(docs/goals.md "구간 보고서").

구간 보고서는 **저장하지 않는다** — 열 때마다 하루 보고서로 계산한다. 하루 보고서는 작성한 뒤 바뀌지 않으므로 같은 구간은 늘 같은 값이다.

- 볼 날: 구간 안에서 어제까지. 아직 없는 날은 하루 보고서처럼 지금 작성한다(지난 60일 ~ 어제, 다음 날 00:05 뒤 — `write_report`).
  오래돼 작성할 수 없는 날과 아직 쓸 수 없는 날(어제, 00:05 전)은 빠진다 — "N일 중 M일"로 몇 날 치인지 알린다. 들어갈 목표가 없던 날은 센 날이다(더할 것이 없을 뿐).
- 목표 한 칸: 그 목표가 들어간 날들의 합 — 이 PC 시간, 목표량, 달성한 날 / 목표가 있던 날, 연결별 시간. %는 목표가 있던 날의 시간만 목표량에 견준다
  (목표 없는 요일의 시간까지 넣으면 하루도 넘기지 않았는데 100%를 넘는다 — 그 시간은 "이 PC"에만 들어간다). 이름과 연속 달성은 그 목표가 들어간 마지막 날의 것.
- 순서: 마지막 날의 보고서 순서(목표 목록 순서), 그 앞의 날에만 있던 목표는 뒤에.
- 지운 목표: 목표를 지우면 id가 다시 쓰일 수 있다. 지금 목표의 칸은 그 목표를 만든 날부터만 그 목표로 묶고, 그 앞의 칸(같은 id의 옛 목표)과
  지금 없는 목표의 칸은 id 없이(`goal_id=None`) 따로 묶는다 — 목표 하나를 보는 화면에 섞이지 않는다. 지운 목표끼리는 id로만 묶는다
  (같은 id를 받은 두 목표를 한 구간 안에서 모두 지운 경우만 합쳐진다 — 남은 기록으로는 가를 수 없다).
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path

from goals import REPORT_LOOKBACK_DAYS, DailyReport, GoalStore

from reports.writer import ReportNotReadyError, is_met, write_report

# 구간 보고서가 받는 가장 긴 구간(달 하나 — 정보 구조의 긴 구간은 주·월이다).
MAX_PERIOD_DAYS = 31


@dataclass(frozen=True)
class PeriodGoal:
    """구간 보고서의 목표 한 칸(지표만)."""

    goal_id: int | None  # 지금 없는 목표(지운 목표, 같은 id의 옛 목표)면 None
    goal_name: str
    minutes: int
    target_minutes: int
    target_day_minutes: int  # minutes 중 목표가 있던 날의 시간(%는 이것으로 — target_minutes와 같은 날들이다)
    met_days: int
    target_days: int
    streak: int
    links: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class PeriodReport:
    """구간 보고서. days는 구간 안에서 어제까지의 날 수, counted_days는 그중 센 날 수, waiting은 어제를 아직 쓸 수 없어 뺐는지(00:05 전)."""

    start: date
    end: date
    days: int
    counted_days: int
    waiting: bool
    goals: tuple[PeriodGoal, ...]


def period_report(
    store: GoalStore,
    recorder_db: Path,
    start: date,
    end: date,
    *,
    now: datetime,
    tz: tzinfo | None = None,
) -> PeriodReport:
    """start~end(양끝 포함)의 구간 보고서. 없는 날은 작성한다. 구간이 거꾸로이거나 MAX_PERIOD_DAYS보다 길면 ValueError(호출부가 검사한다).

    recorder.db를 읽지 못하면 sqlite3.Error가 그대로 올라간다(그때까지 작성한 날은 남는다 — 하루 보고서는 한 번만 쓰므로 다시 열면 이어서 쓴다).
    """
    if end < start or (end - start).days + 1 > MAX_PERIOD_DAYS:
        raise ValueError(f"구간은 1~{MAX_PERIOD_DAYS}일이어야 합니다.")
    today = now.astimezone(tz).date()  # tz가 None이면 이 PC의 날짜
    yesterday = today - timedelta(days=1)
    first_writable = today - timedelta(days=REPORT_LOOKBACK_DAYS)
    last = min(end, yesterday)

    reports: list[DailyReport] = []
    days = counted = 0
    waiting = False
    day = start
    # 오래된 날부터 쓴다 — 연속 달성은 앞날의 보고서를 이어 받으므로 날마다 멀리 거슬러 재지 않는다.
    while day <= last:
        days += 1
        report = store.daily_report(day)
        if report is None and first_writable <= day:
            try:
                report = write_report(store, recorder_db, day, now=now, tz=tz)
            except ReportNotReadyError:
                waiting = True
                day += timedelta(days=1)
                continue
            counted += 1  # 들어갈 목표가 없던 날(None)도 센 날이다
        elif report is not None:
            counted += 1
        if report is not None:
            reports.append(report)
        day += timedelta(days=1)
    # 지금 목표를 만든 날(이 PC의 날짜) — 그 앞의 같은 id 칸은 지운 옛 목표의 것이다(writer의 연속 달성과 같은 기준).
    created = {goal.id: datetime.fromisoformat(goal.created_at).astimezone(tz).date() for goal in store.list_goals()}
    return PeriodReport(start=start, end=end, days=days, counted_days=counted, waiting=waiting, goals=_combine(reports, created))


@dataclass
class _Sum:
    """한 목표의 날마다 칸을 더해 가는 자리."""

    name: str
    streak: int
    minutes: int = 0
    target_minutes: int = 0
    target_day_minutes: int = 0
    met_days: int = 0
    target_days: int = 0
    links: dict[str, int] = field(default_factory=dict)


def _combine(reports: list[DailyReport], created: dict[int, date]) -> tuple[PeriodGoal, ...]:
    """날마다의 칸을 목표별로 합친다(reports는 날짜 순, created는 지금 목표마다 만든 날)."""
    sums: dict[tuple[bool, int], _Sum] = {}  # (지금 목표인지, id)
    for report in reversed(reports):  # 마지막 날부터 — 이름·연속 달성·순서는 마지막 날의 것(dict는 넣은 순서를 지킨다)
        for card in report.goals:
            current = card.goal_id in created and created[card.goal_id] <= report.day
            total = sums.setdefault((current, card.goal_id), _Sum(name=card.goal_name, streak=card.streak))
            total.minutes += card.minutes
            total.target_minutes += card.target_minutes
            total.met_days += is_met(card.minutes, card.target_minutes)
            if card.target_minutes > 0:
                total.target_days += 1
                total.target_day_minutes += card.minutes
            for name, minutes in card.links:
                total.links[name] = total.links.get(name, 0) + minutes
    return tuple(
        PeriodGoal(
            goal_id=goal_id if current else None,
            goal_name=total.name,
            minutes=total.minutes,
            target_minutes=total.target_minutes,
            target_day_minutes=total.target_day_minutes,
            met_days=total.met_days,
            target_days=total.target_days,
            streak=total.streak,
            links=tuple(sorted(total.links.items(), key=lambda item: (-item[1], item[0].casefold()))),
        )
        for (current, goal_id), total in sums.items()
    )
