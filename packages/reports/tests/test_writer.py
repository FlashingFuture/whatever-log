"""하루 보고서 작성: 들어갈 목표, 이 PC의 시간·연결별 시간, 연속 달성, 한 번만 쓰기, 00:05 전에는 쓰지 않기."""

import sqlite3
from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from goals import GoalStore
from recorder.sampling import TickSample
from recorder.storage import open_db, save_tick
from reports import ReportNotReadyError, can_write, earliest_write_at, write_report

KST = timezone(timedelta(hours=9))
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
CREATED = datetime(2026, 11, 1, 12, 0, tzinfo=KST)  # 일요일
DAY = date(2026, 11, 5)  # 목요일
NEXT_MORNING = datetime(2026, 11, 6, 9, 0, tzinfo=KST)


class _Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _active(conn, day: date, process: str, minutes: int, *, hour: int = 20) -> None:
    """그날 KST hour시부터 minutes분 동안 process가 활성(15초 간격 틱 — 마지막 틱까지 넣어야 minutes분이 된다)."""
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


def _goal(store, name="공부", processes=("Code.exe", "Notion.exe"), weekdays=ALL_DAYS, target=10):
    return store.create(
        name=name,
        daily_target_minutes=target,
        weekdays=weekdays,
        processes=list(processes),
        known_processes=list(processes),
    )


def _write(store, recorder_db, day=DAY, now=NEXT_MORNING):
    return write_report(store, recorder_db, day, now=now, tz=KST)


def _record(recorder_db, entries):
    conn = open_db(recorder_db)
    try:
        for day, process, minutes, hour in entries:
            _active(conn, day, process, minutes, hour=hour)
    finally:
        conn.close()


# --- 언제 쓸 수 있나 ---


def test_a_day_can_be_written_from_five_past_midnight_the_next_day() -> None:
    assert earliest_write_at(DAY, KST) == datetime(2026, 11, 6, 0, 5, tzinfo=KST)
    assert not can_write(DAY, datetime(2026, 11, 6, 0, 4, 59, tzinfo=KST), KST)
    assert can_write(DAY, datetime(2026, 11, 6, 0, 5, tzinfo=KST), KST)


def test_writing_too_early_is_refused_and_writes_nothing(store, recorder_db) -> None:
    _goal(store)
    with pytest.raises(ReportNotReadyError):
        _write(store, recorder_db, now=datetime(2026, 11, 6, 0, 1, tzinfo=KST))
    assert store.daily_report(DAY) is None


# --- 칸 ---


def test_a_card_holds_this_pcs_minutes_links_tier_and_sentence(store, recorder_db) -> None:
    goal = _goal(store, target=30)
    _record(recorder_db, [(DAY, "Code.exe", 20, 9), (DAY, "Notion.exe", 5, 10), (DAY, "game.exe", 40, 11)])

    report = _write(store, recorder_db)

    assert report is not None and report.day == DAY
    (card,) = report.goals
    assert (card.goal_id, card.goal_name, card.minutes, card.target_minutes) == (goal.id, "공부", 25, 30)
    assert card.tier == "close" and card.streak == 0
    assert card.links == (("Code.exe", 20), ("Notion.exe", 5))  # 긴 것부터, 연결 안 한 game.exe는 없다
    assert card.template_ids[0].startswith("main.close.") and card.sentence
    assert card.template_ids[1].startswith("sub.top_target.") and "Code.exe" in card.sentence


def test_only_goals_inside_their_period_are_included(store, recorder_db, clock) -> None:
    weekend = _goal(store, name="주말", processes=("game.exe",), weekdays=[5, 6])  # 목요일은 목표 없는 요일
    _goal(store, name="연결 없음", processes=())
    clock.now = datetime(2026, 11, 7, 12, 0, tzinfo=KST)
    _goal(store, name="나중에 만듦", processes=("Slack.exe",))
    _record(recorder_db, [(DAY, "game.exe", 15, 9)])

    report = _write(store, recorder_db)

    assert [card.goal_name for card in report.goals] == ["주말"]
    (card,) = report.goals
    assert (card.goal_id, card.tier, card.minutes, card.target_minutes) == (weekend.id, "off_day", 15, 0)
    assert len(card.template_ids) == 1


