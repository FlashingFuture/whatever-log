from datetime import UTC, date, datetime, time, timedelta, timezone, tzinfo

import pytest
from goals import GoalStore, day_start, days_between, goals_for_day, local_midnight, period_target_minutes


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def store(tmp_path, clock):
    with GoalStore(tmp_path / "goals.db", now=clock) as opened:
        yield opened


def _make(store, name, minutes, weekdays, process):
    return store.create(name=name, daily_target_minutes=minutes, weekdays=weekdays, processes=[process], sites=[])


def _week(first: date) -> list[date]:
    return [first + timedelta(days=offset) for offset in range(7)]


MONDAY = date(2026, 11, 9)  # 월요일(weekday 0)


# --- 구간이 걸치는 날짜 ---


def test_days_between_treats_the_end_as_the_next_periods_start() -> None:
    kst = timezone(timedelta(hours=9))
    start = datetime(2026, 11, 9, tzinfo=kst)

    assert days_between(start, datetime(2026, 11, 10, tzinfo=kst), kst) == [MONDAY]  # 일
    assert days_between(start, datetime(2026, 11, 16, tzinfo=kst), kst) == _week(MONDAY)  # 주
    assert len(days_between(datetime(2026, 11, 1, tzinfo=kst), datetime(2026, 12, 1, tzinfo=kst), kst)) == 30  # 월


def test_days_between_uses_the_given_timezone_not_utc() -> None:
    """한국 자정(전날 15:00Z)에 시작하는 구간이 UTC 날짜로 하루 어긋나면 목표량이 전날 요일로 계산된다."""
    kst = timezone(timedelta(hours=9))
    start = datetime(2026, 11, 8, 15, 0, tzinfo=UTC)  # = 11월 9일 00:00 KST
    end = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)

    assert days_between(start, end, kst) == [MONDAY]
    assert days_between(start, end, UTC) == [date(2026, 11, 8), MONDAY]  # UTC로 보면 두 날에 걸친다


class _SpringForward(tzinfo):
    """2026-03-08 03:00(로컬)부터 한 시간 앞당겨지는(UTC-5 → UTC-4) 서머타임 흉내. 이 날은 23시간이다(Windows에는 시간대 데이터베이스가 없을 수 있어 직접 만든다)."""

    def utcoffset(self, dt):
        return timedelta(hours=-4) if dt.replace(tzinfo=None) >= datetime(2026, 3, 8, 3, 0) else timedelta(hours=-5)

    def dst(self, dt):
        return timedelta(0)

    def tzname(self, dt):
        return "TEST"


def test_days_between_handles_a_day_that_is_not_24_hours() -> None:
    """서머타임 전환일은 23시간이다. 날짜 연산이라 시간 길이와 무관하게 하루로 센다."""
    tz = _SpringForward()
    day = datetime(2026, 3, 8, tzinfo=tz)

    # 이 시간대에서 그날이 정말 23시간이다(같은 tzinfo끼리의 뺄셈은 벽시계 차이라서 UTC로 바꿔 잰다)
    assert (datetime(2026, 3, 9, tzinfo=tz).astimezone(UTC) - day.astimezone(UTC)).total_seconds() == 23 * 3600
    assert days_between(day, datetime(2026, 3, 9, tzinfo=tz), tz) == [date(2026, 3, 8)]
    assert len(days_between(datetime(2026, 3, 2, tzinfo=tz), datetime(2026, 3, 9, tzinfo=tz), tz)) == 7  # 그 날이 낀 한 주


def test_an_end_that_is_not_after_the_start_means_that_one_day() -> None:
    start = datetime(2026, 11, 9, 8, 0, tzinfo=UTC)

    assert days_between(start, start, UTC) == [MONDAY]
    assert days_between(start, start - timedelta(hours=1), UTC) == [MONDAY]


def test_days_between_defaults_to_this_pcs_timezone() -> None:
    start = datetime(2026, 11, 9).astimezone()  # 이 PC의 시간대의 11월 9일 자정
    end = datetime(2026, 11, 10).astimezone()

    assert days_between(start, end) == [MONDAY]


# --- 목표량 ---


def test_the_target_adds_the_daily_target_of_every_day_the_goal_applies(store) -> None:
    weekday_goal = _make(store, "평일", 60, [0, 1, 2, 3, 4], "Code.exe")
    weekend_goal = _make(store, "주말", 30, [5, 6], "Zoom.exe")

    targets = period_target_minutes(store, _week(MONDAY))

    assert targets == {weekday_goal.id: 5 * 60, weekend_goal.id: 2 * 30}


