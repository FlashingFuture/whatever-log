"""하루 보고서 알림: 받을 시각 검증·저장, 보낸 기록, 그날이 어떤 날인지(하루 스냅샷), 연속 달성 세기."""

import sqlite3
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from goals import (
    DAY_OFF,
    DAY_OUTSIDE,
    DAY_TARGET,
    STREAK_COUNT_LIMIT,
    STREAK_MET,
    STREAK_MISSED,
    STREAK_SKIP,
    STREAK_STOP,
    GoalNotFoundError,
    GoalStore,
    GoalValidationError,
    count_streak,
    report_day,
)
from goals.store import SCHEMA_VERSION

KST = timezone(timedelta(hours=9))
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
WEEKDAYS = [0, 1, 2, 3, 4]


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 5, 3, 0, tzinfo=UTC)  # KST 12:00, 목요일

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock():
    return _Clock()


@pytest.fixture
def store(tmp_path, clock):
    with GoalStore(tmp_path / "goals.db", now=clock) as opened:
        yield opened


def _goal(store, name="공부", processes=("Code.exe", "Notion.exe"), weekdays=ALL_DAYS, **kw):
    return store.create(
        name=name, daily_target_minutes=60, weekdays=weekdays, processes=list(processes), known_processes=list(processes), **kw
    )


def _field_errors(call):
    with pytest.raises(GoalValidationError) as caught:
        call()
    return {(error.field, error.code) for error in caught.value.errors}


# --- 받을 시각 ---


def test_a_notice_is_stored_with_only_a_send_time(store) -> None:
    goal = _goal(store)
    saved = store.set_report_notice(goal.id, send_time="08:30")

    assert (saved.goal_id, saved.send_time) == (goal.id, "08:30")
    assert store.report_notice(goal.id) == saved
    assert store.list_report_notices() == [saved]


def test_changing_the_time_keeps_when_it_was_turned_on(store, clock) -> None:
    goal = _goal(store)
    first = store.set_report_notice(goal.id, send_time="08:30")
    clock.now += timedelta(hours=1)
    changed = store.set_report_notice(goal.id, send_time="21:00")

    assert changed.send_time == "21:00"
    assert changed.created_at == first.created_at and changed.updated_at != first.updated_at


@pytest.mark.parametrize(
    ("value", "code"),
    [("00:00", "too_early"), ("00:04", "too_early"), ("8:30", "format"), ("24:00", "format"), ("٠٨:٣٠", "format"), (830, "type"), (None, "type")],
)
def test_a_bad_send_time_is_refused(store, value, code) -> None:
    goal = _goal(store)
    assert _field_errors(lambda: store.set_report_notice(goal.id, send_time=value)) == {("send_time", code)}


def test_the_earliest_allowed_time_is_five_past_midnight(store) -> None:
    goal = _goal(store)
    assert store.set_report_notice(goal.id, send_time="00:05").send_time == "00:05"


def test_a_goal_without_any_link_cannot_have_a_notice(store) -> None:
    goal = _goal(store, processes=())
    assert _field_errors(lambda: store.set_report_notice(goal.id, send_time="08:30")) == {("goal", "no_targets")}


def test_an_unknown_goal_is_not_found(store) -> None:
    with pytest.raises(GoalNotFoundError):
        store.set_report_notice(999, send_time="08:30")
    with pytest.raises(GoalNotFoundError):
        store.delete_report_notice(999)


def test_turning_off_deletes_the_notice(store) -> None:
    goal = _goal(store)
    store.set_report_notice(goal.id, send_time="08:30")
    store.delete_report_notice(goal.id)

    assert store.report_notice(goal.id) is None
    with pytest.raises(GoalNotFoundError):
        store.delete_report_notice(goal.id)


def test_the_database_refuses_an_early_time_even_without_validation(store, tmp_path) -> None:
    goal = _goal(store)
    raw = sqlite3.connect(tmp_path / "goals.db")
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute("INSERT INTO daily_report_notices VALUES (?, '00:01', 'x', 'x')", (goal.id,))
    raw.close()