def test_a_day_without_any_goal_is_not_written(store, recorder_db) -> None:
    _goal(store, processes=())
    assert _write(store, recorder_db) is None
    assert store.daily_report(DAY) is None


# --- 연속 달성 ---


def test_the_streak_counts_back_through_met_days_and_skips_off_days(store, recorder_db) -> None:
    _goal(store, processes=("Code.exe",), weekdays=[0, 1, 3, 4, 5, 6])  # 수요일(11-04)은 목표 없는 요일
    _record(
        recorder_db,
        [
            (date(2026, 11, 1), "Code.exe", 3, 20),  # 일: 놓침 — 여기서 멈춘다
            (date(2026, 11, 2), "Code.exe", 12, 20),  # 월: 달성
            (date(2026, 11, 3), "Code.exe", 10, 20),  # 화: 달성
            (DAY, "Code.exe", 11, 20),  # 목: 달성
        ],
    )

    (card,) = _write(store, recorder_db).goals

    assert card.tier == "achieved" and card.streak == 3
    assert card.template_ids[1].startswith("sub.streak.") and "3일" in card.sentence


def test_the_streak_stops_at_the_day_the_goal_was_created(store, recorder_db) -> None:
    _goal(store, processes=("Code.exe",))
    _record(recorder_db, [(date(2026, 10, 31), "Code.exe", 30, 20)] + [(date(2026, 11, d), "Code.exe", 10, 20) for d in range(1, 6)])
    assert _write(store, recorder_db).goals[0].streak == 5  # 10-31은 목표를 만들기 전


def test_the_streak_continues_from_the_previous_report_without_measuring_again(store, recorder_db, tmp_path) -> None:
    _goal(store, processes=("Code.exe",))
    _record(recorder_db, [(date(2026, 11, d), "Code.exe", 10, 20) for d in range(1, 5)])
    assert _write(store, recorder_db, day=date(2026, 11, 4)).goals[0].streak == 4

    only_today = tmp_path / "only-today.db"  # 어제까지의 기록이 없어도 어제 보고서의 "4일"을 이어 받는다
    open_db(only_today).close()
    _record(only_today, [(DAY, "Code.exe", 10, 20)])
    assert _write(store, only_today).goals[0].streak == 5


def test_a_report_of_a_deleted_goal_with_the_same_id_is_not_carried(store, recorder_db, clock) -> None:
    old = _goal(store, processes=("Code.exe",))
    _record(recorder_db, [(date(2026, 11, d), "Code.exe", 10, 20) for d in range(1, 6)])
    assert _write(store, recorder_db, day=date(2026, 11, 4)).goals[0].streak == 4

    clock.now = datetime(2026, 11, 5, 8, 0, tzinfo=KST)  # 지우고 새 목표를 만들면 id가 다시 쓰일 수 있다
    store.delete(old.id)
    new = _goal(store, name="독서", processes=("Code.exe",))
    assert new.id == old.id
    assert _write(store, recorder_db).goals[0].streak == 1  # 새 목표의 첫날 — 옛 목표의 "4일"을 이어 받지 않는다


def test_a_missed_day_has_no_streak(store, recorder_db) -> None:
    _goal(store, processes=("Code.exe",))
    _record(recorder_db, [(date(2026, 11, 4), "Code.exe", 10, 20), (DAY, "Code.exe", 2, 20)])
    assert _write(store, recorder_db).goals[0].streak == 0


# --- 한 번만, 바꾸지 않는다 ---


