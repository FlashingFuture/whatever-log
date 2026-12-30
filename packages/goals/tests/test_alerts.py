import sqlite3
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from goals import (
    ALERT_MET,
    ALERT_MISSED,
    ALERT_PENDING,
    MAX_ALERTS_PER_GOAL,
    GoalNotFoundError,
    GoalStore,
    GoalValidationError,
    alert_states,
    due_alerts,
)
from goals.store import SCHEMA_VERSION

KST = timezone(timedelta(hours=9))
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]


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


@pytest.fixture
def goal(store):
    return store.create(
        name="게임",
        daily_target_minutes=30,
        weekdays=ALL_DAYS,
        processes=["Arknights.exe", "Other.exe"],
        known_processes=["Arknights.exe", "Other.exe"],
    )


def _alert(**overrides):
    fields = {"target_process": None, "deadline": "23:00", "min_minutes": 1, "weekdays": ALL_DAYS, "enabled": True}
    fields.update(overrides)
    return fields


def _errors(call):
    with pytest.raises(GoalValidationError) as caught:
        call()
    return {error.field: error.code for error in caught.value.errors}


# --- 번호 ---


def test_a_deleted_alerts_id_is_never_given_again(store, goal) -> None:
    # 가장 큰 번호의 규칙을 지워도 다음 규칙이 그 번호를 받지 않는다(지운 규칙을 고치려던 요청이 새 규칙에 닿지 않게).
    kept = store.alerts.create(goal.id, **_alert())
    removed = store.alerts.create(goal.id, **_alert(deadline="22:00"))
    store.alerts.delete(removed.id)

    made = store.alerts.create(goal.id, **_alert(deadline="21:00"))

    assert made.id > removed.id > kept.id
    assert store.alerts.get(removed.id) is None


# --- 입력 검증 ---


def test_an_alert_can_target_the_whole_goal_or_one_linked_process(store, goal):
    whole = store.alerts.create(goal.id, **_alert())
    one = store.alerts.create(goal.id, **_alert(target_process="arknights.EXE"))
    assert whole.target_process is None
    assert one.target_process == "Arknights.exe"  # 연결한 이름 그대로 저장한다(대소문자 무시로 맞춘다)
    assert [alert.id for alert in store.alerts.list(goal.id)] == [whole.id, one.id]


def test_a_process_that_is_not_linked_to_the_goal_is_rejected(store, goal):
    assert _errors(lambda: store.alerts.create(goal.id, **_alert(target_process="chrome.exe"))) == {
        "target_process": "not_linked"
    }


@pytest.mark.parametrize("deadline", ["9:00", "24:00", "23:60", "23:00:00", "", "2300", 2300, None])
def test_the_deadline_must_be_hh_mm(store, goal, deadline):
    assert "deadline" in _errors(lambda: store.alerts.create(goal.id, **_alert(deadline=deadline)))


@pytest.mark.parametrize("minutes", [0, 1441, -1, 1.5, "5", True, None])
def test_the_minimum_minutes_must_be_a_plain_int_in_range(store, goal, minutes):
    assert "min_minutes" in _errors(lambda: store.alerts.create(goal.id, **_alert(min_minutes=minutes)))


@pytest.mark.parametrize("weekdays", [[], [7], [0, 0], "월", None])
def test_the_weekdays_are_checked_like_a_goals(store, goal, weekdays):
    assert "weekdays" in _errors(lambda: store.alerts.create(goal.id, **_alert(weekdays=weekdays)))


@pytest.mark.parametrize("enabled", [1, "true", None])
def test_enabled_must_be_a_boolean(store, goal, enabled):
    assert "enabled" in _errors(lambda: store.alerts.create(goal.id, **_alert(enabled=enabled)))


def test_every_wrong_field_is_reported_at_once(store, goal):
    errors = _errors(lambda: store.alerts.create(goal.id, **_alert(deadline="x", min_minutes=0, weekdays=[])))
    assert set(errors) == {"deadline", "min_minutes", "weekdays"}


def test_an_alert_for_a_missing_goal_is_not_found(store):
    with pytest.raises(GoalNotFoundError):
        store.alerts.create(99, **_alert())


def test_a_goal_can_have_only_so_many_alerts(store, goal):
    for _ in range(MAX_ALERTS_PER_GOAL):
        store.alerts.create(goal.id, **_alert())
    assert _errors(lambda: store.alerts.create(goal.id, **_alert())) == {"alerts": "too_many"}


