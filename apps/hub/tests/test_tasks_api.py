"""목표 할 일 API: 그날 줄 목록(/api/tasks, /api/goals/<id>/tasks), 할 일 쓰기, 연결 줄의 손 체크, 목표의 연결별 하루 분."""

import json
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer

import pytest
from goals import GoalStore
from recorder.sampling import TickSample
from recorder.storage import open_db, save_tick

from hub.__main__ import _Handler
from hub.request_checks import BadRequest
from hub.tasks_service import link_check_fields, task_change, task_create_fields

UI_ORIGIN = "http://127.0.0.1:5173"
# 2030-01-02는 수요일(2). hub와 저장소가 같은 시계(local_now)를 쓴다.
NOW = datetime(2030, 1, 2, 15, 0).astimezone()
TODAY = NOW.date().isoformat()
TOMORROW = (NOW.date() + timedelta(days=1)).isoformat()
YESTERDAY = (NOW.date() - timedelta(days=1)).isoformat()
SITE = "chrome.exe/docs.python.org"


def _ticks(conn, start: datetime, process: str, seconds: int, site: str | None = None) -> None:
    """start부터 seconds초 동안 활성(마지막 틱이 구간을 닫는다)."""
    for offset in range(0, seconds + 15, 15):
        save_tick(
            conn,
            TickSample(
                sampled_at=(start + timedelta(seconds=offset)).astimezone(UTC),
                foreground_process=process,
                windowed_processes=frozenset({process}),
                seconds_since_last_input=0.0,
                foreground_site=site,
            ),
        )


@pytest.fixture
def server(tmp_path, monkeypatch):
    """오늘 Code.exe 2분·chrome.exe에서 docs.python.org 1분을 쓴 recorder.db, 둘을 연결한 목표 "공부"(Code.exe에 하루 1분),
    수요일에 쉬는 목표 "운동", 시각이 NOW로 고정된 실제 서버."""
    db_path = tmp_path / "recorder.db"
    conn = open_db(db_path)
    _ticks(conn, NOW.replace(hour=10), "Code.exe", 120)
    _ticks(conn, NOW.replace(hour=11), "chrome.exe", 60, site="docs.python.org")
    conn.close()
    goals_db = tmp_path / "goals.db"
    with GoalStore(goals_db, now=lambda: NOW) as store:
        study = store.create(
            name="공부",
            daily_target_minutes=60,
            weekdays=[0, 1, 2, 3, 4, 5, 6],
            processes=["Code.exe"],
            sites=[{"browser": "chrome.exe", "domain": "docs.python.org"}],
            known_processes=["Code.exe"],
            known_sites={("chrome.exe", "docs.python.org")},
            known_browsers={"chrome.exe"},
            link_minutes=[{"kind": "process", "name": "Code.exe", "minutes": 1}],
        )
        rest = store.create(name="운동", daily_target_minutes=30, weekdays=[0], processes=[], known_processes=[])
    monkeypatch.setattr(_Handler, "db_path", db_path)
    monkeypatch.setattr(_Handler, "goals_db_path", goals_db)
    monkeypatch.setattr(_Handler, "local_now", staticmethod(lambda: NOW))
    http = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=http.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        yield {"url": f"http://127.0.0.1:{http.server_port}", "study": study.id, "rest": rest.id, "tmp": tmp_path}
    finally:
        http.shutdown()


