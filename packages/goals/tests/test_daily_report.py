"""하루 보고서: 앱 전체 알림 설정, 한 번만 작성하고 바꾸지 않는 보고서, 회고, 그날이 어떤 날인지(하루 스냅샷), 연속 달성 세기."""

import sqlite3
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from goals import (
    DAY_OFF,
    DAY_OUTSIDE,
    DAY_TARGET,
    DEFAULT_SETTINGS,
    MAX_REFLECTION_LENGTH,
    STREAK_MET,
    STREAK_MISSED,
    STREAK_SKIP,
    STREAK_STOP,
    GoalStore,
    GoalValidationError,
    ReportGoal,
    ReportSettings,
    count_streak,
    report_day,
)
from goals.store import SCHEMA_VERSION

KST = timezone(timedelta(hours=9))
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
WEEKDAYS = [0, 1, 2, 3, 4]
DAY = date(2026, 11, 4)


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


def _card(goal_id=1, name="공부", minutes=45, **kw):
    values = {
        "goal_id": goal_id,
        "goal_name": name,
        "minutes": minutes,
        "target_minutes": 60,
        "streak": 0,
        "links": (("Code.exe", 40), ("Notion.exe", 5)),
    }
    values.update(kw)
    return ReportGoal(**values)


def _raw(store):
    return store._conn  # 트리거(마지막 방어선)를 코드 밖에서 시험한다


# --- 알림 설정(앱 전체) ---


def test_without_any_setting_the_notice_is_on_at_nine(store) -> None:
    assert store.report_settings() == DEFAULT_SETTINGS == ReportSettings(True, "09:00", None)


def test_settings_can_be_any_time_and_turned_off(store, clock) -> None:
    saved = store.set_report_settings(enabled=False, send_time="00:00")
    assert (saved.enabled, saved.send_time, saved.updated_at) == (False, "00:00", clock.now.isoformat())
    clock.now += timedelta(hours=1)
    again = store.set_report_settings(enabled=True, send_time="23:59")
    assert (again.enabled, again.send_time, again.updated_at) == (True, "23:59", clock.now.isoformat())


def test_saving_the_same_settings_again_changes_nothing(store, clock) -> None:
    # 바꾼 시각(updated_at)이 움직이면 받을 시각이 지난 날의 알림이 건너뛰어진다 — 같은 값이면 그대로 둔다(처음 저장이 기본값과 같을 때도).
    assert store.set_report_settings(enabled=True, send_time="09:00") == DEFAULT_SETTINGS
    first = store.set_report_settings(enabled=True, send_time="21:00")
    clock.now += timedelta(hours=1)
    assert store.set_report_settings(enabled=True, send_time="21:00") == first


@pytest.mark.parametrize(
    ("enabled", "send_time", "expected"),
    [
        (1, "09:00", {("enabled", "type")}),
        (True, "9:00", {("send_time", "format")}),
        (True, "24:00", {("send_time", "format")}),
        (True, None, {("send_time", "type")}),
        ("yes", 900, {("enabled", "type"), ("send_time", "type")}),
    ],
)
def test_bad_settings_are_refused_all_at_once(store, enabled, send_time, expected) -> None:
    assert _field_errors(lambda: store.set_report_settings(enabled=enabled, send_time=send_time)) == expected
    assert store.report_settings() == DEFAULT_SETTINGS


# --- 작성 ---


def test_a_report_is_written_with_its_cards_in_order(store, clock) -> None:
    cards = [_card(2, "운동", target_minutes=0, links=()), _card(1, "공부")]
    report = store.write_daily_report(DAY, cards)
    assert report.day == DAY and report.written_at == clock.now.isoformat()
    assert report.notified_at is None and report.reflection is None
    assert report.goals == tuple(cards)
    assert store.daily_report(DAY) == report
    assert store.daily_report(DAY + timedelta(days=1)) is None


def test_a_day_without_goals_is_written_as_an_empty_report(store) -> None:
    assert store.write_daily_report(DAY, []).goals == ()


