"""화면에서 바로 실행하기 API(/api/processes/launchable, /api/processes/<이름>/launch)와 연결한 사이트 열기(/api/sites/open)."""

import json
import pathlib
import sqlite3
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from http.server import ThreadingHTTPServer

import pytest
from unittest.mock import patch
from recorder.sampling import TickSample
from recorder.storage import open_db, save_process_paths, save_tick

from hub import process_launch
from hub.__main__ import _Handler

UI_ORIGIN = "http://127.0.0.1:5173"


@pytest.fixture
def server(tmp_path, monkeypatch):
    """경로가 기록된 프로세스들(있는 파일, 없는 파일, 임시 폴더·Windows 폴더의 파일, 파이썬 자신)과, 실행 요청을 기록만 하는 가짜 실행기를 가진 실제 서버."""
    apps = tmp_path / "Program Files"
    apps.mkdir()
    temp = tmp_path / "temp"
    temp.mkdir()
    windows = tmp_path / "Windows"
    windows.mkdir()
    (windows / "dwm.exe").write_bytes(b"exe")
    (apps / "Game.exe").write_bytes(b"exe")
    (temp / "Setup.exe").write_bytes(b"exe")
    (apps / "pythonw.exe").write_bytes(b"exe")
    # pytest의 임시 폴더는 시스템 임시 폴더 안에 있다 — 실행하지 않는 폴더(임시·Windows)를 이 시험만의 폴더로 바꾼다.
    monkeypatch.setattr(process_launch, "_blocked_dirs", lambda: [temp.resolve(), windows.resolve()])

    db_path = tmp_path / "recorder.db"
    conn = open_db(db_path)
    names = ["Game.exe", "Gone.exe", "Setup.exe", "pythonw.exe", "NoPath.exe", "dwm.exe"]
    save_tick(
        conn,
        TickSample(
            sampled_at=datetime(2026, 12, 4, 3, 0, tzinfo=UTC),
            foreground_process="Game.exe",
            windowed_processes=frozenset(names),
            seconds_since_last_input=0.0,
        ),
    )
    save_process_paths(
        conn,
        {
            "Game.exe": str(apps / "Game.exe"),
            "Gone.exe": str(apps / "Gone.exe"),  # 지워진 파일
            "Setup.exe": str(temp / "Setup.exe"),
            "pythonw.exe": str(apps / "pythonw.exe"),
            "dwm.exe": str(windows / "dwm.exe"),  # Windows 구성 요소
        },
    )
    conn.close()

    started: list[str] = []
    monkeypatch.setattr(_Handler, "db_path", db_path)
    monkeypatch.setattr(_Handler, "program_starter", staticmethod(started.append))
    http = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=http.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        yield {"url": f"http://127.0.0.1:{http.server_port}", "started": started, "game": str(apps / "Game.exe"), "db": db_path}
    finally:
        http.shutdown()


def _call(server, method, path, *, origin=UI_ORIGIN, body=None):
    headers = {"Origin": origin} if origin else {}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(f"{server['url']}{path}", method=method, headers=headers, data=data)
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            body = response.read()
            return response.status, (json.loads(body) if body else None)
    except urllib.error.HTTPError as error:
        body = error.read()
        return error.code, (json.loads(body) if body else None)


def test_only_programs_that_can_be_started_are_listed(server) -> None:
    """지워진 파일, 경로를 모르는 것, 임시 폴더·Windows 폴더의 파일, whatever.log가 쓰는 파이썬은 목록에 없다."""
    assert _call(server, "GET", "/api/processes/launchable") == (200, {"processes": ["Game.exe"], "hidden": []})


def test_launching_starts_the_recorded_path(server) -> None:
    status, _ = _call(server, "POST", "/api/processes/Game.exe/launch")

    assert status == 204
    assert server["started"] == [server["game"]]


@pytest.mark.parametrize("name", ["Gone.exe", "Setup.exe", "pythonw.exe", "NoPath.exe", "Unknown.exe", "dwm.exe"])
def test_what_cannot_be_started_is_not_found_and_nothing_starts(server, name) -> None:
    status, payload = _call(server, "POST", f"/api/processes/{name}/launch")

    assert status == 404
    assert payload["error"]["code"] == "not_found"
    assert server["started"] == []


def test_a_page_that_is_not_the_ui_cannot_start_programs(server) -> None:
    """다른 웹페이지(또는 Origin 없는 요청)가 이 PC의 프로그램을 띄우지 못한다."""
    assert _call(server, "POST", "/api/processes/Game.exe/launch", origin="http://evil.example")[0] == 403
    assert _call(server, "POST", "/api/processes/Game.exe/launch", origin=None)[0] == 403
    assert server["started"] == []


