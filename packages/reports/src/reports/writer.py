"""하루 보고서 작성: 그날 들어갈 목표 → 이 PC의 시간(연결별) → 연속 달성 → 문장(summary) → goals.db에 한 번.

- 들어갈 목표: 지금 목표 중 그날 기간 안이던 것(`goals.report_day`가 DAY_OUTSIDE가 아닌 것 — 목표 없는 요일 포함). 순서는 목표 목록 순서다.
- 시간: 그날 0시~24시(시간대 tz, None이면 이 PC)에 **그날의 연결**로 잰 활성 시간을 `summary.tiers.to_minutes`로 분으로 바꾼다
  (동기화가 올리는 달성 분과 같은 정의 — `goalsync.daily`).
- 연속 달성: 그날부터 하루씩 거슬러 올라가며 그날의 목표량·연결로 다시 재서 `goals.count_streak`에 넘긴다. 필요한 날만 잰다(놓친 날에서 바로 멈춘다).
  같은 날을 여러 목표가 쓰면 한 번만 잰다. 거슬러 가다 이 목표의 칸이 있는 보고서를 만나면 거기서 멈추고 그 칸의 연속 달성을 이어 받는다 —
  보고서는 바뀌지 않으므로 어제 "6일"이었으면 오늘은 "7일"이고, 날마다 오래전까지 다시 재지 않는다.
- 이름: 그날 목표가 있던 요일이면 그날 스냅샷의 이름, 아니면 지금 이름(`goals.report_day`).
- 한 번만 쓴다: 이미 있으면 재지 않고 있는 것을 돌려준다. 들어갈 목표가 없으면 쓰지 않는다(None).
"""

import sqlite3
from collections.abc import Iterator, Sequence
from datetime import date, datetime, time, timedelta, tzinfo
from pathlib import Path

from aggregation.range import active_seconds_by_target
from goals import (
    DAY_OFF,
    DAY_OUTSIDE,
    EARLIEST_WRITE_TIME,
    STREAK_MET,
    STREAK_COUNT_LIMIT,
    STREAK_MISSED,
    STREAK_SKIP,
    STREAK_STOP,
    DailyReport,
    Goal,
    GoalStore,
    ReportDay,
    ReportGoal,
    compute_progress,
    count_streak,
    local_midnight,
    local_time,
    report_day,
)
from summary.bank import Bank, load_bank
from summary.compose import GoalDay, compose_goal
from summary.tiers import MET_TIERS, classify, to_minutes

# 하루의 활동 시간 표: (프로세스별 초, (브라우저, 도메인)별 초)
DayActivity = tuple[dict[str, float], dict[tuple[str, str], float]]


class ReportNotReadyError(ValueError):
    """그날의 보고서를 아직 쓸 수 없다(다음 날 00:05 전 — 그날의 마지막 기록이 아직 쓰이지 않았을 수 있다)."""


def earliest_write_at(day: date, tz: tzinfo | None = None) -> datetime:
    """그날의 보고서를 쓸 수 있는 가장 이른 시각: 다음 날 00:05(시간대 tz, None이면 이 PC)."""
    return local_time(day + timedelta(days=1), time.fromisoformat(EARLIEST_WRITE_TIME), tz)


def can_write(day: date, now: datetime, tz: tzinfo | None = None) -> bool:
    """now에 그날의 보고서를 쓸 수 있나(다음 날 00:05가 지났나)."""
    return now >= earliest_write_at(day, tz)


def write_report(
    store: GoalStore,
    recorder_db: Path,
    day: date,
    *,
    now: datetime,
    tz: tzinfo | None = None,
    bank: Bank | None = None,
) -> DailyReport | None:
    """그날의 보고서를 쓰고(이미 있으면 그대로) 돌려준다. 들어갈 목표가 없으면 쓰지 않고 None.

    다음 날 00:05 전이면 ReportNotReadyError. recorder.db를 읽지 못하면 sqlite3.Error가 그대로 올라간다(아무것도 쓰지 않는다 — 다음에 다시).
    """
    if not can_write(day, now, tz):
        raise ReportNotReadyError(f"{day.isoformat()}의 보고서는 {earliest_write_at(day, tz).isoformat()} 뒤에 쓸 수 있습니다.")
    existing = store.daily_report(day)
    if existing is not None:
        return existing
    current = store.list_goals()
    included = [(goal, report_day(store, goal.id, day, current, tz=tz)) for goal in current]
    included = [(goal, kind) for goal, kind in included if kind.kind != DAY_OUTSIDE]
    if not included:
        return None
    bank = bank or load_bank("ko")
    conn = sqlite3.connect(f"{Path(recorder_db).resolve().as_uri()}?mode=ro", uri=True)
    try:
        activity = _ActivityByDay(conn, tz)
        cards = [_card(store, bank, activity, current, goal, kind, day, tz) for goal, kind in included]
    finally:
        conn.close()
    return store.write_daily_report(day, cards)