def test_the_first_writer_wins(store, clock) -> None:
    first = store.write_daily_report(DAY, [_card(minutes=45)])
    clock.now += timedelta(hours=1)
    second = store.write_daily_report(DAY, [_card(minutes=99)])
    assert second == first


def test_a_goal_appears_once_per_report(store) -> None:
    with pytest.raises(ValueError):
        store.write_daily_report(DAY, [_card(1), _card(1)])
    assert store.daily_report(DAY) is None


def test_deleting_or_renaming_the_goal_keeps_the_report(store) -> None:
    goal = _goal(store)
    store.write_daily_report(DAY, [_card(goal.id, "공부")])
    store.update(goal.id, name="독서", daily_target_minutes=30, weekdays=ALL_DAYS, processes=["Code.exe"], known_processes=["Code.exe"])
    store.delete(goal.id)
    assert store.daily_report(DAY).goals[0].goal_name == "공부"


def test_the_database_refuses_to_change_a_written_report(store) -> None:
    store.write_daily_report(DAY, [_card()])
    conn = _raw(store)
    for statement in (
        "UPDATE daily_report_goals SET minutes = 60",
        "DELETE FROM daily_report_goals",
        "DELETE FROM daily_reports",
        "UPDATE daily_reports SET written_at = 'x'",
        "UPDATE daily_reports SET day = '2026-11-03'",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(statement)
    assert store.daily_report(DAY).goals[0].minutes == 45


def test_a_report_is_notified_once(store, clock) -> None:
    settings = store.report_settings()
    assert store.mark_report_notified(DAY, settings) is False  # 아직 작성하지 않았다
    store.write_daily_report(DAY, [_card()])
    assert store.mark_report_notified(DAY, settings) is True
    assert store.daily_report(DAY).notified_at == clock.now.isoformat()
    assert store.mark_report_notified(DAY, settings) is False


def test_a_report_is_not_marked_when_the_settings_changed_meanwhile(store) -> None:
    judged = store.report_settings()  # 알릴지 판단한 설정
    store.write_daily_report(DAY, [_card()])
    store.set_report_settings(enabled=False, send_time="09:00")  # 작성하는 사이에 사용자가 껐다
    assert store.mark_report_notified(DAY, judged) is False
    assert store.daily_report(DAY).notified_at is None
    assert store.mark_report_notified(DAY, store.report_settings()) is True


def test_the_database_sets_notified_at_only_once(store) -> None:
    store.write_daily_report(DAY, [])
    store.mark_report_notified(DAY, store.report_settings())
    with pytest.raises(sqlite3.IntegrityError):
        _raw(store).execute("UPDATE daily_reports SET notified_at = 'x'")


# --- 회고 ---


def test_the_reflection_is_the_only_thing_that_changes(store, clock) -> None:
    written = store.write_daily_report(DAY, [_card()])
    clock.now += timedelta(hours=2)
    saved = store.set_reflection(DAY, "오전에 집중이 잘 됐다.\n오후엔 회의가 많았다.")
    assert saved.reflection == "오전에 집중이 잘 됐다.\n오후엔 회의가 많았다."
    assert saved.reflection_updated_at == clock.now.isoformat()
    assert (saved.written_at, saved.goals) == (written.written_at, written.goals)


@pytest.mark.parametrize("empty", [None, "", "  \n"])
def test_an_empty_reflection_clears_it(store, empty) -> None:
    store.write_daily_report(DAY, [])
    store.set_reflection(DAY, "남길 말")
    assert store.set_reflection(DAY, empty).reflection is None


@pytest.mark.parametrize(
    ("value", "code"),
    [(123, "type"), ("가" * (MAX_REFLECTION_LENGTH + 1), "too_long"), ("벨\x07", "control"), ("널\x00", "control")],
)
def test_a_bad_reflection_is_refused(store, value, code) -> None:
    store.write_daily_report(DAY, [])
    assert _field_errors(lambda: store.set_reflection(DAY, value)) == {("reflection", code)}


def test_the_longest_reflection_and_tabs_are_kept(store) -> None:
    store.write_daily_report(DAY, [])
    assert store.set_reflection(DAY, "가" * MAX_REFLECTION_LENGTH).reflection == "가" * MAX_REFLECTION_LENGTH
    assert store.set_reflection(DAY, "할 일\t끝\r\n").reflection == "할 일\t끝\r\n"


def test_a_reflection_needs_a_written_report(store) -> None:
    with pytest.raises(LookupError):
        store.set_reflection(DAY, "아직 없는 보고서")


# --- 스키마 ---


def test_a_version_5_database_gets_the_new_tables(tmp_path, clock) -> None:
    path = tmp_path / "goals.db"
    with GoalStore(path, now=clock):
        pass
    raw = sqlite3.connect(path)
    for trigger in ("daily_report_goals_no_update", "daily_report_goals_no_delete", "daily_reports_no_delete",
                    "daily_reports_fixed_columns", "daily_reports_notified_once"):
        raw.execute(f"DROP TRIGGER {trigger}")
    for table in ("daily_report_goals", "daily_reports", "daily_report_settings"):
        raw.execute(f"DROP TABLE {table}")
    raw.execute("PRAGMA user_version = 5")
    raw.commit()
    raw.close()

    with GoalStore(path, now=clock) as reopened:
        assert reopened.report_settings() == DEFAULT_SETTINGS
        reopened.write_daily_report(DAY, [_card()])
        with pytest.raises(sqlite3.IntegrityError):
            _raw(reopened).execute("UPDATE daily_report_goals SET minutes = 1")
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,) == (7,)