# --- 보낸 기록 ---


def test_a_report_is_marked_once_per_goal_and_day(store) -> None:
    goal = _goal(store)
    notice = store.set_report_notice(goal.id, send_time="08:30")
    day = date(2026, 11, 4)

    assert store.mark_report_sent(goal.id, day, ["main.close.01"], notice) is True
    assert store.mark_report_sent(goal.id, day, ["main.close.02"], notice) is False
    assert store.report_sent(goal.id, day)
    assert store.report_history(goal.id) == [(day, ("main.close.01",))]


def test_turning_off_and_on_again_keeps_the_sent_records(store) -> None:
    goal = _goal(store)
    store.set_report_notice(goal.id, send_time="08:30")
    store.mark_report_sent(goal.id, date(2026, 11, 4), ["main.low.03", "sub.top_target.01"])
    store.delete_report_notice(goal.id)
    store.set_report_notice(goal.id, send_time="09:00")

    assert store.report_sent(goal.id, date(2026, 11, 4))  # 같은 날 두 번 보내지 않는다
    assert store.report_history(goal.id) == [(date(2026, 11, 4), ("main.low.03", "sub.top_target.01"))]


def test_nothing_is_marked_when_the_notice_is_off_or_its_time_changed(store) -> None:
    goal = _goal(store)
    assert store.mark_report_sent(goal.id, date(2026, 11, 4), ["main.none.00"]) is False  # 꺼져 있다

    evaluated = store.set_report_notice(goal.id, send_time="08:30")
    store.set_report_notice(goal.id, send_time="21:00")  # 판단한 뒤에 시각이 바뀌었다
    assert store.mark_report_sent(goal.id, date(2026, 11, 4), ["main.none.00"], evaluated) is False
    assert not store.report_sent(goal.id, date(2026, 11, 4))


def test_old_sent_records_are_pruned(store) -> None:
    goal = _goal(store)
    store.set_report_notice(goal.id, send_time="08:30")
    store.mark_report_sent(goal.id, date(2026, 9, 1), ["main.none.00"])
    store.mark_report_sent(goal.id, date(2026, 11, 4), ["main.none.01"])

    assert [day for day, _ in store.report_history(goal.id)] == [date(2026, 11, 4)]


@pytest.mark.parametrize("ids", [[], [""], [3]])
def test_template_ids_are_required(store, ids) -> None:
    goal = _goal(store)
    store.set_report_notice(goal.id, send_time="08:30")
    with pytest.raises(ValueError):
        store.mark_report_sent(goal.id, date(2026, 11, 4), ids)


def test_deleting_the_goal_deletes_its_notice_and_records(store) -> None:
    goal = _goal(store)
    store.set_report_notice(goal.id, send_time="08:30")
    store.mark_report_sent(goal.id, date(2026, 11, 4), ["main.none.00"])
    store.delete(goal.id)

    assert store.list_report_notices() == [] and store.report_history(goal.id) == []


def test_a_version_5_database_gets_the_new_tables(tmp_path, clock) -> None:
    path = tmp_path / "goals.db"
    with GoalStore(path, now=clock):
        pass
    raw = sqlite3.connect(path)
    raw.execute("DROP TABLE daily_report_notices")
    raw.execute("DROP TABLE daily_report_sent")
    raw.execute("PRAGMA user_version = 5")
    raw.commit()
    raw.close()

    with GoalStore(path, now=clock) as reopened:
        goal = _goal(reopened)
        assert reopened.set_report_notice(goal.id, send_time="08:30").send_time == "08:30"
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,) == (6,)


# --- 그날이 어떤 날인가 ---


def _kind(store, goal_id, day):
    return report_day(store, goal_id, day, store.list_goals(), tz=KST)


def test_a_day_with_a_target_carries_that_days_links_and_target(store) -> None:
    goal = _goal(store, weekdays=WEEKDAYS)
    result = _kind(store, goal.id, date(2026, 11, 6))  # 금요일

    assert result.kind == DAY_TARGET and result.target_minutes == 60
    assert result.goal is not None and result.goal.processes == goal.processes