def test_a_failed_start_is_reported(server, monkeypatch) -> None:
    def fail(path: str) -> None:
        raise OSError("no association")

    monkeypatch.setattr(_Handler, "program_starter", staticmethod(fail))

    status, payload = _call(server, "POST", "/api/processes/Game.exe/launch")

    assert status == 503
    assert payload["error"]["message"] == "프로그램을 실행하지 못했습니다."


def test_an_old_database_without_paths_has_nothing_to_start(server) -> None:
    conn = sqlite3.connect(server["db"])
    conn.execute("ALTER TABLE processes DROP COLUMN exe_path")
    conn.commit()
    conn.close()

    assert _call(server, "GET", "/api/processes/launchable") == (200, {"processes": [], "hidden": []})
    assert _call(server, "POST", "/api/processes/Game.exe/launch")[0] == 404


def test_the_real_blocked_folders_include_windows_and_store_apps(monkeypatch) -> None:
    """실제 규칙: 시스템 임시 폴더, Windows 폴더, 스토어 앱 폴더 아래는 실행하지 않는다."""
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    monkeypatch.setenv("ProgramFiles", r"C:\Program Files")
    folders = {str(path).casefold() for path in process_launch._blocked_dirs()}

    assert r"c:\windows" in folders
    assert r"c:\program files\windowsapps" in folders


# --- 실행 목록에서 숨기기 ---


def _visibility(server, name, body, **kwargs):
    return _call(server, "POST", f"/api/processes/{name}/launch-visibility", body=body, **kwargs)


def test_a_hidden_program_leaves_the_list_and_can_be_shown_again(server) -> None:
    assert _visibility(server, "Game.exe", {"hidden": True})[0] == 204
    assert _call(server, "GET", "/api/processes/launchable")[1] == {"processes": [], "hidden": ["Game.exe"]}

    assert _visibility(server, "game.EXE", {"hidden": False})[0] == 204  # 이름의 대소문자는 가리지 않는다
    assert _call(server, "GET", "/api/processes/launchable")[1] == {"processes": ["Game.exe"], "hidden": []}


def test_hiding_only_hides_the_button_and_the_program_can_still_be_started(server) -> None:
    """숨김은 화면의 선택이다 — 실행 규칙은 그대로라 요청이 오면 띄운다(단추가 없어 보통은 오지 않는다)."""
    _visibility(server, "Game.exe", {"hidden": True})

    assert _call(server, "POST", "/api/processes/Game.exe/launch")[0] == 204
    assert server["started"] == [server["game"]]


def test_the_hidden_list_survives_a_restart(server, tmp_path) -> None:
    _visibility(server, "Game.exe", {"hidden": True})

    stored = json.loads((tmp_path / "hub-data" / "launch-hidden.json").read_text(encoding="utf-8"))
    assert stored == {"hidden": ["game.exe"]}


@pytest.mark.parametrize("body", [{}, {"hidden": "yes"}, {"hidden": True, "extra": 1}])
def test_a_visibility_change_needs_exactly_one_boolean(server, body) -> None:
    assert _visibility(server, "Game.exe", body)[0] == 400


def test_a_visibility_change_needs_a_proper_name_and_the_ui_origin(server) -> None:
    assert _visibility(server, urllib.parse.quote("not a program"), {"hidden": True})[0] == 400
    assert _visibility(server, "Game.exe", {"hidden": True}, origin="http://evil.example")[0] == 403
    assert _call(server, "GET", "/api/processes/launchable")[1]["hidden"] == []


def test_a_broken_settings_file_counts_as_nothing_hidden(server, tmp_path) -> None:
    (tmp_path / "hub-data" / "launch-hidden.json").write_text("{not json", encoding="utf-8")

    assert _call(server, "GET", "/api/processes/launchable")[1] == {"processes": ["Game.exe"], "hidden": []}


def test_a_deeply_nested_settings_file_also_counts_as_nothing_hidden(server, tmp_path) -> None:
    (tmp_path / "hub-data" / "launch-hidden.json").write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")

    assert _call(server, "GET", "/api/processes/launchable")[1] == {"processes": ["Game.exe"], "hidden": []}
    assert _visibility(server, "Game.exe", {"hidden": True})[0] == 204  # 깨진 파일은 새로 쓴다


def test_a_settings_file_that_cannot_be_read_fails_the_change_instead_of_pretending(server) -> None:
    """읽지 못한 것을 "숨긴 것 없음"으로 보면, 숨김 해제가 저장 없이 204가 되고 나중에 다시 숨겨진 채로 보인다 — 503으로 알린다."""
    _visibility(server, "Game.exe", {"hidden": True})

    def unreadable(self, *args, **kwargs):
        raise PermissionError("locked")

    # 픽스처의 monkeypatch(임시 DB·설정 파일 경로)는 그대로 두고 이 요청 동안만 읽기를 막는다.
    with patch.object(pathlib.Path, "read_text", unreadable):
        status, _ = _visibility(server, "Game.exe", {"hidden": False})

    assert status == 503
    assert _call(server, "GET", "/api/processes/launchable")[1]["hidden"] == ["Game.exe"]