def test_a_schema_6_file_loses_the_sentence_columns_and_keeps_its_reports(tmp_path, clock) -> None:
    path = tmp_path / "goals.db"
    GoalStore(path, now=clock).close()
    raw = sqlite3.connect(path)
    # 스키마 6의 보고서 칸(단계·문장·문장 id가 있던 모양)을 되살린다
    raw.executescript(
        """
        DROP TABLE daily_report_goals;
        CREATE TABLE daily_report_goals (
            day TEXT NOT NULL REFERENCES daily_reports(day), goal_id INTEGER NOT NULL, position INTEGER NOT NULL,
            goal_name TEXT NOT NULL, minutes INTEGER NOT NULL, target_minutes INTEGER NOT NULL,
            tier TEXT NOT NULL CHECK (tier IN ('off_day', 'none', 'low', 'partial', 'close', 'achieved', 'exceeded')),
            streak INTEGER NOT NULL, sentence TEXT NOT NULL,
            template_ids TEXT NOT NULL CHECK (json_valid(template_ids) AND json_type(template_ids) = 'array'),
            links TEXT NOT NULL, PRIMARY KEY (day, goal_id), UNIQUE (day, position)
        );
        INSERT INTO daily_reports (day, written_at) VALUES ('2026-11-04', '2026-11-05T09:00:00+09:00');
        INSERT INTO daily_report_goals VALUES ('2026-11-04', 1, 0, '공부', 45, 60, 'close', 2, '문장', '["main.close.01"]', '[["Code.exe", 45]]');
        PRAGMA user_version = 6;
        """
    )
    raw.close()

    with GoalStore(path, now=clock) as reopened:
        (card,) = reopened.daily_report(DAY).goals
        assert card == ReportGoal(1, "공부", 45, 60, 2, (("Code.exe", 45),))
        with pytest.raises(sqlite3.IntegrityError):  # 바꾸지 않기 트리거는 그대로다
            _raw(reopened).execute("UPDATE daily_report_goals SET minutes = 1")
    columns = {row[1] for row in sqlite3.connect(path).execute("PRAGMA table_info(daily_report_goals)")}
    assert not columns & {"tier", "sentence", "template_ids"}
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone() == (7,)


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


def test_a_long_streak_is_counted_in_full() -> None:
    assert count_streak([STREAK_MET] * 400 + [STREAK_MISSED]) == 400  # 상한 없이 그대로 센다(지표)


def test_an_unknown_result_is_refused() -> None:
    with pytest.raises(ValueError):
        count_streak(["met", "maybe"])
