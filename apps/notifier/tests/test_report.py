"""하루 보고서 알림: 받을 시각에 어제 보고서를 작성하고 "준비됐다" 알림 하나를 띄운다(알림 규칙과 따로)."""

from datetime import UTC, date, datetime, timedelta, timezone, tzinfo

import pytest
from goals import GoalStore, ReportSettings
from notifier import __main__ as notifier
from notifier import report_check
from recorder.sampling import TickSample
from recorder.storage import open_db, save_tick

KST = timezone(timedelta(hours=9))
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
CREATED = datetime(2026, 11, 1, 12, 0, tzinfo=KST)
YESTERDAY = date(2026, 11, 5)
TITLE = "어제 보고서가 준비됐어요"


def _at(hour: int, minute: int = 0, day: int = 6) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=KST)


class _Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class _Recorder:
    def __init__(self, result: bool = True) -> None:
        self.calls: list[tuple[str, str, str | None]] = []
        self.result = result

    def __call__(self, title, body, launch=None) -> bool:
        self.calls.append((title, body, launch))
        return self.result


@pytest.fixture
def env(tmp_path):
    """recorder.db(11-05 KST 20:00부터 game.exe 10분)와 목표 둘(game.exe·Code.exe 연결, 11-01에 만듦)이 든 goals.db. 알림 규칙은 없다."""
    recorder_db = tmp_path / "recorder.db"
    conn = open_db(recorder_db)
    start = datetime(2026, 11, 5, 20, 0, tzinfo=KST)
    for step in range(41):
        save_tick(
            conn,
            TickSample(
                sampled_at=(start + timedelta(seconds=15 * step)).astimezone(UTC),
                foreground_process="game.exe",
                windowed_processes=frozenset({"game.exe"}),
                seconds_since_last_input=0.0,
            ),
        )
    conn.close()
    goals_db = tmp_path / "goals.db"
    with GoalStore(goals_db, now=_Clock(CREATED)) as store:
        for name, process in (("출석", "game.exe"), ("공부", "Code.exe")):
            store.create(name=name, daily_target_minutes=10, weekdays=ALL_DAYS, processes=[process], known_processes=[process])
    return goals_db, recorder_db


def _check(env, now, notify, recorder_db=None):
    goals_db, default_recorder = env
    return notifier.check_report_once(goals_db, recorder_db or default_recorder, now=now, notify=notify, tz=KST)


def _report(env, day=YESTERDAY):
    with GoalStore(env[0]) as store:
        return store.reports.get(day)


def _settings(env, *, enabled=True, send_time="09:00", at=CREATED):
    with GoalStore(env[0], now=_Clock(at)) as store:
        store.reports.set_settings(enabled=enabled, send_time=send_time)


def test_nothing_happens_before_the_default_nine_oclock(env) -> None:
    notify = _Recorder()
    assert _check(env, _at(8, 59), notify) is False
    assert notify.calls == [] and _report(env) is None


def test_at_nine_yesterdays_report_is_written_and_announced_once(env) -> None:
    notify = _Recorder()

    assert _check(env, _at(9), notify) is True
    assert notify.calls == [(TITLE, "목표 2개의 하루를 정리했어요. 눌러서 보고, 회고도 남겨 보세요.", "whatever-log://report/2026-11-05")]
    report = _report(env)
    assert report is not None and report.notified_at is not None
    assert [(card.goal_name, card.minutes) for card in report.goals] == [("출석", 10), ("공부", 0)]

    assert _check(env, _at(9, 1), notify) is False
    assert len(notify.calls) == 1


def test_no_alert_rules_are_needed(env) -> None:
    with GoalStore(env[0]) as store:
        assert store.alerts.list() == []
    assert _check(env, _at(9), _Recorder()) is True


def test_a_pc_turned_on_later_the_same_day_still_gets_it(env) -> None:
    assert _check(env, _at(22, 30), _Recorder()) is True


def test_a_day_that_was_missed_is_not_announced_the_next_day(env) -> None:
    notify = _Recorder()
    assert _check(env, _at(9, day=7), notify) is True
    assert notify.calls[0][2] == "whatever-log://report/2026-11-06"  # 어제(11-06) 몫만
    assert _report(env) is None  # 11-05는 알리지도 작성하지도 않는다(앱에서 열 때 작성된다)


def test_any_time_can_be_chosen(env) -> None:
    _settings(env, send_time="21:15")
    notify = _Recorder()
    assert _check(env, _at(21, 14), notify) is False
    assert _check(env, _at(21, 15), notify) is True