def _card(
    store: GoalStore,
    bank: Bank,
    activity: "_ActivityByDay",
    current: Sequence[Goal],
    goal: Goal,
    kind: ReportDay,
    day: date,
    tz: tzinfo | None,
) -> ReportGoal:
    """목표 한 칸: goal은 지금 목표, kind는 그날이 어떤 날이었는지(그날의 이름·연결·목표량)."""
    assert kind.goal is not None
    seconds, links = _measure(kind.goal, activity(day, kind.goal))
    minutes = to_minutes(seconds)
    link_minutes = {name: to_minutes(value) for name, value in links.items()}

    # 거슬러 가다 만난 지난 보고서의 이 목표 칸의 연속 달성(만나면 거기서 멈추고 이어 받는다).
    carried = 0

    def results() -> Iterator[str]:
        nonlocal carried
        offset = 0
        while True:
            past = day - timedelta(days=offset)
            past_kind = kind if offset == 0 else report_day(store, goal.id, past, current, tz=tz)
            if past_kind.kind == DAY_OUTSIDE or past_kind.goal is None:
                yield STREAK_STOP
                return
            # 지난 보고서는 그날이 이 목표의 날(만든 뒤·기간 안)일 때만 이어 받는다 — 목표를 지우면 id가 다시 쓰일 수 있어, 같은 id의 옛 목표 칸일 수 있다.
            if offset > 0:
                stored = _stored_streak(store, past, goal.id)
                if stored is not None:
                    carried = stored
                    yield STREAK_STOP
                    return
            if past_kind.kind == DAY_OFF:
                yield STREAK_SKIP
            else:
                past_minutes = minutes if offset == 0 else to_minutes(_measure(past_kind.goal, activity(past, past_kind.goal))[0])
                met = classify(past_minutes, past_kind.target_minutes, bank.thresholds) in MET_TIERS
                yield STREAK_MET if met else STREAK_MISSED
            offset += 1

    streak = min(count_streak(results()) + carried, STREAK_COUNT_LIMIT)
    facts = GoalDay(minutes=minutes, target=kind.target_minutes, streak=streak, link_minutes=link_minutes)
    # 문장 돌리기의 이력도 이 목표를 만든 뒤의 칸만 — 지운 목표의 id가 다시 쓰였으면 그 옛 칸은 다른 목표의 것이다.
    created = datetime.fromisoformat(goal.created_at).astimezone(tz).date()
    history = [(past, ids) for past, ids in store.report_template_history(goal.id) if past >= created]
    composed = compose_goal(bank, facts, goal_id=goal.id, day=day, history=history)
    return ReportGoal(
        goal_id=goal.id,
        goal_name=kind.goal.name,
        minutes=minutes,
        target_minutes=kind.target_minutes,
        tier=composed.tier,
        streak=streak,
        sentence=composed.sentence,
        template_ids=composed.template_ids,
        links=tuple(sorted(link_minutes.items(), key=lambda item: (-item[1], item[0].casefold()))),
    )


def _stored_streak(store: GoalStore, day: date, goal_id: int) -> int | None:
    report = store.daily_report(day)
    if report is None:
        return None
    return next((card.streak for card in report.goals if card.goal_id == goal_id), None)


def _measure(goal: Goal, activity: DayActivity) -> tuple[float, dict[str, float]]:
    """그날의 연결(goal은 그날의 목표)로 잰 수행 시간(초)과 연결별 시간(초). 사이트는 도메인 이름으로 보인다(같은 도메인은 합친다)."""
    by_process, by_site = activity
    (progress,), _ = compute_progress([goal], by_process, by_site)
    links: dict[str, float] = {}
    for item in progress.processes:
        links[item.process] = links.get(item.process, 0.0) + item.active_seconds
    for item in progress.sites:
        links[item.domain] = links.get(item.domain, 0.0) + item.active_seconds
    return progress.active_seconds, links


class _ActivityByDay:
    """날마다의 활동 시간 표를 한 번만 잰다(여러 목표의 연속 달성이 같은 날을 다시 묻는다).

    사이트 시간은 그날의 연결에 있는 브라우저만 잰다 — 지난 날의 연결에는 지금은 없는 브라우저가 있을 수 있어, 모자라면 그날을 다시 잰다.
    """

    def __init__(self, conn: sqlite3.Connection, tz: tzinfo | None) -> None:
        self._conn = conn
        self._tz = tz
        self._days: dict[date, tuple[frozenset[str], DayActivity]] = {}

    def __call__(self, day: date, goal: Goal) -> DayActivity:
        needed = frozenset(site.browser for site in goal.sites)
        cached = self._days.get(day)
        if cached is not None and needed <= cached[0]:
            return cached[1]
        browsers = needed | (cached[0] if cached is not None else frozenset())
        start = local_midnight(day, self._tz)
        end = local_midnight(day + timedelta(days=1), self._tz)
        activity = active_seconds_by_target(self._conn, start, end, browsers)
        self._days[day] = (browsers, activity)
        return activity