def test_deleting_a_goal_deletes_its_alerts_and_schedule(store, goal):
    alert = store.alerts.create(goal.id, **_alert())
    store.alerts.mark_fired(alert.id, date(2026, 11, 5))
    store.reports.set_schedule(goal.id, enabled=True, frequency="daily", weekday=None, day_of_month=None, send_time="09:00")
    store.delete(goal.id)
    assert store.alerts.list() == []
    assert store.reports.schedule(goal.id) is None
    assert store.alerts.fired_ids(date(2026, 11, 5)) == set()


def test_update_and_delete(store, goal):
    alert = store.alerts.create(goal.id, **_alert())
    updated = store.alerts.update(alert.id, **_alert(deadline="22:30", min_minutes=10, enabled=False))
    assert (updated.deadline, updated.min_minutes, updated.enabled) == ("22:30", 10, False)
    store.alerts.delete(alert.id)
    assert store.alerts.get(alert.id) is None
    with pytest.raises(GoalNotFoundError):
        store.alerts.delete(alert.id)
    with pytest.raises(GoalNotFoundError):
        store.alerts.update(alert.id, **_alert())


def test_the_fired_record_is_once_per_day_and_only_a_condition_change_clears_it(store, goal):
    alert = store.alerts.create(goal.id, **_alert())
    day = date(2026, 11, 5)
    assert store.alerts.mark_fired(alert.id, day) is True
    assert store.alerts.mark_fired(alert.id, day) is False  # 이미 알렸다
    assert store.alerts.fired_ids(day) == {alert.id}
    store.alerts.update(alert.id, **_alert(enabled=False))  # 켜짐 여부만 바뀌면 기록을 지우지 않는다
    assert store.alerts.fired_ids(day) == {alert.id}
    store.alerts.update(alert.id, **_alert(deadline="22:00"))  # 조건이 바뀌면 오늘 다시 평가받는다
    assert store.alerts.fired_ids(day) == set()
    assert store.alerts.mark_fired(999, day) is False  # 없는 규칙


def test_old_fired_records_are_pruned(store, goal):
    alert = store.alerts.create(goal.id, **_alert())
    store.alerts.mark_fired(alert.id, date(2026, 9, 1))
    store.alerts.mark_fired(alert.id, date(2026, 11, 5))
    assert store.alerts.fired_ids(date(2026, 9, 1)) == set()


def test_the_database_checks_the_deadline_even_without_validation(tmp_path, store, goal):
    raw = sqlite3.connect(tmp_path / "goals.db")
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute(
            "INSERT INTO goal_alerts (goal_id, deadline, min_minutes, weekdays, enabled, created_at, updated_at) "
            "VALUES (?, 'bad', 1, 127, 1, 'x', 'x')",
            (goal.id,),
        )
    with pytest.raises(sqlite3.IntegrityError):  # 이름과 키는 함께 있거나 함께 없어야 한다
        raw.execute(
            "INSERT INTO goal_alerts (goal_id, target_name, deadline, min_minutes, weekdays, enabled, created_at, updated_at) "
            "VALUES (?, 'a.exe', '23:00', 1, 127, 1, 'x', 'x')",
            (goal.id,),
        )


def test_a_version_3_database_gets_the_new_tables(tmp_path):
    path = tmp_path / "goals.db"
    with GoalStore(path):
        pass
    raw = sqlite3.connect(path)
    for table in ("goal_alert_log", "goal_alerts", "goal_report_schedules"):
        raw.execute(f"DROP TABLE {table}")
    raw.execute("PRAGMA user_version = 3")
    raw.commit()
    raw.close()
    with GoalStore(path) as store:
        assert store.alerts.list() == []
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)


# --- 보고서 일정 ---


def _schedule(**overrides):
    fields = {"enabled": True, "frequency": "daily", "weekday": None, "day_of_month": None, "send_time": "09:00"}
    fields.update(overrides)
    return fields


def test_a_schedule_is_created_replaced_and_deleted(store, goal):
    assert store.reports.schedule(goal.id) is None
    first = store.reports.set_schedule(goal.id, **_schedule(frequency="weekly", weekday=0))
    assert (first.frequency, first.weekday, first.day_of_month) == ("weekly", 0, None)
    second = store.reports.set_schedule(goal.id, **_schedule(frequency="monthly", day_of_month=15, send_time="21:30"))
    assert (second.frequency, second.weekday, second.day_of_month, second.send_time) == ("monthly", None, 15, "21:30")
    assert second.created_at == first.created_at
    store.reports.delete_schedule(goal.id)
    assert store.reports.schedule(goal.id) is None
    with pytest.raises(GoalNotFoundError):
        store.reports.delete_schedule(goal.id)


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"frequency": "yearly"}, "frequency"),
        ({"frequency": "weekly"}, "weekday"),
        ({"frequency": "weekly", "weekday": 7}, "weekday"),
        ({"frequency": "weekly", "weekday": 1, "day_of_month": 3}, "day_of_month"),
        ({"frequency": "monthly"}, "day_of_month"),
        ({"frequency": "monthly", "day_of_month": 29}, "day_of_month"),
        ({"frequency": "monthly", "day_of_month": 0}, "day_of_month"),
        ({"frequency": "monthly", "day_of_month": 3, "weekday": 1}, "weekday"),
        ({"frequency": "daily", "weekday": 1}, "weekday"),
        ({"frequency": "daily", "day_of_month": 1}, "day_of_month"),
        ({"send_time": "9:00"}, "send_time"),
        ({"enabled": "yes"}, "enabled"),
    ],
)
def test_invalid_schedules_are_rejected(store, goal, overrides, field):
    assert field in _errors(lambda: store.reports.set_schedule(goal.id, **_schedule(**overrides)))