def test_one_day_counts_only_if_the_goal_applies_that_weekday(store) -> None:
    goal = _make(store, "월요일만", 45, [0], "Code.exe")

    assert period_target_minutes(store, [MONDAY]) == {goal.id: 45}
    assert period_target_minutes(store, [MONDAY + timedelta(days=1)]) == {goal.id: 0}  # 화요일은 쉬는 날


def test_a_goal_with_no_applicable_day_in_the_period_has_zero_target_not_a_missing_entry(store) -> None:
    goal = _make(store, "주말", 30, [5, 6], "Zoom.exe")

    assert period_target_minutes(store, [MONDAY]) == {goal.id: 0}


def test_a_day_with_a_snapshot_uses_the_snapshot_even_if_the_goal_changed_later(store, clock) -> None:
    """지난 날의 목표량이 목표를 고친 뒤에 바뀌면 지난 주 달성률이 소급해서 달라진다."""
    goal = _make(store, "공부", 60, [0, 1, 2, 3, 4, 5, 6], "Code.exe")
    clock.now = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
    store.snapshot_today(MONDAY)  # 월요일의 목표량은 60으로 굳는다(다음 날 바꾸면)
    clock.now = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    store.update(goal.id, name="공부", daily_target_minutes=120, weekdays=[0, 1, 2, 3, 4, 5, 6], processes=["Code.exe"], sites=[])

    targets = period_target_minutes(store, [MONDAY, MONDAY + timedelta(days=1)])

    assert targets == {goal.id: 60 + 120}  # 월요일은 스냅샷(60), 화요일은 지금 설정(120)


def test_a_snapshot_of_a_weekday_the_goal_no_longer_uses_still_counts_for_that_day(store, clock) -> None:
    goal = _make(store, "월요일만", 60, [0], "Code.exe")
    clock.now = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
    store.snapshot_today(MONDAY)
    clock.now = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    store.update(goal.id, name="월요일만", daily_target_minutes=60, weekdays=[4], processes=["Code.exe"], sites=[])  # 이제 금요일만

    assert period_target_minutes(store, [MONDAY])[goal.id] == 60  # 그날은 월요일 목표였다


def test_a_deleted_goals_old_snapshot_is_not_counted(store, clock) -> None:
    kept = _make(store, "남김", 30, [0], "Code.exe")
    gone = _make(store, "지움", 90, [0], "Zoom.exe")
    clock.now = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
    store.snapshot_today(MONDAY)
    store.delete(gone.id)

    targets = period_target_minutes(store, [MONDAY])

    assert targets == {kept.id: 30}  # 지운 목표는 화면에 없으므로 목표량에도 없다


def test_no_goals_or_no_days_give_nothing(store) -> None:
    assert period_target_minutes(store, _week(MONDAY)) == {}
    goal = _make(store, "공부", 60, [0], "Code.exe")
    assert period_target_minutes(store, []) == {goal.id: 0}


def test_goals_for_day_picks_the_goals_that_apply_that_weekday(store) -> None:
    goal = _make(store, "월", 10, [0], "Code.exe")

    assert [g.id for g in goals_for_day(store, MONDAY, store.list_goals())] == [goal.id]
    assert goals_for_day(store, MONDAY + timedelta(days=1), store.list_goals()) == []


def test_midnight_boundaries_are_the_callers_timezone(store) -> None:
    """한국 사용자의 월요일 00:00(일요일 15:00Z)에 시작한 하루 구간은 월요일의 목표량이어야 한다."""
    goal = _make(store, "월요일만", 45, [0], "Code.exe")
    kst = timezone(timedelta(hours=9))
    start = datetime(2026, 11, 9, tzinfo=kst)

    days = days_between(start, start + timedelta(days=1), kst)

    assert period_target_minutes(store, days) == {goal.id: 45}
    assert time(0) == start.timetz().replace(tzinfo=None)


# --- 목표를 바꾸는 쓰기가 스스로 남기는 하루 스냅샷 ---


def _at(clock, day: date) -> None:
    """시계를 그날 정오(UTC)로 — 어느 시간대에서도 로컬 날짜가 그날이다(UTC-11 ~ UTC+11)."""
    clock.now = datetime.combine(day, time(12, 0), tzinfo=UTC)


