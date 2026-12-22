"""하루 보고서 API: 그날의 보고서(없으면 작성), 날의 상태(범위·00:05 전·목표 없음), 회고, 앱 전체의 알림 설정."""

import json
import threading
import urllib.error
import urllib.request
from datetime import UTC, date, datetime, timedelta
from http.server import ThreadingHTTPServer

import pytest
from goals import GoalStore
from recorder.sampling import TickSample
from recorder.storage import open_db, save_tick

from hub.__main__ import _Handler
from hub.report_service import period_response
from reports import PeriodGoal, PeriodReport

ORIGIN = "http://127.0.0.1:5173"
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
TODAY = date(2030, 1, 10)
YESTERDAY = TODAY - timedelta(days=1)


def _local(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute).astimezone()  # hub는 이 PC의 시간대 시각을 받는다


class _Clock:
    def __init__(self) -> None:
        self.now = _local(TODAY, 9)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def server(tmp_path, monkeypatch):
    """어제 Code.exe를 10분 쓴 recorder.db, 그 프로세스를 연결한 목표 하나(지난달에 만듦), 시각을 바꿀 수 있는 실제 서버."""
    db_path = tmp_path / "recorder.db"
    conn = open_db(db_path)
    start = _local(YESTERDAY, 20)
    for step in range(41):
        save_tick(
            conn,
            TickSample(
                sampled_at=(start + timedelta(seconds=15 * step)).astimezone(UTC),
                foreground_process="Code.exe",
                windowed_processes=frozenset({"Code.exe"}),
                seconds_since_last_input=0.0,
            ),
        )
    conn.close()
    goals_db = tmp_path / "goals.db"
    with GoalStore(goals_db, now=lambda: _local(date(2029, 12, 1), 12)) as store:
        goal = store.create(
            name="공부", daily_target_minutes=10, weekdays=ALL_DAYS, processes=["Code.exe"], known_processes=["Code.exe"]
        )
    clock = _Clock()
    monkeypatch.setattr(_Handler, "db_path", db_path)
    monkeypatch.setattr(_Handler, "goals_db_path", goals_db)
    monkeypatch.setattr(_Handler, "local_now", staticmethod(clock))
    http = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=http.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        yield {"url": f"http://127.0.0.1:{http.server_port}", "goals_db": goals_db, "goal_id": goal.id, "clock": clock, "tmp": tmp_path}
    finally:
        http.shutdown()


