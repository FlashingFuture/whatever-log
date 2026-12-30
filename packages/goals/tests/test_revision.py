"""이 PC 안의 판 번호(docs/goals.md "동시에 고치기"): 여러 창·탭이 같은 목표·알림 규칙을 고칠 때, 읽은 뒤에 바뀐 것을 낡은 값으로 덮지 않는다."""

import sqlite3
from datetime import UTC, datetime

import pytest

from goals import GoalStore, StaleRevisionError
from goals.store import SCHEMA_VERSION


@pytest.fixture
def store(tmp_path):
    with GoalStore(tmp_path / "goals.db", now=lambda: datetime(2026, 12, 1, tzinfo=UTC)) as opened:
        yield opened


def _fields(goal, **changes):
    fields = {
        "name": goal.name,
        "daily_target_minutes": goal.daily_target_minutes,
        "weekdays": sorted(goal.weekdays),
        "processes": list(goal.processes),
        "sites": [],
    }
    return fields | changes


def _new_goal(store):
    return store.create(name="공부", daily_target_minutes=60, weekdays=[0, 1, 2, 3, 4], processes=["Code.exe"])


def test_a_new_goal_starts_at_one_and_every_edit_raises_it(store) -> None:
    """판을 주지 않은 수정(이 PC 안의 에이전트·옛 호출)도 판을 올린다 — 안 올리면 그 수정 전에 읽은 창이 판이 같다고 보고 그 수정을 덮는다."""
    goal = _new_goal(store)
    assert goal.revision == 1

    edited = store.update(goal.id, **_fields(goal, name="코딩"), base_revision=1)
    assert edited.revision == 2
    assert store.update(goal.id, **_fields(edited, processes=[])).revision == 3  # 판을 주지 않는 쓰기(옛 호출부)도 판은 올린다


def test_an_edit_based_on_an_old_revision_is_refused_and_changes_nothing(store) -> None:
    """두 창이 판 1을 읽고, 한 창이 연결을 바꿔 판 2가 됐다. 다른 창이 판 1을 보고 이름만 바꿔 보내면 연결을 되돌리게 되므로 거절한다."""
    goal = _new_goal(store)
    store.update(goal.id, **_fields(goal, processes=["Code.exe", "notepad.exe"]), base_revision=1)

    with pytest.raises(StaleRevisionError):
        store.update(goal.id, **_fields(goal, name="코딩"), base_revision=1)

    after = store.get(goal.id)
    assert (after.name, after.processes, after.revision) == ("공부", ("Code.exe", "notepad.exe"), 2)


def test_changes_from_the_server_raise_the_revision_but_sync_bookkeeping_does_not(store) -> None:
    """동기화 에이전트가 서버의 값을 내려받으면 내용이 바뀌므로 판이 오른다. 서버와의 연결 칸만 바꾸는 것은 내용이 아니라 그대로다."""
    goal = _new_goal(store)
    store.sync.link_remote(goal.id, "remote-1", 1)
    assert store.get(goal.id).revision == 1

    assert store.sync.apply_remote(goal.id, name="공부2", daily_target_minutes=30, weekdays=[0], revision=2)
    assert store.get(goal.id).revision == 2


def test_alert_rules_have_their_own_revision(store) -> None:
    """알림 규칙도 목표와 따로 판을 가진다 — 오래된 폼의 저장이 다른 창에서 끈 규칙을 다시 켜지 못하게 한다."""
    goal = _new_goal(store)
    alert = store.alerts.create(goal.id, target_process=None, deadline="21:00", min_minutes=30, weekdays=[0, 1], enabled=True)
    assert alert.revision == 1
    rule = {"target_process": None, "deadline": "22:00", "min_minutes": 30, "weekdays": [0, 1]}

    assert store.alerts.update(alert.id, **rule, enabled=False, base_revision=1).revision == 2
    with pytest.raises(StaleRevisionError):
        store.alerts.update(alert.id, **rule, enabled=True, base_revision=1)  # 다른 창이 끈 것을 모르고 켜려 한다
    assert store.alerts.get(alert.id).enabled is False


def test_a_schema_7_file_gets_revision_one_for_every_goal_and_rule(tmp_path) -> None:
    """판 칸이 없던 파일(스키마 7)을 열면 칸을 더하고 기존 목표·규칙은 판 1에서 시작한다."""
    path = tmp_path / "goals.db"
    raw = sqlite3.connect(path)
    raw.executescript(
        """
        CREATE TABLE goals (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
            daily_target_minutes INTEGER NOT NULL, weekdays INTEGER NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, start_date TEXT, end_date TEXT,
            remote_id TEXT, remote_revision INTEGER, sync_state TEXT NOT NULL DEFAULT 'ask', dirty INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE goal_alerts (
            id INTEGER PRIMARY KEY, goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
            target_name TEXT, target_key TEXT, deadline TEXT NOT NULL, min_minutes INTEGER NOT NULL,
            weekdays INTEGER NOT NULL, enabled INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        INSERT INTO goals (id, name, name_key, daily_target_minutes, weekdays, created_at, updated_at)
            VALUES (1, '공부', '공부', 60, 31, '2026-11-01T00:00:00+00:00', '2026-11-01T00:00:00+00:00');
        INSERT INTO goal_alerts VALUES (1, 1, NULL, NULL, '21:00', 30, 31, 1, '2026-11-01T00:00:00+00:00', '2026-11-01T00:00:00+00:00');
        PRAGMA user_version = 7;
        """
    )
    raw.close()

    with GoalStore(path) as reopened:
        assert reopened.get(1).revision == 1
        assert reopened.alerts.get(1).revision == 1
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