def test_changing_a_goal_the_next_day_keeps_yesterdays_target_without_any_explicit_snapshot(store, clock) -> None:
    _at(clock, MONDAY)
    goal = _make(store, "공부", 60, [0, 1, 2, 3, 4, 5, 6], "Code.exe")
    _at(clock, MONDAY + timedelta(days=1))
    store.update(goal.id, name="공부", daily_target_minutes=120, weekdays=[0, 1, 2, 3, 4, 5, 6], processes=["Code.exe"], sites=[])

    assert period_target_minutes(store, [MONDAY]) == {goal.id: 60}  # 어제는 그때의 설정
    assert period_target_minutes(store, [MONDAY + timedelta(days=1)]) == {goal.id: 120}  # 오늘은 새 설정


def test_days_the_app_was_closed_are_filled_with_the_settings_before_the_change(store, clock) -> None:
    """월요일에 만들고 금요일에야 고쳤다 — 화·수·목은 그 사이 바뀐 적이 없으니 고치기 전 설정(60분)이 그날들의 설정이다."""
    _at(clock, MONDAY)
    goal = _make(store, "공부", 60, [0, 1, 2, 3, 4, 5, 6], "Code.exe")
    friday = MONDAY + timedelta(days=4)
    _at(clock, friday)
    store.update(goal.id, name="공부", daily_target_minutes=10, weekdays=[0, 1, 2, 3, 4, 5, 6], processes=["Code.exe"], sites=[])

    assert period_target_minutes(store, _week(MONDAY)[:4]) == {goal.id: 60 * 4}
    assert [len(store.snapshots(day)) for day in _week(MONDAY)[:5]] == [1, 1, 1, 1, 1]
    assert period_target_minutes(store, [friday]) == {goal.id: 10}


def test_todays_record_follows_every_change_until_the_day_passes(store, clock) -> None:
    _at(clock, MONDAY)
    goal = _make(store, "공부", 60, [0], "Code.exe")
    store.update(goal.id, name="공부", daily_target_minutes=30, weekdays=[0], processes=["Code.exe"], sites=[])

    assert period_target_minutes(store, [MONDAY]) == {goal.id: 30}


def test_data_from_before_snapshots_existed_is_frozen_from_the_first_goal_on_the_first_change(store, clock) -> None:
    """이 기능 전의 goals.db(스냅샷 없음): 처음 바꿀 때 가장 먼저 만든 목표의 날부터 어제까지를 바꾸기 전 설정으로 굳힌다."""
    _at(clock, MONDAY)
    goal = _make(store, "공부", 60, [0, 1, 2, 3, 4, 5, 6], "Code.exe")
    store._conn.execute("DELETE FROM goal_snapshots")  # 옛 데이터 흉내(스냅샷도, 기록한 날도 없다)
    store._conn.execute("DELETE FROM goal_snapshot_days")
    _at(clock, MONDAY + timedelta(days=3))
    store.update(goal.id, name="공부", daily_target_minutes=5, weekdays=[0, 1, 2, 3, 4, 5, 6], processes=["Code.exe"], sites=[])

    assert period_target_minutes(store, _week(MONDAY)[:3]) == {goal.id: 60 * 3}
    assert store.snapshots(MONDAY - timedelta(days=1)) == []  # 목표가 생기기 전 날은 메우지 않는다


def test_a_clock_that_went_back_does_not_block_saving_or_overwrite_a_later_day(store, clock) -> None:
    _at(clock, MONDAY + timedelta(days=2))
    goal = _make(store, "공부", 60, [0, 1, 2, 3, 4, 5, 6], "Code.exe")
    _at(clock, MONDAY)  # 시계가 이틀 뒤로 갔다
    store.update(goal.id, name="공부", daily_target_minutes=15, weekdays=[0, 1, 2, 3, 4, 5, 6], processes=["Code.exe"], sites=[])

    assert store.get(goal.id).daily_target_minutes == 15  # 저장은 된다
    assert [snap.daily_target_minutes for snap in store.snapshots(MONDAY + timedelta(days=2))] == [60]  # 늦은 날의 기록은 그대로
    assert store.snapshots(MONDAY) == []


def test_changes_from_the_server_also_keep_past_days(store, clock) -> None:
    _at(clock, MONDAY)
    goal = store.create_from_remote(remote_id="r-1", name="공부", daily_target_minutes=60, weekdays=list(range(7)), revision=1)
    thursday = MONDAY + timedelta(days=3)
    _at(clock, thursday)  # 동기화 에이전트가 사흘 뒤에 서버의 변경을 적용했다
    assert store.apply_remote(goal.id, name="공부", daily_target_minutes=90, weekdays=list(range(7)), revision=2)

    assert period_target_minutes(store, _week(MONDAY)[:3]) == {goal.id: 60 * 3}  # 월·화·수는 그때의 설정
    assert period_target_minutes(store, [thursday]) == {goal.id: 90}