def _get(server, path: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(f"{server['url']}{path}", timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def _put(server, path: str, body: object, origin: str | None = ORIGIN) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if origin is not None:
        headers["Origin"] = origin
    request = urllib.request.Request(f"{server['url']}{path}", data=json.dumps(body).encode(), headers=headers, method="PUT")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def _report(server, day: date) -> dict:
    status, body = _get(server, f"/api/daily-reports/{day.isoformat()}")
    assert status == 200
    return body


# --- 보고서 ---


def test_opening_yesterday_writes_the_report(server) -> None:
    body = _report(server, YESTERDAY)

    assert body["status"] == "ready" and body["day"] == "2030-01-09"
    assert body["first_day"] == "2029-11-11" and body["last_day"] == "2030-01-09"  # 지난 60일 ~ 어제
    report = body["report"]
    assert report["reflection"] is None and report["notified_at"] is None
    (card,) = report["goals"]
    # 지표만 준다 — 글로 옮기는 것은 화면이 한다
    assert card == {
        "goal_id": card["goal_id"],
        "goal_name": "공부",
        "minutes": 10,
        "target_minutes": 10,
        "rate": 100,
        "streak": 1,
        "links": [{"name": "Code.exe", "minutes": 10}],
    }
    assert set(body) == {"day", "status", "first_day", "last_day", "report"}


def test_the_written_report_does_not_change(server) -> None:
    first = _report(server, YESTERDAY)["report"]
    with GoalStore(server["goals_db"]) as store:
        store.update(server["goal_id"], name="독서", daily_target_minutes=60, weekdays=ALL_DAYS, processes=["Code.exe"], known_processes=["Code.exe"])
    assert _report(server, YESTERDAY)["report"] == first


def test_a_day_before_the_goal_existed_has_no_report(server) -> None:
    assert _report(server, date(2029, 11, 20))["status"] == "none"


def test_yesterday_waits_until_five_past_midnight(server) -> None:
    server["clock"].now = _local(TODAY, 0, 4)
    body = _report(server, YESTERDAY)
    assert body["status"] == "not_ready" and body["report"] is None
    server["clock"].now = _local(TODAY, 0, 5)
    assert _report(server, YESTERDAY)["status"] == "ready"


@pytest.mark.parametrize("day", [TODAY, TODAY + timedelta(days=3), TODAY - timedelta(days=61)])
def test_days_outside_the_window_are_not_written(server, day) -> None:
    body = _report(server, day)
    assert body["status"] == "out_of_range" and body["report"] is None
    with GoalStore(server["goals_db"]) as store:
        assert store.daily_report(day) is None


def test_a_written_report_stays_visible_after_the_window_moves(server) -> None:
    _report(server, YESTERDAY)
    server["clock"].now = _local(TODAY + timedelta(days=90), 9)
    assert _report(server, YESTERDAY)["status"] == "ready"


@pytest.mark.parametrize("raw", ["2030-1-9", "2030-02-30", "yesterday", ""])
def test_a_bad_day_is_refused(server, raw) -> None:
    status, body = _get(server, f"/api/daily-reports/{raw}")
    assert status == 400 and body["error"]["code"] == "invalid_request"


def test_an_unreadable_recorder_db_is_unavailable_and_writes_nothing(server, monkeypatch) -> None:
    monkeypatch.setattr(_Handler, "db_path", server["tmp"] / "missing.db")
    status, _ = _get(server, f"/api/daily-reports/{YESTERDAY.isoformat()}")
    assert status == 503
    with GoalStore(server["goals_db"]) as store:
        assert store.daily_report(YESTERDAY) is None


# --- 회고 ---


def test_the_reflection_is_written_and_cleared(server) -> None:
    _report(server, YESTERDAY)
    path = f"/api/daily-reports/{YESTERDAY.isoformat()}/reflection"

    status, body = _put(server, path, {"reflection": "오후에 집중이 잘 됐다."})
    assert status == 200 and body["reflection"] == "오후에 집중이 잘 됐다." and body["reflection_updated_at"]
    assert _report(server, YESTERDAY)["report"]["reflection"] == "오후에 집중이 잘 됐다."

    status, body = _put(server, path, {"reflection": ""})
    assert status == 200 and body["reflection"] is None


def test_a_reflection_needs_a_report(server) -> None:
    status, body = _put(server, f"/api/daily-reports/{YESTERDAY.isoformat()}/reflection", {"reflection": "아직 없다"})
    assert status == 404


def test_a_too_long_reflection_is_refused_with_the_field(server) -> None:
    _report(server, YESTERDAY)
    status, body = _put(server, f"/api/daily-reports/{YESTERDAY.isoformat()}/reflection", {"reflection": "가" * 2001})
    assert status == 400 and body["error"]["fields"][0]["field"] == "reflection"


@pytest.mark.parametrize("body", [{}, {"reflection": "a", "extra": 1}, {"text": "a"}])
def test_the_reflection_body_has_exactly_one_field(server, body) -> None:
    _report(server, YESTERDAY)
    status, _ = _put(server, f"/api/daily-reports/{YESTERDAY.isoformat()}/reflection", body)
    assert status == 400


def test_writes_need_the_ui_origin(server) -> None:
    _report(server, YESTERDAY)
    status, _ = _put(server, f"/api/daily-reports/{YESTERDAY.isoformat()}/reflection", {"reflection": "x"}, origin="http://evil.example")
    assert status == 403
    status, _ = _put(server, "/api/daily-report/settings", {"enabled": False, "send_time": "09:00"}, origin=None)
    assert status == 403


# --- 알림 설정 ---


def _today_settings(server) -> dict:
    status, body = _get(server, "/api/daily-report/settings")
    assert status == 200
    return body


def test_the_settings_screen_gets_the_default_setting(server) -> None:
    assert _today_settings(server) == {"enabled": True, "send_time": "09:00", "updated_at": None, "is_default": True}


def test_the_setting_can_be_changed_to_any_time(server) -> None:
    status, body = _put(server, "/api/daily-report/settings", {"enabled": False, "send_time": "21:30"})
    assert status == 200 and body["enabled"] is False and body["send_time"] == "21:30" and body["is_default"] is False
    assert _today_settings(server)["send_time"] == "21:30"


@pytest.mark.parametrize(
    ("body", "field"),
    [({"enabled": "yes", "send_time": "09:00"}, "enabled"), ({"enabled": True, "send_time": "25:00"}, "send_time")],
)
def test_a_bad_setting_is_refused_with_the_field(server, body, field) -> None:
    status, answer = _put(server, "/api/daily-report/settings", body)
    assert status == 400 and [item["field"] for item in answer["error"]["fields"]] == [field]


def test_unknown_setting_fields_are_refused(server) -> None:
    status, _ = _put(server, "/api/daily-report/settings", {"enabled": True, "send_time": "09:00", "goal_id": 1})
    assert status == 400


# --- 구간(주·월) 보고서: /api/period-reports ---


def test_a_period_report_adds_up_the_days_and_writes_missing_ones(server) -> None:
    """지난 일주일(어제까지): 어제만 10분 — 없던 날은 지금 작성하고 합친다."""
    start = TODAY - timedelta(days=7)
    status, body = _get(server, f"/api/period-reports?start={start}&end={YESTERDAY}")

    assert status == 200
    assert (body["start"], body["end"], body["days"], body["counted_days"], body["waiting"]) == (
        start.isoformat(),
        YESTERDAY.isoformat(),
        7,
        7,
        False,
    )
    (goal,) = body["goals"]
    assert goal == {
        "goal_id": server["goal_id"],
        "goal_name": "공부",
        "minutes": 10,
        "target_minutes": 70,
        "rate": 14,
        "met_days": 1,
        "target_days": 7,
        "streak": 1,
        "links": [{"name": "Code.exe", "minutes": 10}],
    }
    with GoalStore(server["goals_db"]) as store:
        assert store.daily_report(start) is not None  # 작성해 남겼다


def test_the_current_period_stops_at_yesterday(server) -> None:
    """오늘이 든 구간은 어제까지만 센다(오늘 보고서는 내일 생긴다)."""
    status, body = _get(server, f"/api/period-reports?start={YESTERDAY}&end={TODAY + timedelta(days=3)}")

    assert status == 200
    assert (body["days"], body["counted_days"]) == (1, 1)


def test_a_period_with_no_finished_day_is_empty(server) -> None:
    status, body = _get(server, f"/api/period-reports?start={TODAY}&end={TODAY + timedelta(days=6)}")

    assert status == 200
    assert (body["days"], body["counted_days"], body["goals"]) == (0, 0, [])


@pytest.mark.parametrize(
    "query",
    [
        "",
        f"start={YESTERDAY}",
        f"start={YESTERDAY}&end={YESTERDAY - timedelta(days=1)}",  # 거꾸로
        f"start={YESTERDAY - timedelta(days=31)}&end={YESTERDAY}",  # 32일
        f"start=2030-02-30&end={YESTERDAY}",  # 없는 날
        f"start={YESTERDAY}&start={YESTERDAY}&end={YESTERDAY}",  # 두 번
    ],
)
def test_a_wrong_period_is_refused(server, query) -> None:
    status, body = _get(server, f"/api/period-reports?{query}")

    assert status == 400
    assert body["error"]["code"] == "invalid_request"


def test_the_period_rate_uses_only_the_days_with_a_target() -> None:
    """목표 없는 요일의 시간(이 PC 420분 중 120분)은 %에 넣지 않는다 — 140%가 아니라 100%."""
    goal = PeriodGoal(
        goal_id=1,
        goal_name="공부",
        minutes=420,
        target_minutes=300,
        target_day_minutes=300,
        met_days=5,
        target_days=5,
        streak=5,
        links=(),
    )
    report = PeriodReport(start=date(2026, 11, 2), end=date(2026, 11, 8), days=7, counted_days=7, waiting=False, goals=(goal,))

    (card,) = period_response(report)["goals"]

    assert (card["minutes"], card["rate"]) == (420, 100)
