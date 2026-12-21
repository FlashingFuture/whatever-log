"""알림 API: 홈 "오늘의 알림"(/api/alerts/today — 오늘 적용되는 규칙의 상태)과 목표 설정의 규칙 전체(/api/alerts), 알림 에이전트가 돌고 있는지."""

import json
import os
import threading
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer

import pytest
from goals import GoalStore
from recorder.sampling import TickSample
from recorder.storage import open_db, save_tick

from hub.__main__ import _Handler

# 규칙의 만든 시각(실제 지금)보다 뒤의 날이어야 "마감 뒤에 만든 규칙"으로 빠지지 않는다. 2030-01-02는 수요일.
NOW = datetime(2030, 1, 2, 12, 30).astimezone()  # hub는 이 PC의 시간대 시각을 받는다(local_now)
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
# 같은 카드에 실리는 하루 보고서 알림 설정(한 번도 정하지 않은 기본값)
DEFAULT_REPORT = {"enabled": True, "send_time": "09:00", "updated_at": None, "is_default": True}


@pytest.fixture
def server(tmp_path, monkeypatch):
    """오늘 chrome.exe를 2분 쓴 recorder.db, 그 프로세스를 연결한 목표 하나, 시각이 NOW로 고정된 실제 서버."""
    db_path = tmp_path / "recorder.db"
    conn = open_db(db_path)
    start = NOW.replace(hour=12, minute=0).astimezone(UTC)  # recorder는 틱 시각을 UTC로 적는다
    for offset in range(0, 135, 15):  # 0~120초: 마지막 틱이 구간을 닫아 활성 120초
        save_tick(
            conn,
            TickSample(
                sampled_at=start + timedelta(seconds=offset),
                foreground_process="chrome.exe",
                windowed_processes=frozenset({"chrome.exe"}),
                seconds_since_last_input=0.0,
            ),
        )
    conn.close()
    goals_db = tmp_path / "goals.db"
    with GoalStore(goals_db) as store:
        goal = store.create(
            name="공부", daily_target_minutes=60, weekdays=ALL_DAYS, processes=["chrome.exe"], known_processes=["chrome.exe"]
        )
    monkeypatch.setattr(_Handler, "db_path", db_path)
    monkeypatch.setattr(_Handler, "goals_db_path", goals_db)
    monkeypatch.setattr(_Handler, "notifier_heartbeat", tmp_path / "notifier.heartbeat")
    monkeypatch.setattr(_Handler, "local_now", staticmethod(lambda: NOW))
    http = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=http.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        yield {"url": f"http://127.0.0.1:{http.server_port}", "goals_db": goals_db, "goal_id": goal.id, "tmp": tmp_path}
    finally:
        http.shutdown()


def _today(server) -> dict:
    with urllib.request.urlopen(f"{server['url']}/api/alerts/today", timeout=3) as response:
        assert response.status == 200
        return json.loads(response.read())


def _add_alert(server, **fields) -> int:
    spec = {"target_process": None, "deadline": "23:00", "min_minutes": 1, "weekdays": ALL_DAYS, "enabled": True, **fields}
    with GoalStore(server["goals_db"]) as store:
        return store.create_alert(server["goal_id"], **spec).id


def test_without_rules_the_list_is_empty(server) -> None:
    assert _today(server) == {"alerts": [], "goals_with_rules": [], "notifier_running": False, "daily_report": DEFAULT_REPORT}


def test_each_rule_gets_todays_state_in_deadline_order(server) -> None:
    met = _add_alert(server, deadline="23:00", min_minutes=1)  # 2분 썼다
    pending = _add_alert(server, deadline="23:00", min_minutes=5, target_process="chrome.exe")
    missed = _add_alert(server, deadline="12:00", min_minutes=5)
    _add_alert(server, enabled=False)  # 꺼진 규칙은 목록에 없다

    today = _today(server)
    alerts = today["alerts"]

    assert today["goals_with_rules"] == [server["goal_id"]]
    assert [(item["id"], item["state"], item["active_minutes"]) for item in alerts] == [
        (missed, "missed", 2),
        (met, "met", 2),
        (pending, "pending", 2),
    ]
    assert alerts[2] | {"id": 0} == {
        "id": 0,
        "goal_id": server["goal_id"],
        "goal_name": "공부",
        "target_process": "chrome.exe",
        "deadline": "23:00",
        "min_minutes": 5,
        "active_minutes": 2,
        "state": "pending",
        "notified": False,
    }


def test_a_rule_already_notified_today_says_so(server) -> None:
    alert_id = _add_alert(server, deadline="12:00", min_minutes=5)
    with GoalStore(server["goals_db"]) as store:
        store.mark_alert_fired(alert_id, NOW.date())

    [item] = _today(server)["alerts"]

    assert (item["state"], item["notified"]) == ("missed", True)


def test_the_notifier_is_running_only_while_its_heartbeat_is_fresh(server) -> None:
    beat = server["tmp"] / "notifier.heartbeat"
    beat.write_text("")
    assert _today(server)["notifier_running"] is True

    old = time.time() - 600
    os.utime(beat, (old, old))
    assert _today(server)["notifier_running"] is False


def test_a_goal_whose_rules_do_not_apply_today_still_counts_as_having_rules(server) -> None:
    """꺼졌거나 오늘이 적용 요일이 아닌 규칙만 있으면 목록은 비지만, 화면이 "알림이 없다"고 하지 않도록 그 목표를 알린다."""
    _add_alert(server, enabled=False)

    assert _today(server) == {"alerts": [], "goals_with_rules": [server["goal_id"]], "notifier_running": False, "daily_report": DEFAULT_REPORT}


def _all(server) -> dict:
    with urllib.request.urlopen(f"{server['url']}/api/alerts", timeout=3) as response:
        assert response.status == 200
        return json.loads(response.read())


def test_all_rules_lists_every_goals_rules_including_disabled_ones(server) -> None:
    """목표 설정 화면: 오늘 적용되지 않거나 꺼진 규칙도 모두, 만든 순서로."""
    with GoalStore(server["goals_db"]) as store:
        other = store.create(name="운동", daily_target_minutes=30, weekdays=ALL_DAYS, processes=[], known_processes=[])
    first = _add_alert(server, deadline="09:00", weekdays=[5])  # 2030-01-02(수)에는 적용되지 않는다
    off = _add_alert(server, enabled=False)
    with GoalStore(server["goals_db"]) as store:
        theirs = store.create_alert(
            other.id, target_process=None, deadline="20:00", min_minutes=10, weekdays=ALL_DAYS, enabled=True
        ).id

    body = _all(server)

    assert [(item["id"], item["goal_id"], item["enabled"]) for item in body["alerts"]] == [
        (first, server["goal_id"], True),
        (off, server["goal_id"], False),
        (theirs, other.id, True),
    ]
    assert body["alerts"][0]["weekdays"] == [5] and body["alerts"][0]["deadline"] == "09:00"
    assert body["notifier_running"] is False


def test_all_rules_say_whether_the_notifier_is_running(server) -> None:
    (server["tmp"] / "notifier.heartbeat").write_text("")

    assert _all(server) == {"alerts": [], "notifier_running": True}
