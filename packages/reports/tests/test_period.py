"""구간(주·월) 보고서: 하루 보고서를 합친 지표, 없는 날은 작성, 못 쓰는 날은 빼고 센다."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from goals import GoalStore
from recorder.sampling import TickSample
from recorder.storage import open_db, save_tick
from reports import MAX_PERIOD_DAYS, period_report

# 루트의 pytest는 importlib 모드라 test_writer를 import할 수 없어 도우미를 여기에도 둔다.
KST = timezone(timedelta(hours=9))
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
CREATED = datetime(2026, 11, 1, 12, 0, tzinfo=KST)  # 일요일


class _Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _goal(store, name="공부", processes=("Code.exe", "Notion.exe"), weekdays=ALL_DAYS, target=10):
    return store.create(
        name=name,
        daily_target_minutes=target,
        weekdays=weekdays,
        processes=list(processes),
        known_processes=list(processes),
    )


def _record(recorder_db, entries):
    """(날, 프로세스, 분, 시작 시각) 마다 그 시간 동안 활성이던 15초 틱을 넣는다."""
    conn = open_db(recorder_db)
    try:
        for day, process, minutes, hour in entries:
            start = datetime(day.year, day.month, day.day, hour, 0, tzinfo=KST)
            for step in range(minutes * 4 + 1):
                save_tick(
                    conn,
                    TickSample(
                        sampled_at=(start + timedelta(seconds=15 * step)).astimezone(UTC),
                        foreground_process=process,
                        windowed_processes=frozenset({process}),
                        seconds_since_last_input=0.0,
                    ),
                )
    finally:
        conn.close()


MONDAY = date(2026, 11, 2)
SUNDAY = date(2026, 11, 8)
# 일요일 다음 날 아침 — 그 주의 모든 날을 쓸 수 있다.
NEXT_MONDAY = datetime(2026, 11, 9, 9, 0, tzinfo=KST)


@pytest.fixture
def recorder_db(tmp_path):
    path = tmp_path / "recorder.db"
    open_db(path).close()
    return path


@pytest.fixture
def clock():
    return _Clock(CREATED)


@pytest.fixture
def store(tmp_path, clock):
    with GoalStore(tmp_path / "goals.db", now=clock) as opened:
        yield opened


def _period(store, recorder_db, start=MONDAY, end=SUNDAY, now=NEXT_MONDAY):
    return period_report(store, recorder_db, start, end, now=now, tz=KST)


def test_a_week_adds_up_the_daily_reports(store, recorder_db) -> None:
    goal = _goal(store, target=10)
    _record(
        recorder_db,
        [
            (MONDAY, "Code.exe", 12, 9),
            (MONDAY + timedelta(days=1), "Code.exe", 5, 9),
            (MONDAY + timedelta(days=1), "Notion.exe", 3, 10),
            (MONDAY + timedelta(days=2), "Notion.exe", 10, 9),
        ],
    )

    report = _period(store, recorder_db)

    assert (report.days, report.counted_days, report.waiting) == (7, 7, False)
    (card,) = report.goals
    assert (card.goal_id, card.goal_name) == (goal.id, "공부")
    assert (card.minutes, card.target_minutes) == (30, 70)
    assert (card.met_days, card.target_days) == (2, 7)  # 월(12분)·수(10분)만 달성
    assert card.streak == 0  # 일요일까지 이어진 달성이 없다
    assert card.links == (("Code.exe", 17), ("Notion.exe", 13))
    # 없던 날은 지금 작성해 남긴다(하루 보고서는 한 번만 쓴다).
    assert store.reports.get(SUNDAY) is not None


def test_existing_daily_reports_are_used_as_written(store, recorder_db) -> None:
    _goal(store, target=10)
    _record(recorder_db, [(MONDAY, "Code.exe", 12, 9)])
    first = _period(store, recorder_db)
    # 기록이 늘어도 이미 쓴 하루 보고서는 바뀌지 않으므로 구간 보고서도 같다.
    _record(recorder_db, [(MONDAY, "Code.exe", 30, 15)])

    assert _period(store, recorder_db) == first


def test_the_current_week_counts_only_up_to_yesterday(store, recorder_db) -> None:
    _goal(store, target=10)
    wednesday_morning = datetime(2026, 11, 4, 9, 0, tzinfo=KST)

    report = _period(store, recorder_db, now=wednesday_morning)

    assert (report.days, report.counted_days, report.waiting) == (2, 2, False)  # 월·화


def test_yesterday_before_five_past_midnight_is_waiting(store, recorder_db) -> None:
    _goal(store, target=10)
    just_after_midnight = datetime(2026, 11, 4, 0, 1, tzinfo=KST)

    report = _period(store, recorder_db, now=just_after_midnight)

    assert (report.days, report.counted_days, report.waiting) == (2, 1, True)  # 화요일은 아직 쓸 수 없다


def test_days_too_old_to_write_are_left_out(store, recorder_db) -> None:
    _goal(store, target=10)
    much_later = datetime(2027, 1, 5, 9, 0, tzinfo=KST)  # 지난 60일 = 2026-11-06부터

    report = _period(store, recorder_db, now=much_later)

    assert (report.days, report.counted_days) == (7, 3)  # 금·토·일만


def test_a_day_without_goals_is_counted_with_nothing_to_add(store, recorder_db) -> None:
    _goal(store, weekdays=[0, 1, 2, 3, 4], target=10)  # 주말은 목표 없는 요일 — 그래도 보고서 칸은 있다(목표량 0)

    report = _period(store, recorder_db)

    (card,) = report.goals
    assert (card.target_days, card.target_minutes) == (5, 50)
    assert report.counted_days == 7


def test_the_last_days_name_and_streak_are_shown_and_goals_keep_the_last_days_order(store, recorder_db, clock) -> None:
    study = _goal(store, name="공부", target=10)
    _record(recorder_db, [(day, "Code.exe", 10, 9) for day in (SUNDAY - timedelta(days=1), SUNDAY)])
    clock.now = datetime(2026, 11, 7, 12, 0, tzinfo=KST)  # 토요일에 이름을 바꿨다
    store.update(
        study.id,
        name="코딩",
        daily_target_minutes=10,
        weekdays=ALL_DAYS,
        processes=["Code.exe", "Notion.exe"],
        sites=[],
        known_processes=["Code.exe", "Notion.exe"],
    )

    report = _period(store, recorder_db)

    (card,) = report.goals
    assert card.goal_name == "코딩"
    assert card.streak == 2  # 토·일


@pytest.mark.parametrize(
    ("start", "end"),
    [(SUNDAY, MONDAY), (MONDAY, MONDAY + timedelta(days=MAX_PERIOD_DAYS))],
)
def test_a_backwards_or_too_long_period_is_refused(store, recorder_db, start, end) -> None:
    with pytest.raises(ValueError):
        _period(store, recorder_db, start=start, end=end)


def test_the_rate_counts_only_the_days_with_a_target(store, recorder_db) -> None:
    """평일만 하루 60분인 목표 — 주말 시간은 "이 PC"에만 들어가고 %를 부풀리지 않는다."""
    _goal(store, weekdays=[0, 1, 2, 3, 4], target=60)
    weekdays = [(MONDAY + timedelta(days=offset), "Code.exe", 60, 9) for offset in range(5)]
    weekend = [(MONDAY + timedelta(days=offset), "Code.exe", 60, 9) for offset in (5, 6)]
    _record(recorder_db, weekdays + weekend)

    (card,) = _period(store, recorder_db).goals

    assert (card.minutes, card.target_day_minutes, card.target_minutes) == (420, 300, 300)
    assert (card.met_days, card.target_days) == (5, 5)


def test_a_new_goal_with_a_reused_id_is_not_mixed_with_the_deleted_one(store, recorder_db, clock, monkeypatch) -> None:
    """지운 목표의 id가 새 목표에 다시 쓰여도(번호를 다시 쓰던 옛 앱의 기록) 두 목표의 날을 한 칸에 합치지 않는다."""
    old = _goal(store, processes=("Code.exe",))
    _record(recorder_db, [(MONDAY, "Code.exe", 10, 9), (MONDAY + timedelta(days=1), "Code.exe", 20, 9)])
    # 월요일 보고서를 옛 목표로 쓴다(화요일 아침).
    _period(store, recorder_db, end=MONDAY, now=datetime(2026, 11, 3, 9, 0, tzinfo=KST))

    clock.now = datetime(2026, 11, 3, 10, 0, tzinfo=KST)
    store.delete(old.id)
    # 지금은 번호를 다시 쓰지 않는다(goals.db의 id_counters). 그 전의 앱은 가장 큰 번호를 지우면 그 번호를 다시 줬다 — 그 기록을 흉내 낸다.
    monkeypatch.setattr(store._db, "next_id", lambda table: old.id)
    new = _goal(store, name="독서", processes=("Code.exe",))
    assert new.id == old.id

    report = _period(store, recorder_db)

    by_id = {card.goal_id: card for card in report.goals}
    assert (by_id[new.id].goal_name, by_id[new.id].minutes) == ("독서", 20)
    assert (by_id[None].goal_name, by_id[None].minutes) == ("공부", 10)