def test_a_schedule_for_a_missing_goal_is_not_found(store):
    with pytest.raises(GoalNotFoundError):
        store.reports.set_schedule(99, **_schedule())


# --- 지금 알려야 할 알림 판단 ---


def _due(store, now, *, seconds_by_process=None, goal_seconds=None, fired=()):
    return due_alerts(
        store.alerts.list(),
        store.list_goals(),
        now=now,
        seconds_by_process=seconds_by_process or {},
        goal_seconds=goal_seconds or {},
        already_fired=fired,
    )


def _evening(hour, minute=0):
    return datetime(2026, 11, 5, hour, minute, tzinfo=KST)  # 목요일(알림은 KST 12:00에 만든다)


def test_nothing_is_due_before_the_deadline_and_the_alert_is_due_after_it(store, goal):
    store.alerts.create(goal.id, **_alert(deadline="23:00"))
    assert _due(store, _evening(22, 59)) == []
    [due] = _due(store, _evening(23, 0))
    assert (due.goal_name, due.active_minutes) == ("게임", 0)


def test_an_alert_is_not_due_when_the_target_was_done(store, goal):
    store.alerts.create(goal.id, **_alert(min_minutes=10))
    assert _due(store, _evening(23, 30), goal_seconds={goal.id: 599}) != []
    assert _due(store, _evening(23, 30), goal_seconds={goal.id: 600}) == []


def test_a_process_alert_counts_only_that_process_case_insensitively(store, goal):
    store.alerts.create(goal.id, **_alert(target_process="Arknights.exe", min_minutes=5))
    done = {"arknights.EXE": 200.0, "ARKNIGHTS.exe": 100.0}  # 대소문자만 다른 두 기록은 합친다(300초 = 5분)
    assert _due(store, _evening(23, 30), seconds_by_process=done) == []
    other = {"Other.exe": 99999.0}  # 같은 목표의 다른 프로세스를 오래 써도 이 규칙의 대상이 아니다
    assert [d.active_minutes for d in _due(store, _evening(23, 30), seconds_by_process=other)] == [0]


def test_a_fired_alert_is_not_due_again(store, goal):
    alert = store.alerts.create(goal.id, **_alert())
    assert _due(store, _evening(23, 30), fired={alert.id}) == []


def test_a_disabled_alert_and_a_wrong_weekday_are_not_due(store, goal):
    store.alerts.create(goal.id, **_alert(enabled=False))
    store.alerts.create(goal.id, **_alert(weekdays=[0]))  # 월요일만 — 2026-11-05는 목요일
    assert _due(store, _evening(23, 30)) == []


def test_an_alert_created_after_todays_deadline_waits_until_tomorrow(store, goal, clock):
    clock.now = datetime(2026, 11, 5, 14, 30, tzinfo=UTC)  # KST 23:30
    store.alerts.create(goal.id, **_alert(deadline="23:00"))
    assert _due(store, _evening(23, 45)) == []
    tomorrow = datetime(2026, 11, 6, 23, 5, tzinfo=KST)
    assert len(_due(store, tomorrow)) == 1


def test_an_alert_whose_process_is_no_longer_linked_is_skipped(store, goal):
    store.alerts.create(goal.id, **_alert(target_process="Other.exe"))
    store.update(
        goal.id,
        name="게임",
        daily_target_minutes=30,
        weekdays=ALL_DAYS,
        processes=["Arknights.exe"],
        known_processes=["Arknights.exe", "Other.exe"],
    )
    assert _due(store, _evening(23, 30)) == []


def test_now_must_carry_a_timezone(store, goal):
    store.alerts.create(goal.id, **_alert())
    with pytest.raises(ValueError):
        _due(store, datetime(2026, 11, 5, 23, 30))