class _EasternWithDst(tzinfo):
    """미국 동부처럼 2026-03-08 02:00(벽시계)에 서머타임이 시작되는 시간대(-5 → -4). 시험 PC에 tzdata가 없어도 쓰도록 직접 만든다."""

    def utcoffset(self, dt: datetime | None) -> timedelta:
        assert dt is not None
        return timedelta(hours=-4 if dt.replace(tzinfo=None) >= datetime(2026, 3, 8, 2) else -5)

    def dst(self, dt: datetime | None) -> timedelta:
        return self.utcoffset(dt) + timedelta(hours=5)


def test_the_send_time_follows_the_clock_on_a_daylight_saving_day() -> None:
    settings = ReportSettings(True, "09:00", None)
    send_at = report_check.report_send_at(settings, date(2026, 3, 8), _EasternWithDst())
    assert send_at.astimezone(UTC) == datetime(2026, 3, 8, 13, 0, tzinfo=UTC)  # 그날 벽시계 09:00(-4), 자정의 -5로 셈하면 10:00이 된다


def test_a_time_before_five_past_midnight_waits_until_then(env) -> None:
    _settings(env, send_time="00:00")
    notify = _Recorder()
    assert _check(env, _at(0, 4), notify) is False
    assert _check(env, _at(0, 5), notify) is True


def test_changing_the_setting_after_todays_time_skips_today(env) -> None:
    _settings(env, send_time="08:00", at=_at(9, 30))  # 오늘 08:00이 지난 뒤에 바꿨다
    notify = _Recorder()
    assert _check(env, _at(9, 31), notify) is False
    assert _report(env) is None
    assert _check(env, _at(8, day=7), notify) is True  # 다음 날부터는 그대로 온다


def test_changing_the_setting_before_todays_time_counts(env) -> None:
    _settings(env, send_time="10:00", at=_at(9, 30))
    assert _check(env, _at(10), _Recorder()) is True


def test_turned_off_writes_and_announces_nothing(env) -> None:
    _settings(env, enabled=False)
    notify = _Recorder()
    assert _check(env, _at(12), notify) is False
    assert notify.calls == [] and _report(env) is None


def test_a_report_without_goals_is_not_announced(tmp_path) -> None:
    goals_db = tmp_path / "goals.db"
    recorder_db = tmp_path / "recorder.db"
    open_db(recorder_db).close()
    with GoalStore(goals_db, now=_Clock(CREATED)) as store:
        store.create(name="연결 없음", daily_target_minutes=10, weekdays=ALL_DAYS, processes=[], known_processes=[])
    notify = _Recorder()
    assert notifier.check_report_once(goals_db, recorder_db, now=_at(9), notify=notify, tz=KST) is False
    assert notify.calls == []


def test_a_report_opened_in_the_app_first_is_still_announced_once(env) -> None:
    from reports import write_report

    with GoalStore(env[0]) as store:
        written = write_report(store, env[1], YESTERDAY, now=_at(7), tz=KST)
    notify = _Recorder()
    assert _check(env, _at(9), notify) is True
    assert _report(env).goals == written.goals


def test_a_failed_toast_is_not_retried_that_day(env) -> None:
    failing = _Recorder(result=False)
    assert _check(env, _at(9), failing) is False
    assert len(failing.calls) == 1
    assert _check(env, _at(9, 1), _Recorder()) is False


def test_an_unreadable_recorder_db_tries_again_later(env, tmp_path) -> None:
    notify = _Recorder()
    assert _check(env, _at(9), notify, recorder_db=tmp_path / "missing.db") is False
    assert _report(env) is None
    assert _check(env, _at(9, 1), notify) is True


def test_the_agent_checks_reports_without_alert_rules(env) -> None:
    goals_db, recorder_db = env
    notify = _Recorder()
    code = notifier.main(
        ["--once", "--goals-db", str(goals_db), "--db-path", str(recorder_db), "--lock-path", str(goals_db.with_suffix(".lock")), "--log-path", str(goals_db.with_suffix(".log"))],
        notify=notify,
        # 에이전트는 이 PC의 시간대로 받을 시각을 정한다 — 시계도 이 PC의 시간대로, 어느 시간대에서든 09:00이 지난 시각을 준다
        clock=_Clock(datetime(2026, 11, 6, 23, 0).astimezone()),
    )
    assert code == 0 and [call[0] for call in notify.calls] == [TITLE]


def test_the_test_report_flag_shows_the_notice_without_writing(tmp_path) -> None:
    notify = _Recorder()
    code = notifier.main(["--test-report", "--log-path", str(tmp_path / "n.log")], notify=notify, clock=_Clock(_at(9)))
    assert code == 0
    assert notify.calls == [(TITLE, "목표 1개의 하루를 정리했어요. 눌러서 보고, 회고도 남겨 보세요.", "whatever-log://report/2026-11-05")]
    assert notifier.main(["--test-report", "--log-path", str(tmp_path / "n.log")], notify=_Recorder(result=False)) == 1
