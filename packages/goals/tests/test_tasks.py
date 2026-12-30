"""목표 할 일(docs/goals.md "할 일"): 연결의 하루 분, 그날 할 일, 연결 줄의 손 체크, 그날의 줄 목록 판단. 모두 임시 폴더의 goals.db로 시험한다."""

import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from goals import (
    DONE_AUTO,
    DONE_MANUAL,
    MAX_TASKS_PER_DAY,
    TASK_DAYS_AHEAD,
    GoalNotFoundError,
    GoalStore,
    GoalValidationError,
    LinkMinutes,
    StaleRevisionError,
    TaskNotFoundError,
    TaskStore,
    day_items,
    goals_for_day,
    task_counts,
)
from goals import task_store
from goals.store import SCHEMA_VERSION


class Clock:
    """시험이 날짜를 넘길 수 있는 시계. 날짜는 이 PC의 시간대로 읽는다(저장소의 "오늘"과 같은 방식)."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    @property
    def today(self):
        return self.now.astimezone().date()

    def next_day(self, days: int = 1) -> None:
        self.now += timedelta(days=days)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    with GoalStore(tmp_path / "goals.db", now=clock) as opened:
        yield opened


def _goal(store, name="공부", processes=("Code.exe",), sites=(), link_minutes=(), weekdays=range(7)):
    return store.create(
        name=name,
        daily_target_minutes=60,
        weekdays=list(weekdays),
        processes=list(processes),
        sites=[{"browser": browser, "domain": domain} for browser, domain in sites],
        link_minutes=list(link_minutes),
    )


def _update(store, goal, **changes):
    fields = {
        "name": goal.name,
        "daily_target_minutes": goal.daily_target_minutes,
        "weekdays": sorted(goal.weekdays),
        "processes": list(goal.processes),
        "sites": [{"browser": site.browser, "domain": site.domain} for site in goal.sites],
        "link_minutes": [{"kind": item.kind, "name": item.name, "minutes": item.minutes} for item in goal.link_minutes],
    }
    return store.update(goal.id, **(fields | changes))


def _codes(error: GoalValidationError) -> set[tuple[str, str]]:
    return {(item.field, item.code) for item in error.errors}


# --- 연결의 하루 분 ---


def test_link_minutes_are_saved_per_link_and_an_update_without_them_clears_them(store) -> None:
    """하루 분은 목표 설정의 일부다 — 목표 수정이 통째로 바꾸고(주지 않으면 지운다) 판 번호가 오른다."""
    goal = _goal(
        store,
        processes=["Code.exe", "notepad.exe"],
        sites=[("chrome.exe", "github.com")],
        link_minutes=[{"kind": "process", "name": "code.exe", "minutes": 30}, {"kind": "site", "name": "chrome.exe/github.com", "minutes": 20}],
    )
    # 이름은 비교 키로 맞추고 저장은 연결의 이름으로 — 대소문자가 다르게 보내도 연결에 붙는다.
    assert goal.link_minutes == (LinkMinutes("process", "Code.exe", 30), LinkMinutes("site", "chrome.exe/github.com", 20))
    assert goal.minutes_for("process", "notepad.exe") is None

    cleared = _update(store, goal, link_minutes=[])
    assert cleared.link_minutes == () and cleared.revision == goal.revision + 1


def test_an_update_that_leaves_out_link_minutes_keeps_them_for_the_links_that_remain(store) -> None:
    """하루 분은 선택 칸이다 — 그 칸을 모르는 수정(목표 수정 폼, 연결 옮기기, 서버 값 적용)이 보내지 않아도 지워지지 않는다. 빠진 연결의 것만 같이 빠진다."""
    goal = _goal(
        store,
        processes=["Code.exe", "notepad.exe"],
        link_minutes=[{"kind": "process", "name": "Code.exe", "minutes": 30}, {"kind": "process", "name": "notepad.exe", "minutes": 10}],
    )
    fields = {"name": "이름만 바꿈", "daily_target_minutes": 60, "weekdays": list(range(7)), "processes": ["CODE.EXE"], "sites": []}
    renamed = store.update(goal.id, **fields)  # hub의 지금 모양 그대로 — link_minutes 없이
    assert renamed.link_minutes == (LinkMinutes("process", "CODE.EXE", 30),)
    assert store.update(goal.id, **fields, link_minutes=[]).link_minutes == ()


def test_link_minutes_must_name_a_link_of_the_same_input_and_be_in_range(store) -> None:
    with pytest.raises(GoalValidationError) as caught:
        _goal(
            store,
            link_minutes=[
                {"kind": "process", "name": "other.exe", "minutes": 30},
                {"kind": "process", "name": "Code.exe", "minutes": 0},
                {"kind": "process", "name": "Code.exe", "minutes": 1.5},
                {"kind": "window", "name": "Code.exe", "minutes": 10},
                {"kind": "process", "name": "Code.exe"},
            ],
        )
    assert _codes(caught.value) == {
        ("link_minutes[0]", "not_linked"),
        ("link_minutes[1]", "range"),
        ("link_minutes[2]", "type"),
        ("link_minutes[3]", "type"),
        ("link_minutes[4]", "type"),
    }
    with pytest.raises(GoalValidationError) as caught:
        _goal(store, link_minutes=[{"kind": "process", "name": "Code.exe", "minutes": 10}, {"kind": "process", "name": "CODE.EXE", "minutes": 20}])
    assert _codes(caught.value) == {("link_minutes[1]", "duplicate")}


def test_a_past_day_keeps_the_link_minutes_it_had(store, clock) -> None:
    """지난 날은 확정이다 — 하루 분을 다음 날 바꿔도 그날 연결 줄의 저절로 완료는 그날의 값으로 판단한다."""
    goal = _goal(store, link_minutes=[{"kind": "process", "name": "Code.exe", "minutes": 30}])
    first_day = clock.today
    clock.next_day()
    _update(store, goal, link_minutes=[{"kind": "process", "name": "Code.exe", "minutes": 90}])

    (that_day,) = goals_for_day(store, first_day, store.list_goals())
    assert that_day.minutes_for("process", "Code.exe") == 30
    # 하루 분은 스냅샷과 같은 문장으로 읽는다(연결과 하루 분이 서로 다른 설정에서 오지 않게).
    assert store.snapshots(first_day)[0].link_minutes == (LinkMinutes("process", "Code.exe", 30),)
    (today,) = goals_for_day(store, clock.today, store.list_goals())
    assert today.minutes_for("process", "Code.exe") == 90


# --- 그날 할 일 ---


def test_tasks_belong_to_a_goal_or_to_other_and_can_be_written_up_to_30_days_ahead(store, clock) -> None:
    goal = _goal(store)
    today = clock.today
    mine = store.tasks.create(goal_id=goal.id, day=today.isoformat(), title="3장 연습문제 풀기")
    other = store.tasks.create(goal_id=None, day=(today + timedelta(days=TASK_DAYS_AHEAD)).isoformat(), title="장보기")

    assert (mine.goal_id, mine.day, mine.done, mine.moved, mine.revision) == (goal.id, today, False, False, 1)
    assert other.goal_id is None and len(other.uid) == 32 and other.uid != mine.uid
    assert store.tasks.on_day(today) == [mine]

    for day in (today - timedelta(days=1), today + timedelta(days=TASK_DAYS_AHEAD + 1)):
        with pytest.raises(GoalValidationError) as caught:
            store.tasks.create(goal_id=None, day=day.isoformat(), title="x")
        assert _codes(caught.value) == {("day", "range")}
    with pytest.raises(GoalNotFoundError):
        store.tasks.create(goal_id=999, day=today.isoformat(), title="x")


def test_a_task_title_follows_the_goal_name_rules_and_may_repeat(store, clock) -> None:
    day = clock.today.isoformat()
    for bad, code in ((" 앞 공백", "whitespace_edges"), ("줄\n바꿈", "invalid_characters"), ("", "length"), ("가" * 101, "length"), (3, "type")):
        with pytest.raises(GoalValidationError) as caught:
            store.tasks.create(goal_id=None, day=day, title=bad)
        assert _codes(caught.value) == {("title", code)}
    store.tasks.create(goal_id=None, day=day, title="가" * 100)
    store.tasks.create(goal_id=None, day=day, title="같은 일")
    store.tasks.create(goal_id=None, day=day, title="같은 일")  # 중복은 허용한다


def test_each_goal_and_other_hold_up_to_30_tasks_a_day_not_counting_moved_rows(store, clock) -> None:
    goal = _goal(store)
    today = clock.today.isoformat()
    tasks = [store.tasks.create(goal_id=goal.id, day=today, title=f"{n}") for n in range(MAX_TASKS_PER_DAY)]
    with pytest.raises(GoalValidationError) as caught:
        store.tasks.create(goal_id=goal.id, day=today, title="하나 더")
    assert _codes(caught.value) == {("tasks", "too_many")}
    store.tasks.create(goal_id=None, day=today, title="기타는 따로 센다")

    store.tasks.move(tasks[0].id, (clock.today + timedelta(days=1)).isoformat())
    store.tasks.create(goal_id=goal.id, day=today, title="옮긴 자리")  # 옮겨 간 줄은 세지 않는다


def test_renaming_takes_the_revision_it_read_but_checking_does_not(store, clock) -> None:
    """제목은 다른 창에서 먼저 고쳤으면 거절한다(409). 완료 체크는 켜고 끄기라 판이 필요 없고 판을 올리지도 않는다."""
    task = store.tasks.create(goal_id=None, day=clock.today.isoformat(), title="초안")
    renamed = store.tasks.rename(task.id, "고친 제목", base_revision=1)
    assert (renamed.title, renamed.revision) == ("고친 제목", 2)
    with pytest.raises(StaleRevisionError):
        store.tasks.rename(task.id, "낡은 창", base_revision=1)

    done = store.tasks.set_done(task.id, True)
    assert done.done and done.revision == 2
    clock.now += timedelta(minutes=5)
    assert store.tasks.set_done(task.id, True).done_at == done.done_at  # 다시 체크해도 처음 완료한 시각 그대로
    assert not store.tasks.set_done(task.id, False).done
    with pytest.raises(TaskNotFoundError):
        store.tasks.set_done(999, True)


def test_linking_an_other_task_to_a_goal_keeps_its_number_and_day(store, clock) -> None:
    goal = _goal(store)
    task = store.tasks.create(goal_id=None, day=clock.today.isoformat(), title="목표 없이 적은 것")
    linked = store.tasks.link_to_goal(task.id, goal.id)
    assert (linked.id, linked.uid, linked.day, linked.goal_id) == (task.id, task.uid, task.day, goal.id)
    with pytest.raises(GoalNotFoundError):
        store.tasks.link_to_goal(task.id, 999)


def test_moving_leaves_the_old_row_with_where_it_went(store, clock) -> None:
    """못 끝낸 할 일은 저절로 넘기지 않는다. 옮기면 새 할 일이 생기고, 옛 줄은 "N일로 옮김"으로 남아 다시 옮기거나 체크하지 않는다."""
    goal = _goal(store)
    task = store.tasks.create(goal_id=goal.id, day=clock.today.isoformat(), title="보고서 쓰기")
    yesterday = clock.today
    clock.next_day()

    moved = store.tasks.move(task.id, clock.today.isoformat())  # 오늘로 가져오기
    assert (moved.goal_id, moved.day, moved.title, moved.done) == (goal.id, clock.today, "보고서 쓰기", False)
    assert moved.id != task.id and moved.uid != task.uid
    old = store.tasks.get(task.id)
    assert (old.moved_to, old.moved_to_day, old.done) == (moved.id, clock.today, False)
    assert store.tasks.on_day(yesterday) == [old]

    for action in (
        lambda: store.tasks.move(task.id, (clock.today + timedelta(days=1)).isoformat()),
        lambda: store.tasks.set_done(task.id, True),
        lambda: store.tasks.rename(task.id, "x"),
        lambda: store.tasks.link_to_goal(task.id, goal.id),
    ):
        with pytest.raises(GoalValidationError) as caught:
            action()
        assert _codes(caught.value) == {("task", "moved")}

    with pytest.raises(GoalValidationError) as caught:
        store.tasks.move(moved.id, clock.today.isoformat())
    assert _codes(caught.value) == {("day", "same_day")}
    store.tasks.set_done(moved.id, True)
    with pytest.raises(GoalValidationError) as caught:
        store.tasks.move(moved.id, (clock.today + timedelta(days=2)).isoformat())
    assert _codes(caught.value) == {("task", "done")}


def test_a_past_day_task_can_be_checked_late(store, clock) -> None:
    task = store.tasks.create(goal_id=None, day=clock.today.isoformat(), title="어제 한 일")
    clock.next_day()
    assert store.tasks.set_done(task.id, True).done


def test_task_numbers_are_never_reused(store, clock) -> None:
    """가장 큰 번호의 할 일을 지워도 그 번호를 다시 주지 않는다 — 지운 할 일을 가리키던 창의 요청이 새 할 일에 닿지 않게, 옮긴 줄이 다른 할 일을 가리키지 않게."""
    day = clock.today.isoformat()
    first = store.tasks.create(goal_id=None, day=day, title="하나")
    moved = store.tasks.move(first.id, (clock.today + timedelta(days=1)).isoformat())
    store.tasks.delete(moved.id)
    assert store.tasks.create(goal_id=None, day=day, title="새것").id == moved.id + 1
    with pytest.raises(TaskNotFoundError):
        store.tasks.delete(moved.id)


def test_deleting_the_task_a_row_moved_to_brings_the_row_back(store, clock) -> None:
    """옮겨 간 할 일을 지우면 옛 줄은 다시 못 끝낸 할 일이다 — 되살릴 길 없이 "옮김"으로 남지 않고, 다시 옮기거나 체크할 수 있다."""
    task = store.tasks.create(goal_id=None, day=clock.today.isoformat(), title="보고서")
    moved = store.tasks.move(task.id, (clock.today + timedelta(days=1)).isoformat())
    assert task_counts(day_items(None, store.tasks.on_day(clock.today))) == (0, 0)

    store.tasks.delete(moved.id)
    back = store.tasks.get(task.id)
    assert (back.moved, back.moved_to, back.moved_to_day) == (False, None, None)
    assert task_counts(day_items(None, store.tasks.on_day(clock.today))) == (0, 1)
    again = store.tasks.move(task.id, (clock.today + timedelta(days=2)).isoformat())
    assert store.tasks.get(task.id).moved_to == again.id


def test_a_freed_row_counts_toward_the_daily_limit_again(store, clock) -> None:
    today = clock.today.isoformat()
    tasks = [store.tasks.create(goal_id=None, day=today, title=f"{n}") for n in range(MAX_TASKS_PER_DAY)]
    moved = store.tasks.move(tasks[0].id, (clock.today + timedelta(days=1)).isoformat())
    store.tasks.create(goal_id=None, day=today, title="빈 자리")
    store.tasks.delete(moved.id)  # 옛 줄이 다시 그날 할 일이 되어 31개 — 더는 받지 않는다
    with pytest.raises(GoalValidationError):
        store.tasks.create(goal_id=None, day=today, title="하나 더")


def test_deleting_a_goal_sends_its_tasks_to_other_and_drops_its_link_checks(store, clock) -> None:
    kept = _goal(store, name="남는 목표", processes=["a.exe"])
    goal = _goal(store, name="지울 목표", processes=["b.exe"])
    task = store.tasks.create(goal_id=goal.id, day=clock.today.isoformat(), title="쓴 글은 남는다")
    store.tasks.set_link_check(goal.id, day=clock.today.isoformat(), kind="process", name="b.exe", checked=True)
    store.tasks.set_link_check(kept.id, day=clock.today.isoformat(), kind="process", name="a.exe", checked=True)

    store.delete(goal.id)
    after = store.tasks.get(task.id)
    assert (after.goal_id, after.title, after.local_only) == (None, "쓴 글은 남는다", False)
    assert store.tasks.link_checks(clock.today) == {kept.id: {("process", "a.exe")}}


def test_tasks_of_a_local_only_goal_stay_marked_after_leaving_it(store, clock) -> None:
    """이 PC에만 두기로 한 목표의 할 일은 기타로 가도(목표 삭제) 공유하지 않는 할 일로 남는다. 그런 목표로 연결해 들어온 할 일도 표시된다."""
    goal = _goal(store)
    store.set_sync_state(goal.id, "local_only")
    task = store.tasks.create(goal_id=goal.id, day=clock.today.isoformat(), title="비밀")
    other = store.tasks.create(goal_id=None, day=clock.today.isoformat(), title="기타였던 것")
    assert task.local_only and not other.local_only
    assert store.tasks.link_to_goal(other.id, goal.id).local_only

    store.delete(goal.id)
    assert [(item.goal_id, item.local_only) for item in store.tasks.on_day(clock.today)] == [(None, True), (None, True)]


def test_choosing_local_only_or_unlinking_marks_the_goals_existing_tasks(store, clock) -> None:
    chosen, unlinked = _goal(store, name="고른 것", processes=["a.exe"]), _goal(store, name="끊은 것", processes=["b.exe"])
    first = store.tasks.create(goal_id=chosen.id, day=clock.today.isoformat(), title="먼저 적은 것")
    second = store.tasks.create(goal_id=unlinked.id, day=clock.today.isoformat(), title="연결 끊기 전")
    store.set_sync_state(chosen.id, "local_only")
    store.link_remote(unlinked.id, "remote-1", 1)
    store.unlink(unlinked.id)  # 연결을 끊으면 이 PC에만 두는 목표가 된다
    assert store.tasks.get(first.id).local_only and store.tasks.get(second.id).local_only


def test_deleting_a_local_only_goal_marks_its_tasks_even_if_nothing_marked_them_before(store, clock, tmp_path) -> None:
    """목표 삭제가 마지막 방어선이다 — 표시 없이 local_only가 된 목표(표시를 잊은 경로)의 할 일도 기타로 가기 전에 표시한다."""
    goal = _goal(store)
    task = store.tasks.create(goal_id=goal.id, day=clock.today.isoformat(), title="표시 안 된 것")
    raw = sqlite3.connect(tmp_path / "goals.db", isolation_level=None)
    raw.execute("UPDATE goals SET sync_state = 'local_only' WHERE id = ?", (goal.id,))
    raw.close()
    store.delete(goal.id)
    assert store.tasks.get(task.id).local_only


# --- 연결 줄의 손 체크 ---


def test_a_link_without_minutes_is_checked_by_hand_and_toggling_is_idempotent(store, clock) -> None:
    goal = _goal(store, processes=["Code.exe"], sites=[("chrome.exe", "github.com")])
    day = clock.today.isoformat()
    for _ in range(2):
        store.tasks.set_link_check(goal.id, day=day, kind="site", name="chrome.exe/github.com", checked=True)
    assert store.tasks.link_checks(clock.today) == {goal.id: {("site", "chrome.exe/github.com")}}
    for _ in range(2):
        store.tasks.set_link_check(goal.id, day=day, kind="site", name="chrome.exe/github.com", checked=False)
    assert store.tasks.link_checks(clock.today) == {}


def test_a_link_check_must_name_that_days_hand_checked_link_on_today_or_before(store, clock) -> None:
    goal = _goal(store, processes=["Code.exe", "auto.exe"], link_minutes=[{"kind": "process", "name": "auto.exe", "minutes": 10}])
    today = clock.today.isoformat()
    cases = (
        ({"day": today, "kind": "process", "name": "other.exe"}, ("name", "not_linked")),
        ({"day": today, "kind": "process", "name": "auto.exe"}, ("name", "auto")),
        ({"day": (clock.today + timedelta(days=1)).isoformat(), "kind": "process", "name": "Code.exe"}, ("day", "future")),
        ({"day": today, "kind": "window", "name": "Code.exe"}, ("name", "type")),
        ({"day": "2026-13-01", "kind": "process", "name": "Code.exe"}, ("day", "format")),
    )
    for fields, code in cases:
        with pytest.raises(GoalValidationError) as caught:
            store.tasks.set_link_check(goal.id, checked=True, **fields)
        assert _codes(caught.value) == {code}
    with pytest.raises(GoalNotFoundError):
        store.tasks.set_link_check(999, day=today, kind="process", name="Code.exe", checked=True)


def test_a_past_link_check_follows_that_days_links(store, clock) -> None:
    """지난 날은 그날의 연결로 판단한다 — 연결을 바꾼 뒤에도 그날 있던 연결은 늦게 체크할 수 있고, 그날 없던 연결은 안 된다."""
    goal = _goal(store, processes=["old.exe"])
    first_day = clock.today.isoformat()
    clock.next_day()
    _update(store, goal, processes=["new.exe"])

    store.tasks.set_link_check(goal.id, day=first_day, kind="process", name="old.exe", checked=True)
    with pytest.raises(GoalValidationError):
        store.tasks.set_link_check(goal.id, day=first_day, kind="process", name="new.exe", checked=True)


def test_a_link_check_is_refused_on_a_day_the_goal_does_not_apply(store, clock) -> None:
    """연결 줄은 목표가 적용되는 날에만 있다 — 쉬는 요일의 체크는 받지 않는다(기록한 날은 그날의 스냅샷, 아니면 지금 요일로)."""
    off_today = [day for day in range(7) if day != clock.today.weekday()]
    goal = _goal(store, weekdays=off_today)  # 만들면 오늘이 기록된다 — 오늘은 적용되지 않는 날
    with pytest.raises(GoalValidationError) as caught:
        store.tasks.set_link_check(goal.id, day=clock.today.isoformat(), kind="process", name="Code.exe", checked=True)
    assert _codes(caught.value) == {("day", "not_applied")}

    later = _goal(store, name="나중", processes=["later.exe"])
    clock.next_day(7)  # 기록하지 않은 날 — 지금 목표의 요일로 판단한다
    store.tasks.set_link_check(later.id, day=clock.today.isoformat(), kind="process", name="later.exe", checked=True)
    with pytest.raises(GoalValidationError) as caught:
        store.tasks.set_link_check(goal.id, day=clock.today.isoformat(), kind="process", name="Code.exe", checked=True)
    assert _codes(caught.value) == {("day", "not_applied")}


def test_a_link_check_survives_a_case_only_rename_and_unchecks_under_either_spelling(store, clock) -> None:
    """같은 날 연결 이름의 대소문자만 바꿔 저장해도 같은 연결이다 — 체크가 남고, 지금 표기로 풀면 옛 표기의 체크도 지워진다."""
    goal = _goal(store, processes=["Code.exe"])
    day = clock.today.isoformat()
    store.tasks.set_link_check(goal.id, day=day, kind="process", name="code.EXE", checked=True)
    assert store.tasks.link_checks(clock.today) == {goal.id: {("process", "Code.exe")}}  # 그날의 이름으로 남긴다
    _update(store, store.get(goal.id), processes=["CODE.EXE"])

    (applied,) = goals_for_day(store, clock.today, store.list_goals())
    (item,) = day_items(applied, [], checks=store.tasks.link_checks(clock.today).get(goal.id, ()))
    assert (item.name, item.done, item.done_reason) == ("CODE.EXE", True, DONE_MANUAL)

    store.tasks.set_link_check(goal.id, day=day, kind="process", name="CODE.EXE", checked=False)
    assert store.tasks.link_checks(clock.today) == {}


# --- 그날의 줄 목록(goals.tasks.day_items) ---


def test_day_items_put_link_rows_first_and_judge_auto_and_manual_completion(store, clock) -> None:
    goal = _goal(
        store,
        processes=["Code.exe", "notepad.exe"],
        sites=[("chrome.exe", "github.com")],
        link_minutes=[{"kind": "process", "name": "Code.exe", "minutes": 30}, {"kind": "site", "name": "chrome.exe/github.com", "minutes": 10}],
    )
    task = store.tasks.create(goal_id=goal.id, day=clock.today.isoformat(), title="할 일")
    store.tasks.set_done(task.id, True)
    (applied,) = goals_for_day(store, clock.today, store.list_goals())

    items = day_items(
        applied,
        store.tasks.on_day(clock.today),
        checks={("process", "notepad.exe"), ("process", "Code.exe")},  # 하루 분이 있는 연결의 손 체크는 보지 않는다
        by_process={"code.exe": 20 * 60, "CODE.EXE": 10 * 60},  # 대소문자가 다르게 기록된 이름도 한 연결로 센다
        by_site={("chrome.exe", "github.com"): 5 * 60},
    )
    assert [(item.kind, item.name, item.done, item.done_reason) for item in items] == [
        ("process", "Code.exe", True, DONE_AUTO),
        ("process", "notepad.exe", True, DONE_MANUAL),
        ("site", "chrome.exe/github.com", False, None),
        ("task", "할 일", True, DONE_MANUAL),
    ]
    assert items[0].seconds == 30 * 60 and items[0].daily_minutes == 30 and items[3].task.id == task.id
    assert task_counts(items) == (3, 4)


def test_a_day_the_goal_does_not_apply_has_only_its_tasks_and_moved_rows_are_not_counted(store, clock) -> None:
    task = store.tasks.create(goal_id=None, day=clock.today.isoformat(), title="옮길 것")
    kept = store.tasks.create(goal_id=None, day=clock.today.isoformat(), title="남은 것")
    store.tasks.move(task.id, (clock.today + timedelta(days=1)).isoformat())

    items = day_items(None, store.tasks.on_day(clock.today))
    assert [(item.kind, item.name, item.task.moved) for item in items] == [("task", "옮길 것", True), ("task", "남은 것", False)]
    assert task_counts(items) == (0, 1)
    assert kept.id in {item.task.id for item in items}


# --- 스키마 9 ---


def test_a_schema_8_file_gets_link_minutes_and_task_tables_and_keeps_its_counters(tmp_path) -> None:
    """8 → 9: 연결에 하루 분 칸이 생기고(기존 연결은 없음), 번호 표가 할 일까지 받게 다시 만들어지며 지금까지 준 번호는 그대로다."""
    path = tmp_path / "goals.db"
    raw = sqlite3.connect(path)
    raw.executescript(
        """
        CREATE TABLE goals (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
            daily_target_minutes INTEGER NOT NULL, weekdays INTEGER NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, start_date TEXT, end_date TEXT,
            remote_id TEXT, remote_revision INTEGER, sync_state TEXT NOT NULL DEFAULT 'ask', dirty INTEGER NOT NULL DEFAULT 0,
            revision INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE goal_targets (
            goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE, kind TEXT NOT NULL, name TEXT NOT NULL,
            name_key TEXT NOT NULL, PRIMARY KEY (goal_id, kind, name_key), UNIQUE (kind, name_key)
        );
        CREATE TABLE goal_day_links (day TEXT NOT NULL, goal_id INTEGER NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
            PRIMARY KEY (day, goal_id, kind, name));
        CREATE TABLE id_counters (
            name TEXT PRIMARY KEY CHECK (name IN ('goals', 'goal_alerts')),
            last_id INTEGER NOT NULL CHECK (typeof(last_id) = 'integer' AND last_id >= 0)
        );
        INSERT INTO goals (id, name, name_key, daily_target_minutes, weekdays, created_at, updated_at)
            VALUES (3, '공부', '공부', 60, 127, '2026-11-01T00:00:00+00:00', '2026-11-01T00:00:00+00:00');
        INSERT INTO goal_targets VALUES (3, 'process', 'Code.exe', 'code.exe');
        INSERT INTO goal_day_links VALUES ('2026-11-01', 3, 'process', 'Code.exe');
        INSERT INTO id_counters VALUES ('goals', 5);
        PRAGMA user_version = 8;
        """
    )
    raw.close()

    clock = Clock()
    with GoalStore(path, now=clock) as store:
        (goal,) = store.list_goals()
        assert goal.processes == ("Code.exe",) and goal.link_minutes == ()
        assert store.tasks.create(goal_id=goal.id, day=clock.today.isoformat(), title="첫 할 일").id == 1
        new_goal = _goal(store, name="새 목표", processes=[])
        assert new_goal.id == 6  # 지금까지 준 번호(5)는 다시 주지 않는다
    reopened = sqlite3.connect(path)
    assert reopened.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,) == (9,)
    assert reopened.execute("SELECT daily_minutes FROM goal_day_links WHERE day = '2026-11-01'").fetchone() == (None,)


# --- 할 일 저장의 계약(TaskDb) ---


class _BareTaskDb:
    """GoalStore 없이 TaskDb 계약만 갖춘 것 — 할 일 저장이 목표 저장소의 안쪽에 기대지 않는지 본다."""

    def __init__(self, path, today) -> None:
        self.conn = sqlite3.connect(path, isolation_level=None)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript("CREATE TABLE goals (id INTEGER PRIMARY KEY);" + task_store.SCHEMA)
        self._today, self._last = today, 0

    @contextmanager
    def write(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise

    def next_id(self, name):
        self._last += 1
        return self._last

    def timestamp(self):
        return "2026-12-01T00:00:00+00:00"

    def local_today(self):
        return self._today

    def require_goal(self, goal_id):
        raise GoalNotFoundError(goal_id)

    def goal_is_local_only(self, goal_id):
        return False

    def goal_on(self, goal_id, day):
        return None


def test_the_task_store_works_on_any_task_db(tmp_path, clock) -> None:
    db = _BareTaskDb(tmp_path / "bare.db", clock.today)
    tasks = TaskStore(db)
    task = tasks.create(goal_id=None, day=clock.today.isoformat(), title="계약만으로")
    moved = tasks.move(task.id, (clock.today + timedelta(days=1)).isoformat())
    assert [item.id for item in tasks.on_day(clock.today)] == [task.id] and tasks.get(task.id).moved_to == moved.id
    with pytest.raises(GoalNotFoundError):
        tasks.create(goal_id=1, day=clock.today.isoformat(), title="목표 없음")
    db.conn.close()