# --- 리뷰 반영: ASCII 숫자만, 평가 뒤에 바뀐 규칙은 기록하지 않는다 ---


@pytest.mark.parametrize("deadline", ["0١:00", "٢3:00", "09:٣0", "09:0٣", "０９:００"])
def test_a_time_with_non_ascii_digits_is_a_field_error_not_a_database_error(store, goal, deadline):
    assert "deadline" in _errors(lambda: store.alerts.create(goal.id, **_alert(deadline=deadline)))
    assert "send_time" in _errors(lambda: store.reports.set_schedule(goal.id, **_schedule(send_time=deadline)))


def test_a_fired_record_is_refused_when_the_rule_changed_after_it_was_evaluated(store, goal):
    day = date(2026, 11, 5)
    evaluated = store.alerts.create(goal.id, **_alert(min_minutes=5))
    for change in (
        {"deadline": "22:00"},
        {"min_minutes": 6},
        {"enabled": False},
        {"weekdays": [0]},
        {"target_process": "Other.exe"},
    ):
        store.alerts.update(evaluated.id, **_alert(min_minutes=5))  # 평가했을 때의 규칙으로 되돌린다
        store.alerts.update(evaluated.id, **_alert(**{"min_minutes": 5, **change}))
        assert store.alerts.mark_fired(evaluated.id, day, evaluated) is False, change
        assert store.alerts.fired_ids(day) == set()  # 낡은 판단의 기록이 새 조건의 알림을 막지 않는다


def test_a_fired_record_is_written_when_the_rule_is_unchanged(store, goal):
    alert = store.alerts.create(goal.id, **_alert())
    assert store.alerts.mark_fired(alert.id, date(2026, 11, 5), alert) is True


# --- 오늘의 상태(홈의 "오늘의 알림") ---


def _states(store, now, *, seconds_by_process=None, goal_seconds=None, fired=()):
    return alert_states(
        store.alerts.list(),
        store.list_goals(),
        now=now,
        seconds_by_process=seconds_by_process or {},
        goal_seconds=goal_seconds or {},
        already_fired=fired,
    )


def test_a_rule_is_pending_before_the_deadline_missed_after_it_and_met_once_done(store, goal):
    alert = store.alerts.create(goal.id, **_alert(deadline="23:00", min_minutes=10))

    [before] = _states(store, _evening(22, 59), goal_seconds={goal.id: 300})
    [after] = _states(store, _evening(23, 0), goal_seconds={goal.id: 300})
    [done] = _states(store, _evening(22, 0), goal_seconds={goal.id: 600})

    assert (before.alert.id, before.state, before.active_seconds) == (alert.id, ALERT_PENDING, 300)
    assert after.state == ALERT_MISSED
    assert done.state == ALERT_MET


def test_a_process_rule_counts_only_that_process_whatever_its_case(store, goal):
    store.alerts.create(goal.id, **_alert(target_process="Arknights.exe", min_minutes=1))

    [state] = _states(store, _evening(12, 30), seconds_by_process={"ARKNIGHTS.EXE": 60, "Other.exe": 999})

    assert (state.state, state.active_seconds) == (ALERT_MET, 60)


def test_notified_comes_from_the_fired_record_and_only_unnotified_misses_are_due(store, goal):
    alert = store.alerts.create(goal.id, **_alert(deadline="23:00"))

    [state] = _states(store, _evening(23, 30), fired={alert.id})

    assert (state.state, state.notified) == (ALERT_MISSED, True)
    assert _due(store, _evening(23, 30), fired={alert.id}) == []


def test_rules_that_do_not_apply_today_are_left_out(store, goal, clock):
    store.alerts.create(goal.id, **_alert(enabled=False))
    store.alerts.create(goal.id, **_alert(weekdays=[0]))  # 월요일만 — 오늘은 목요일
    store.alerts.create(goal.id, **_alert(target_process="Arknights.exe"))
    store.update(goal.id, name="게임", daily_target_minutes=30, weekdays=ALL_DAYS, processes=["Other.exe"], known_processes=["Other.exe"])

    assert _states(store, _evening(23, 30)) == []


def test_a_rule_made_after_its_deadline_is_skipped_today_unless_already_met(store, goal, clock):
    clock.now = datetime(2026, 11, 5, 14, 30, tzinfo=UTC)  # KST 23:30에 만든다
    store.alerts.create(goal.id, **_alert(deadline="23:00", min_minutes=10))

    assert _states(store, _evening(23, 45), goal_seconds={goal.id: 0}) == []
    [met] = _states(store, _evening(23, 45), goal_seconds={goal.id: 600})
    assert met.state == ALERT_MET