def test_the_report_is_written_once_and_not_measured_again(store, recorder_db, tmp_path) -> None:
    goal = _goal(store)
    _record(recorder_db, [(DAY, "Code.exe", 4, 9)])
    first = _write(store, recorder_db)

    _record(recorder_db, [(DAY, "Code.exe", 30, 12)])  # 늦게 들어온 기록도 작성한 보고서를 바꾸지 않는다
    store.update(goal.id, name="독서", daily_target_minutes=60, weekdays=ALL_DAYS, processes=["Code.exe"], known_processes=["Code.exe"])

    assert _write(store, recorder_db) == first
    assert write_report(store, tmp_path / "없는.db", DAY, now=NEXT_MORNING, tz=KST) == first  # 있으면 기록 DB를 열지 않는다
    assert first.goals[0].goal_name == "공부" and first.goals[0].minutes == 4


def test_a_report_written_later_uses_the_name_the_goal_had_that_day(store, recorder_db, clock) -> None:
    goal = _goal(store)
    clock.now = NEXT_MORNING  # 그날이 지난 뒤에 이름을 바꿨다(그날까지의 하루 스냅샷이 남는다)
    store.update(goal.id, name="독서", daily_target_minutes=10, weekdays=ALL_DAYS, processes=["Code.exe", "Notion.exe"], known_processes=["Code.exe", "Notion.exe"])
    assert _write(store, recorder_db).goals[0].goal_name == "공부"


def test_an_unreadable_recorder_db_writes_nothing(store, tmp_path) -> None:
    _goal(store)
    with pytest.raises(sqlite3.Error):
        write_report(store, tmp_path / "없는.db", DAY, now=NEXT_MORNING, tz=KST)
    assert store.daily_report(DAY) is None


def test_sentences_rotate_with_the_goals_earlier_reports(store, recorder_db) -> None:
    _goal(store, processes=("Code.exe",))
    days = [date(2026, 11, d) for d in range(1, 6)]
    _record(recorder_db, [(day, "Code.exe", 5, 20) for day in days])  # 매일 50% (partial)
    used = []
    for day in days:
        report = write_report(store, recorder_db, day, now=NEXT_MORNING, tz=KST)
        used.append(report.goals[0].template_ids[0])
    assert all(item.startswith("main.partial.") for item in used)
    assert len(set(used)) == len(used)


def test_site_time_is_measured_with_the_days_links_even_after_the_browser_is_unlinked(store, recorder_db, clock) -> None:
    goal = store.create(
        name="공부",
        daily_target_minutes=10,
        weekdays=ALL_DAYS,
        processes=["Code.exe"],
        sites=[{"browser": "chrome.exe", "domain": "github.com"}],
        known_processes=["Code.exe"],
        known_browsers=["chrome.exe"],
    )
    conn = open_db(recorder_db)
    try:
        start = datetime(2026, 11, 5, 20, 0, tzinfo=KST)
        for step in range(8 * 4 + 1):
            save_tick(
                conn,
                TickSample(
                    sampled_at=(start + timedelta(seconds=15 * step)).astimezone(UTC),
                    foreground_process="chrome.exe",
                    windowed_processes=frozenset({"chrome.exe"}),
                    seconds_since_last_input=0.0,
                    foreground_site="github.com",
                ),
            )
    finally:
        conn.close()
    _record(recorder_db, [(DAY, "Code.exe", 4, 9)])
    # 하루 스냅샷은 이 PC의 날짜로 남는다 — 이 PC의 시간대로 11-06 낮에 바꾼다(KST로 주면 UTC·PST에서는 아직 11-05라 그날의 연결이 바뀐다)
    clock.now = datetime(2026, 11, 6, 12, 0).astimezone()
    store.update(goal.id, name="공부", daily_target_minutes=10, weekdays=ALL_DAYS, processes=["Code.exe"], sites=[], known_processes=["Code.exe"])

    (card,) = _write(store, recorder_db).goals

    assert card.minutes == 12 and card.tier == "exceeded"  # 12/10 = 120%
    assert card.links == (("github.com", 8), ("Code.exe", 4))