def test_a_weekday_without_a_target_is_an_off_day(store) -> None:
    goal = _goal(store, weekdays=WEEKDAYS)
    result = _kind(store, goal.id, date(2026, 11, 7))  # 토요일

    assert result.kind == DAY_OFF and result.target_minutes == 0 and result.goal is not None


def test_days_before_the_goal_existed_are_outside(store) -> None:
    goal = _goal(store)  # KST 11월 5일에 만들었다
    assert _kind(store, goal.id, date(2026, 11, 4)).kind == DAY_OUTSIDE
    assert _kind(store, goal.id, date(2026, 11, 5)).kind == DAY_TARGET


def test_days_outside_the_period_are_outside(store) -> None:
    goal = _goal(store, start_date="2026-11-05", end_date="2026-11-08", today=date(2026, 11, 5))
    assert _kind(store, goal.id, date(2026, 11, 8)).kind == DAY_TARGET
    assert _kind(store, goal.id, date(2026, 11, 9)).kind == DAY_OUTSIDE


def test_a_goal_without_links_has_nothing_to_measure(store) -> None:
    goal = _goal(store, processes=())
    assert _kind(store, goal.id, date(2026, 11, 6)).kind == DAY_OUTSIDE


def test_past_days_keep_the_settings_they_had(store, clock) -> None:
    goal = _goal(store, weekdays=ALL_DAYS)
    clock.now += timedelta(days=5)  # 11월 10일(화)
    store.update(
        goal.id,
        name="공부",
        daily_target_minutes=90,
        weekdays=WEEKDAYS,
        processes=["Code.exe"],
        known_processes=["Code.exe", "Notion.exe"],
    )

    saturday_before = _kind(store, goal.id, date(2026, 11, 7))  # 바꾸기 전: 매일, 60분, 두 연결
    assert saturday_before.kind == DAY_TARGET and saturday_before.target_minutes == 60
    assert saturday_before.goal is not None and set(saturday_before.goal.processes) == {"Code.exe", "Notion.exe"}

    later_saturday = _kind(store, goal.id, date(2026, 11, 14))  # 바꾼 뒤(스냅샷 행 없음): 평일만
    assert later_saturday.kind == DAY_OFF
    later_monday = _kind(store, goal.id, date(2026, 11, 16))
    assert later_monday.target_minutes == 90 and later_monday.goal is not None and later_monday.goal.processes == ("Code.exe",)


def test_an_unknown_goal_is_outside(store) -> None:
    assert _kind(store, 999, date(2026, 11, 6)).kind == DAY_OUTSIDE


# --- 연속 달성 ---


@pytest.mark.parametrize(
    ("results", "streak"),
    [
        ([], 0),
        ([STREAK_MISSED, STREAK_MET], 0),
        ([STREAK_MET, STREAK_MET, STREAK_MISSED, STREAK_MET], 2),
        ([STREAK_MET, STREAK_SKIP, STREAK_SKIP, STREAK_MET, STREAK_STOP, STREAK_MET], 2),  # 목표 없는 요일은 건너뛴다
        ([STREAK_SKIP, STREAK_MET], 1),
        ([STREAK_MET, STREAK_STOP], 1),
    ],
)
def test_count_streak(results, streak) -> None:
    assert count_streak(results) == streak


def test_a_weekday_only_goal_reaches_a_hundred_days() -> None:
    week = [STREAK_MET] * 5 + [STREAK_SKIP] * 2
    assert count_streak((week * 30)[:140]) == 100


def test_counting_stops_at_the_limit_without_reading_further() -> None:
    def endless():
        while True:
            yield STREAK_MET

    assert count_streak(endless()) == STREAK_COUNT_LIMIT == 101


def test_an_unknown_result_is_refused() -> None:
    with pytest.raises(ValueError):
        count_streak(["met", "maybe"])