def _call(server, method, path, body=None, *, origin=UI_ORIGIN):
    """(상태, JSON 또는 None)."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Origin": origin} if origin else {}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(f"{server['url']}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            payload = response.read()
            return response.status, (json.loads(payload) if payload else None)
    except urllib.error.HTTPError as error:
        payload = error.read()
        return error.code, (json.loads(payload) if payload else None)


def _create(server, title, *, goal="study", day=TODAY) -> dict:
    status, task = _call(server, "POST", "/api/tasks", {"goal_id": None if goal is None else server[goal], "day": day, "title": title})
    assert status == 201, task
    return task


def _goal_day(server, goal="study", day=TODAY) -> dict:
    status, payload = _call(server, "GET", f"/api/goals/{server[goal]}/tasks?day={day}")
    assert status == 200, payload
    return payload


def _lines(payload) -> list[tuple]:
    return [(item["kind"], item["name"], item["done"], item["done_reason"]) for item in payload["items"]]


# --- 그날 줄 목록 ---


def test_a_goals_day_has_link_lines_with_todays_time_then_its_tasks(server) -> None:
    _create(server, "3장 연습문제")

    payload = _goal_day(server)

    assert payload["day"] == TODAY and payload["goal_id"] == server["study"] and payload["applied"] is True
    assert _lines(payload) == [
        ("process", "Code.exe", True, "auto"),  # 하루 1분을 정했고 2분 썼다
        ("site", SITE, False, None),  # 하루 분이 없어 손으로 체크한다
        ("task", "3장 연습문제", False, None),
    ]
    code, site, task = payload["items"]
    assert (code["active_seconds"], code["daily_minutes"], code["task"]) == (120.0, 1, None)
    assert (site["active_seconds"], site["daily_minutes"]) == (60.0, None)
    assert task["active_seconds"] is None and task["task"]["title"] == "3장 연습문제"
    assert (payload["done"], payload["total"]) == (1, 3)


def test_the_day_list_shows_applied_goals_or_goals_with_tasks_and_always_other(server) -> None:
    status, payload = _call(server, "GET", f"/api/tasks?day={TODAY}")
    assert status == 200
    # "운동"은 수요일에 쉬고 할 일도 없어 빠진다
    assert [goal["goal_id"] for goal in payload["goals"]] == [server["study"]]
    assert payload["other"] == {"goal_id": None, "applied": False, "items": [], "done": 0, "total": 0}

    _create(server, "스트레칭", goal="rest")
    _create(server, "장보기", goal=None)
    _, payload = _call(server, "GET", f"/api/tasks?day={TODAY}")

    rest = payload["goals"][1]
    assert (rest["goal_id"], rest["applied"], _lines(rest)) == (server["rest"], False, [("task", "스트레칭", False, None)])
    assert _lines(payload["other"]) == [("task", "장보기", False, None)]
    assert payload["other"]["items"][0]["task"]["goal_id"] is None


def test_a_future_day_does_not_read_the_records(server, monkeypatch) -> None:
    monkeypatch.setattr(_Handler, "db_path", server["tmp"] / "missing" / "recorder.db")
    _create(server, "내일 할 일", day=TOMORROW)

    payload = _goal_day(server, day=TOMORROW)

    assert _lines(payload)[:2] == [("process", "Code.exe", False, None), ("site", SITE, False, None)]
    assert payload["items"][0]["active_seconds"] == 0.0
    assert _call(server, "GET", f"/api/goals/{server['study']}/tasks?day={TODAY}")[0] == 503  # 오늘은 기록을 읽어야 한다


@pytest.mark.parametrize(
    "query",
    ["", "?day=", "?day=2030-1-2", "?day=2030-02-30", f"?day={TODAY}&day={TODAY}", f"?day={TODAY}&day=", f"?day={TODAY}&x=1", f"?day={TODAY}&x="],
)
def test_the_day_must_be_one_valid_date(server, query) -> None:
    assert _call(server, "GET", f"/api/tasks{query}")[0] == 400
    assert _call(server, "GET", f"/api/goals/{server['study']}/tasks{query}")[0] == 400


def test_far_days_answer_without_a_server_error(server) -> None:
    status, payload = _call(server, "GET", "/api/tasks?day=9999-12-31")  # 다음 날을 셀 수 없는 날
    assert status == 200 and payload["day"] == "9999-12-31"
    assert _call(server, "GET", f"/api/goals/{server['study']}/tasks?day=9999-12-31")[0] == 200
    assert _call(server, "GET", f"/api/goals/{server['study']}/tasks?day=0001-01-01")[0] in (200, 400)  # 시간대로 못 바꾸는 날은 400


def test_a_deleted_goals_links_on_a_recorded_day_are_not_measured(server, monkeypatch) -> None:
    with GoalStore(server["tmp"] / "goals.db", now=lambda: NOW + timedelta(days=1)) as store:
        store.delete(server["study"])  # 내일 지웠다 — 오늘의 기록(스냅샷)에는 남는다
    _call(server, "POST", "/api/tasks", {"goal_id": None, "day": TODAY, "title": "장보기"})
    monkeypatch.setattr(_Handler, "db_path", server["tmp"] / "missing" / "recorder.db")

    status, payload = _call(server, "GET", f"/api/tasks?day={TODAY}")

    assert status == 200 and payload["goals"] == []
    assert [item["name"] for item in payload["other"]["items"]] == ["장보기"]


def test_an_unknown_goal_has_no_day_list(server) -> None:
    status, payload = _call(server, "GET", f"/api/goals/999/tasks?day={TODAY}")
    assert status == 404 and payload["error"]["code"] == "not_found"


# --- 할 일 쓰기 ---


def test_create_checks_its_fields_and_answers_400_with_field_errors(server) -> None:
    status, payload = _call(server, "POST", "/api/tasks", {"goal_id": server["study"], "day": YESTERDAY, "title": " "})
    assert status == 400
    assert {item["field"] for item in payload["error"]["fields"]} == {"title", "day"}
    assert _call(server, "POST", "/api/tasks", {"goal_id": server["study"], "day": TODAY})[0] == 400
    assert _call(server, "POST", "/api/tasks", {"goal_id": 999, "day": TODAY, "title": "a"})[0] == 404


def test_writes_need_the_ui_origin(server) -> None:
    task = _create(server, "a")
    assert _call(server, "POST", "/api/tasks", {"goal_id": None, "day": TODAY, "title": "b"}, origin=None)[0] == 403
    assert _call(server, "PATCH", f"/api/tasks/{task['id']}", {"done": True}, origin="https://evil.example")[0] == 403
    assert _call(server, "DELETE", f"/api/tasks/{task['id']}", origin=None)[0] == 403
    assert _goal_day(server)["items"][2]["task"]["done"] is False


def test_patch_checks_renames_and_links_a_task(server) -> None:
    task = _create(server, "장보기", goal=None)

    status, done = _call(server, "PATCH", f"/api/tasks/{task['id']}", {"done": True})
    assert status == 200 and done["done"] is True and done["done_at"] is not None and done["revision"] == task["revision"]

    status, renamed = _call(server, "PATCH", f"/api/tasks/{task['id']}", {"title": "책 사기", "base_revision": task["revision"]})
    assert status == 200 and renamed["title"] == "책 사기" and renamed["revision"] == task["revision"] + 1

    status, linked = _call(server, "PATCH", f"/api/tasks/{task['id']}", {"goal_id": server["study"]})
    assert status == 200 and (linked["id"], linked["goal_id"]) == (task["id"], server["study"])
    assert _lines(_goal_day(server))[-1] == ("task", "책 사기", True, "manual")


def test_a_rename_from_an_old_read_is_a_conflict(server) -> None:
    task = _create(server, "a")
    _call(server, "PATCH", f"/api/tasks/{task['id']}", {"title": "b", "base_revision": task["revision"]})

    status, payload = _call(server, "PATCH", f"/api/tasks/{task['id']}", {"title": "c", "base_revision": task["revision"]})

    assert status == 409 and payload["error"]["code"] == "conflict"
    assert _goal_day(server)["items"][2]["name"] == "b"


@pytest.mark.parametrize(
    "body",
    [{}, {"done": "yes"}, {"title": "a"}, {"title": "a", "base_revision": 0}, {"done": True, "goal_id": 1}, {"goal_id": None}],
)
def test_patch_takes_exactly_one_kind_of_change(server, body) -> None:
    task = _create(server, "a")
    assert _call(server, "PATCH", f"/api/tasks/{task['id']}", body)[0] == 400


def test_writes_to_an_unknown_task_are_404(server) -> None:
    assert _call(server, "PATCH", "/api/tasks/999", {"done": True})[0] == 404
    assert _call(server, "POST", "/api/tasks/999/move", {"day": TOMORROW})[0] == 404
    assert _call(server, "DELETE", "/api/tasks/999")[0] == 404


def test_move_answers_the_new_task_and_leaves_the_old_line_moved(server) -> None:
    task = _create(server, "a")

    status, moved = _call(server, "POST", f"/api/tasks/{task['id']}/move", {"day": TOMORROW})

    assert status == 201 and moved["day"] == TOMORROW and moved["id"] != task["id"] and moved["title"] == "a"
    today = _goal_day(server)
    old = today["items"][2]["task"]
    assert old["moved_to_day"] == TOMORROW
    assert (today["done"], today["total"]) == (1, 2)  # 옮긴 줄은 세지 않는다
    assert _goal_day(server, day=TOMORROW)["items"][2]["task"]["id"] == moved["id"]
    # 옮긴 줄은 다시 옮기거나 체크하지 않는다
    assert _call(server, "POST", f"/api/tasks/{task['id']}/move", {"day": TOMORROW})[0] == 400
    assert _call(server, "PATCH", f"/api/tasks/{task['id']}", {"done": True})[0] == 400
    assert _call(server, "POST", f"/api/tasks/{moved['id']}/move", {"day": TOMORROW, "x": 1})[0] == 400


def test_delete_removes_the_task(server) -> None:
    task = _create(server, "a")

    assert _call(server, "DELETE", f"/api/tasks/{task['id']}") == (204, None)
    assert [item["kind"] for item in _goal_day(server)["items"]] == ["process", "site"]
    assert _call(server, "DELETE", f"/api/tasks/{task['id']}")[0] == 404


# --- 연결 줄의 손 체크 ---


def test_a_link_line_without_minutes_is_checked_by_hand(server) -> None:
    check = {"day": TODAY, "kind": "site", "name": SITE, "checked": True}

    assert _call(server, "PUT", f"/api/goals/{server['study']}/link-checks", check) == (204, None)
    assert _lines(_goal_day(server))[1] == ("site", SITE, True, "manual")

    assert _call(server, "PUT", f"/api/goals/{server['study']}/link-checks", {**check, "checked": False}) == (204, None)
    assert _lines(_goal_day(server))[1] == ("site", SITE, False, None)


def test_link_checks_refuse_what_the_day_does_not_allow(server) -> None:
    path = f"/api/goals/{server['study']}/link-checks"
    auto = {"day": TODAY, "kind": "process", "name": "Code.exe", "checked": True}
    status, payload = _call(server, "PUT", path, auto)
    assert status == 400 and payload["error"]["fields"][0]["code"] == "auto"
    assert _call(server, "PUT", path, {**auto, "name": "notepad.exe"})[0] == 400
    assert _call(server, "PUT", path, {**auto, "checked": "yes"})[0] == 400
    assert _call(server, "PUT", "/api/goals/999/link-checks", auto)[0] == 404


# --- 목표의 연결별 하루 분 ---


def test_goal_updates_set_or_keep_the_link_minutes(server) -> None:
    _, listed = _call(server, "GET", "/api/goals")
    study = next(goal for goal in listed["goals"] if goal["id"] == server["study"])
    assert study["link_minutes"] == [{"kind": "process", "name": "Code.exe", "minutes": 1}]
    body = {
        key: study[key] for key in ("name", "daily_target_minutes", "weekdays", "processes", "sites", "start_date", "end_date")
    }

    status, kept = _call(server, "PUT", f"/api/goals/{server['study']}", {**body, "base_revision": study["revision"]})
    assert status == 200 and kept["link_minutes"] == study["link_minutes"]  # 보내지 않으면 그대로

    minutes = [{"kind": "site", "name": SITE, "minutes": 30}]
    status, changed = _call(
        server, "PUT", f"/api/goals/{server['study']}", {**body, "link_minutes": minutes, "base_revision": kept["revision"]}
    )
    assert status == 200 and changed["link_minutes"] == minutes
    # 목표 수정은 실제 시계로 오늘을 정하므로 시험의 오늘(고정 시계)에는 남긴 설정이 있다 — 아직 남기지 않은 날은 지금 설정을 따른다
    assert [item["daily_minutes"] for item in _goal_day(server, day=TOMORROW)["items"][:2]] == [None, 30]

    status, payload = _call(
        server, "PUT", f"/api/goals/{server['study']}", {**body, "link_minutes": None, "base_revision": changed["revision"]}
    )
    assert status == 400 and payload["error"]["code"] == "invalid_request"  # null은 "그대로 둠"이 아니다 — 칸을 빼야 한다

    wrong = [{"kind": "process", "name": "notepad.exe", "minutes": 5}]
    status, payload = _call(
        server, "PUT", f"/api/goals/{server['study']}", {**body, "link_minutes": wrong, "base_revision": changed["revision"]}
    )
    assert status == 400 and payload["error"]["fields"][0]["code"] == "not_linked"


# --- 본문 해석(소켓 없이) ---


def test_create_fields_need_exactly_three_fields_and_a_goal_number_or_null() -> None:
    assert task_create_fields({"goal_id": None, "day": TODAY, "title": "a"}) == {"goal_id": None, "day": TODAY, "title": "a"}
    too_big = 2**63
    for body in (
        {"goal_id": True, "day": TODAY, "title": "a"},
        {"goal_id": "1", "day": TODAY, "title": "a"},
        {"goal_id": too_big, "day": TODAY, "title": "a"},
        {"day": TODAY, "title": "a"},
    ):
        with pytest.raises(BadRequest):
            task_create_fields(body)


def test_change_and_link_check_bodies_are_read_strictly() -> None:
    assert callable(task_change({"done": False}))
    with pytest.raises(BadRequest):
        task_change({"done": 1})
    with pytest.raises(BadRequest):
        task_change({"goal_id": 2**63})
    with pytest.raises(BadRequest):
        link_check_fields({"day": TODAY, "kind": "site", "name": SITE, "checked": 1})