def test_a_rejected_change_records_nothing(store, clock) -> None:
    from goals import GoalValidationError

    _at(clock, MONDAY)
    goal = _make(store, "공부", 60, [0, 1, 2, 3, 4, 5, 6], "Code.exe")
    store._conn.execute("DELETE FROM goal_snapshots")
    store._conn.execute("DELETE FROM goal_snapshot_days")
    _at(clock, MONDAY + timedelta(days=2))
    with pytest.raises(GoalValidationError):
        store.update(goal.id, name="", daily_target_minutes=60, weekdays=[0], processes=["Code.exe"], sites=[])

    assert not store.snapshot_recorded(MONDAY)  # 실패한 저장은 트랜잭션째 되돌려진다


def test_a_rest_day_stays_a_rest_day_after_the_goal_starts_covering_that_weekday(store, clock) -> None:
    """평일 목표만 있던 토요일은 "그날 목표 없음"으로 기록된다 — 나중에 주말까지 넓혀도 지난 토요일이 소급해서 목표량에 들어가지 않는다."""
    saturday = MONDAY + timedelta(days=5)
    _at(clock, MONDAY)
    goal = _make(store, "평일", 60, [0, 1, 2, 3, 4], "Code.exe")
    _at(clock, saturday + timedelta(days=1))  # 일요일에 주말도 하기로 했다
    store.update(goal.id, name="평일", daily_target_minutes=60, weekdays=list(range(7)), processes=["Code.exe"], sites=[])

    assert store.snapshot_recorded(saturday) and store.snapshots(saturday) == []
    assert period_target_minutes(store, [saturday]) == {goal.id: 0}
    assert period_target_minutes(store, [saturday + timedelta(days=1)]) == {goal.id: 60}  # 오늘부터는 새 설정


# --- 수행 시간(분자)도 그날의 연결로 센다 ---


def test_the_links_of_a_past_day_stay_after_relinking(store, clock) -> None:
    from goals import goals_counting_on

    _at(clock, MONDAY)
    goal = _make(store, "공부", 60, [0, 1, 2, 3, 4, 5, 6], "Code.exe")
    tuesday = MONDAY + timedelta(days=1)
    _at(clock, tuesday)
    store.update(goal.id, name="공부", daily_target_minutes=60, weekdays=[0, 1, 2, 3, 4, 5, 6], processes=["Zoom.exe"], sites=[])

    current = store.list_goals()
    assert [g.processes for g in goals_counting_on(store, MONDAY, current)] == [("Code.exe",)]
    assert [g.processes for g in goals_counting_on(store, tuesday, current)] == [("Zoom.exe",)]
    assert [g.processes for g in goals_counting_on(store, tuesday + timedelta(days=3), current)] == [("Zoom.exe",)]  # 기록 없는 날 = 지금 연결


def test_a_rest_day_still_has_that_days_links(store, clock) -> None:
    """월요일만 적용하는 목표라도 쉬는 날(일요일)의 시간은 센다 — 그날의 연결도 남아야 연결을 바꾼 뒤에 그날이 바뀌지 않는다."""
    from goals import goals_counting_on

    sunday = MONDAY + timedelta(days=6)
    _at(clock, MONDAY)
    goal = _make(store, "월요일만", 60, [0], "Code.exe")
    _at(clock, sunday + timedelta(days=1))
    store.update(goal.id, name="월요일만", daily_target_minutes=60, weekdays=[0], processes=["Zoom.exe"], sites=[])

    assert store.snapshots(sunday) == []  # 그날 적용된 목표는 없었다
    assert [g.processes for g in goals_counting_on(store, sunday, store.list_goals())] == [("Code.exe",)]


def test_a_goal_that_did_not_exist_yet_counts_nothing_on_earlier_recorded_days(store, clock) -> None:
    from goals import goals_counting_on

    _at(clock, MONDAY)
    _make(store, "먼저", 60, [0, 1, 2, 3, 4, 5, 6], "Code.exe")
    _at(clock, MONDAY + timedelta(days=2))
    later = _make(store, "나중", 60, [0, 1, 2, 3, 4, 5, 6], "Zoom.exe")  # 월·화는 이 목표 없이 굳는다

    counting = goals_counting_on(store, MONDAY, store.list_goals())
    assert later.id not in {g.id for g in counting}