# 목표에 연결한 사이트를 그 브라우저로 열기(/api/sites/open)


@pytest.fixture
def sites(server, tmp_path, monkeypatch):
    """Game.exe를 브라우저 삼아 docs.python.org를 연결한 목표와, 연 주소를 기록만 하는 가짜 여는 함수."""
    from goals import GoalStore

    with GoalStore(_Handler.goals_db_path) as store:
        store.create(
            name="공부",
            daily_target_minutes=60,
            weekdays=[0, 1, 2, 3, 4, 5, 6],
            processes=[],
            sites=[{"browser": "Game.exe", "domain": "docs.python.org"}],
        )
    opened: list[tuple[str, str]] = []
    monkeypatch.setattr(_Handler, "site_starter", staticmethod(lambda exe, url: opened.append((exe, url))))
    return {**server, "opened": opened}


def test_a_connected_site_opens_in_its_recorded_browser(sites) -> None:
    status, _ = _call(sites, "POST", "/api/sites/open", body={"browser": "Game.exe", "domain": "docs.python.org"})

    assert status == 204
    assert sites["opened"] == [(sites["game"], "https://docs.python.org/")]


@pytest.mark.parametrize(
    "body",
    [
        {"browser": "Game.exe", "domain": "evil.example"},  # 연결하지 않은 사이트
        {"browser": "Gone.exe", "domain": "docs.python.org"},  # 연결하지 않은 브라우저
    ],
)
def test_only_connected_sites_open(sites, body) -> None:
    status, payload = _call(sites, "POST", "/api/sites/open", body=body)

    assert status == 404
    assert payload["error"]["code"] == "not_found"
    assert sites["opened"] == []


@pytest.mark.parametrize(
    "body",
    [
        {"browser": "Game.exe"},
        {"browser": "Game.exe", "domain": "docs.python.org", "url": "https://evil.example"},
        {"browser": "Game.exe", "domain": "docs.python.org/path"},
        {"browser": "Game.exe", "domain": "Docs.Python.org"},
        {"browser": "", "domain": "docs.python.org"},
    ],
)
def test_anything_but_a_browser_and_a_recorded_domain_is_rejected(sites, body) -> None:
    status, payload = _call(sites, "POST", "/api/sites/open", body=body)

    assert status == 400
    assert payload["error"]["code"] == "invalid_request"
    assert sites["opened"] == []


def test_a_browser_that_cannot_be_started_does_not_open(sites) -> None:
    """연결은 있어도 브라우저 exe가 지워졌으면 열지 않는다."""
    pathlib.Path(sites["game"]).unlink()

    status, _ = _call(sites, "POST", "/api/sites/open", body={"browser": "Game.exe", "domain": "docs.python.org"})

    assert status == 404
    assert sites["opened"] == []


def test_a_page_that_is_not_the_ui_cannot_open_sites(sites) -> None:
    body = {"browser": "Game.exe", "domain": "docs.python.org"}
    assert _call(sites, "POST", "/api/sites/open", origin="http://evil.example", body=body)[0] == 403
    assert _call(sites, "POST", "/api/sites/open", origin=None, body=body)[0] == 403
    assert sites["opened"] == []


def test_a_failed_open_is_reported(sites, monkeypatch) -> None:
    def fail(exe: str, url: str) -> None:
        raise OSError("gone")

    monkeypatch.setattr(_Handler, "site_starter", staticmethod(fail))

    status, payload = _call(sites, "POST", "/api/sites/open", body={"browser": "Game.exe", "domain": "docs.python.org"})

    assert status == 503
    assert payload["error"]["message"] == "사이트를 열지 못했습니다."


def test_the_site_url_always_starts_with_https() -> None:
    """브라우저가 주소를 명령줄 옵션으로 읽지 않게 늘 https://로 시작한다."""
    assert process_launch.site_url("-x.example") == "https://-x.example/"


@pytest.mark.parametrize(
    ("domain", "url"),
    [
        ("docs.python.org", "https://docs.python.org/"),
        ("localhost:3000", "https://localhost:3000/"),  # 포트가 붙은 호스트는 그대로
        ("127.0.0.1", "https://127.0.0.1/"),
        ("::1", "https://[::1]/"),  # IPv6는 대괄호로
        ("fe80::1", "https://[fe80::1]/"),
    ],
)
def test_the_site_url_is_a_valid_address(domain, url) -> None:
    assert process_launch.site_url(domain) == url