def test_days_with_the_same_links_are_measured_as_one_segment(store, clock) -> None:
    from goals import counting_segments

    _at(clock, MONDAY)
    goal = _make(store, "공부", 60, [0, 1, 2, 3, 4, 5, 6], "Code.exe")
    week = _week(MONDAY)
    assert [len(days) for days, _ in counting_segments(store, week, store.list_goals())] == [7]  # 바꾼 적이 없으면 한 번

    _at(clock, MONDAY + timedelta(days=3))
    store.update(goal.id, name="공부", daily_target_minutes=60, weekdays=[0, 1, 2, 3, 4, 5, 6], processes=["Zoom.exe"], sites=[])
    segments = counting_segments(store, week, store.list_goals())
    assert [(len(days), [g.processes for g in goals]) for days, goals in segments] == [
        (3, [("Code.exe",)]),  # 월~수: 그때의 연결
        (4, [("Zoom.exe",)]),  # 목~일: 오늘(기록)과 그 뒤(기록 없음 = 지금) — 연결이 같아 한 조각
    ]


def test_setting_a_start_date_later_keeps_the_days_before_it(store, clock) -> None:
    """기간 없던 목표에 목요일부터의 기간을 정해도 월~수는 그때처럼 센다 — 지난 날을 지금 기간으로 다시 거르지 않는다."""
    from goals import goals_counting_on

    _at(clock, MONDAY)
    goal = _make(store, "공부", 60, [0, 1, 2, 3, 4, 5, 6], "Code.exe")
    thursday = MONDAY + timedelta(days=3)
    _at(clock, thursday)
    store.update(
        goal.id, name="공부", daily_target_minutes=60, weekdays=[0, 1, 2, 3, 4, 5, 6], processes=["Code.exe"], sites=[],
        start_date=thursday.isoformat(), end_date=(thursday + timedelta(days=10)).isoformat(), today=thursday,
    )

    assert period_target_minutes(store, _week(MONDAY)[:3]) == {goal.id: 60 * 3}
    assert [g.id for g in goals_counting_on(store, MONDAY, store.list_goals())] == [goal.id]
    # 기록 없는 앞날은 지금 기간으로 정한다: 기간이 끝난 뒤의 날은 세지 않는다
    after_end = thursday + timedelta(days=11)
    assert period_target_minutes(store, [after_end]) == {goal.id: 0}
    assert goals_counting_on(store, after_end, store.list_goals()) == []


def test_snapshot_today_fills_the_gap_before_recording_today(store, clock) -> None:
    """마지막 기록(월)과 오늘(토) 사이의 화~금을 먼저 메운다 — 오늘을 먼저 쓰면 그 날들은 영영 기록 없음으로 남는다."""
    _at(clock, MONDAY)
    goal = _make(store, "공부", 60, [0, 1, 2, 3, 4, 5, 6], "Code.exe")
    saturday = MONDAY + timedelta(days=5)
    _at(clock, saturday)
    store.snapshot_today(saturday)
    store.update(goal.id, name="공부", daily_target_minutes=10, weekdays=[0, 1, 2, 3, 4, 5, 6], processes=["Code.exe"], sites=[])

    assert all(store.snapshot_recorded(day) for day in _week(MONDAY)[:6])
    assert period_target_minutes(store, _week(MONDAY)[1:5]) == {goal.id: 60 * 4}


def test_day_start_of_a_local_time_is_that_days_local_midnight() -> None:
    """실행 중처럼 이 PC의 시간대로 준 시각이면, 지금의 오프셋을 붙이지 않고 그날 자정을 이 PC의 시간대로 다시 구한다(서머타임 날에도 맞다)."""
    now = datetime(2026, 11, 5, 15, 30).astimezone()

    assert day_start(now) == local_midnight(now.date())


def test_day_start_of_a_time_in_another_zone_keeps_that_zone() -> None:
    """이 PC와 다른 시간대로 준 시각(시험 등)은 그 시간대의 0시다."""
    here = datetime(2026, 11, 5, 15, 30).astimezone().utcoffset()
    other = timezone(here + timedelta(hours=3))
    now = datetime(2026, 11, 5, 15, 30, tzinfo=other)

    assert day_start(now) == datetime(2026, 11, 5, tzinfo=other)


def test_day_start_needs_a_time_zone() -> None:
    with pytest.raises(ValueError):
        day_start(datetime(2026, 11, 5, 15, 30))
