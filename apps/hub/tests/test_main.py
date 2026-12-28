import json
import logging
import socket
import sqlite3
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

import pytest
from recorder.sampling import TickSample
from recorder.storage import open_db, save_process_paths, save_tick
from supervision.lock import acquire_lock

import hub.__main__ as hub_main
from common.exit_codes import EXIT_ALREADY_RUNNING
from hub.__main__ import _Handler, _lock_path_for_port, main
from hub.http_base import is_trusted_page
from hub.icons import IconStore

# fixture가 넣는 틱 시각. 두 틱이 15초 간격이라 chrome.exe가 active 15초가 된다.
_TICK_AT = datetime(2026, 10, 28, 3, 0, tzinfo=UTC)


def _usage_url(base: str, start: datetime, end: datetime) -> str:
    query = urllib.parse.urlencode({"start": start.isoformat(), "end": end.isoformat()})
    return f"{base}/api/usage?{query}"


@pytest.fixture
def running_server(tmp_path):
    """임시 DB를 가리키는 실제 HTTP 서버를 띄우고, 끝나면 정리한다."""
    db_path = tmp_path / "recorder.db"
    conn = open_db(db_path)
    for offset in (0, 15):
        save_tick(
            conn,
            TickSample(
                sampled_at=_TICK_AT + timedelta(seconds=offset),
                foreground_process="chrome.exe",
                windowed_processes=frozenset({"chrome.exe"}),
                seconds_since_last_input=0.0,
            ),
        )
    exe = tmp_path / "chrome.exe"
    exe.write_bytes(b"fake exe")
    save_process_paths(conn, {"chrome.exe": str(exe)})
    conn.close()

    _Handler.db_path = db_path
    # 실제 Win32 추출 대신 가짜 추출기를 써서 플랫폼과 무관하게 응답 규약만 본다.
    _Handler.icon_store = IconStore(tmp_path / "icons", lambda path: b"PNG-fake")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()


def test_usage_endpoint_reflects_allowed_localhost_origin(running_server) -> None:
    """apps/ui가 127.0.0.1의 다른 포트에서 fetch하므로, 그 origin은 허용해서
    돌려줘야 브라우저가 응답을 읽을 수 있다."""
    request = urllib.request.Request(
        _usage_url(running_server, _TICK_AT, _TICK_AT + timedelta(hours=1)),
        headers={"Origin": "http://127.0.0.1:5173"},
    )
    with urllib.request.urlopen(request, timeout=2) as response:
        assert response.headers["Access-Control-Allow-Origin"] == "http://127.0.0.1:5173"
        assert response.headers["Vary"] == "Origin"
        payload = json.loads(response.read())

    assert "start" in payload
    assert "end" in payload
    assert "by_process" in payload


def test_usage_endpoint_does_not_allow_arbitrary_origins(running_server) -> None:
    """사용 기록(개인 활동 정보)이 들어 있는 응답을, 사용자가 띄워둔 아무
    웹사이트나 fetch해서 읽어가면 안 된다 — 허용되지 않은 origin에는 CORS
    헤더를 안 보내서 브라우저가 읽기를 막게 해야 한다."""
    request = urllib.request.Request(
        _usage_url(running_server, _TICK_AT, _TICK_AT + timedelta(hours=1)),
        headers={"Origin": "http://evil.example"},
    )
    with urllib.request.urlopen(request, timeout=2) as response:
        assert "Access-Control-Allow-Origin" not in response.headers


def test_usage_endpoint_returns_503_when_db_is_missing(tmp_path) -> None:
    """DB 파일이 아직 없으면(recorder가 한 번도 안 돈 경우), 응답 없이 연결이
    끊기는 대신 503으로 알려야 한다."""
    _Handler.db_path = tmp_path / "missing.db"
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(
                _usage_url(
                    f"http://127.0.0.1:{server.server_port}",
                    _TICK_AT,
                    _TICK_AT + timedelta(hours=1),
                ),
                timeout=2,
            )
        assert exc_info.value.code == 503
        assert json.loads(exc_info.value.read())["error"]["code"] == "unavailable"
    finally:
        server.shutdown()


def test_usage_endpoint_accepts_offset_bounds(running_server) -> None:
    """apps/ui가 로컬 타임존 경계를 넘기므로, +09:00 같은 오프셋(퍼센트
    인코딩)을 받아도 같은 시각의 틱이 잡혀야 한다."""
    kst = timezone(timedelta(hours=9))
    start = (_TICK_AT - timedelta(minutes=1)).astimezone(kst)
    end = (_TICK_AT + timedelta(minutes=1)).astimezone(kst)

    with urllib.request.urlopen(_usage_url(running_server, start, end), timeout=2) as response:
        payload = json.loads(response.read())

    assert payload["by_process"][0]["process"] == "chrome.exe"
    assert payload["by_process"][0]["active_seconds"] == 15.0


def test_usage_endpoint_accepts_two_hour_dst_month(running_server) -> None:
    """시계가 2시간 되돌아가는 지역(Antarctica/Troll)의 10월은 31일 2시간이다."""
    start = _TICK_AT - timedelta(minutes=1)
    end = start + timedelta(days=31, hours=2)

    with urllib.request.urlopen(_usage_url(running_server, start, end), timeout=2) as response:
        assert response.status == 200


@pytest.mark.parametrize(
    "query",
    [
        "",  # start/end 둘 다 없음
        "start=2026-10-28T00:00:00Z",  # end 없음
        "start=yesterday&end=today",  # ISO 8601 아님
        "start=2026-10-28T00:00:00&end=2026-10-29T00:00:00",  # 타임존 없음
        "start=2026-10-29T00:00:00Z&end=2026-10-28T00:00:00Z",  # start >= end
        "start=2026-01-01T00:00:00Z&end=2026-03-01T00:00:00Z",  # 31일 초과
        # UTC로 바꾸면 표현 범위를 벗어나는 값(OverflowError)도 400이어야 한다.
        "start=0001-01-01T00:00:00%2B01:00&end=0001-01-02T00:00:00%2B01:00",
        # 인코딩 안 된 "+"는 공백으로 디코딩돼 ISO 8601이 깨진다.
        "start=2026-10-28T00:00:00+09:00&end=2026-10-29T00:00:00+09:00",
    ],
)
def test_usage_endpoint_rejects_invalid_bounds(running_server, query) -> None:
    """잘못된 start/end는 조용히 넘어가지 말고 400으로 알려야 한다."""
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(f"{running_server}/api/usage?{query}", timeout=2)

    assert exc_info.value.code == 400
    error = json.loads(exc_info.value.read())["error"]
    assert error["code"] == "invalid_request"
    assert error["message"]  # 이유가 비어 있으면 클라이언트가 보여줄 게 없다


def test_unknown_path_returns_404(running_server) -> None:
    """정의되지 않은 경로는 404로 응답해야 한다(서버가 그냥 멈추면 안 됨)."""
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(f"{running_server}/unknown", timeout=2)

    assert exc_info.value.code == 404
    assert json.loads(exc_info.value.read())["error"]["code"] == "not_found"


def test_a_known_path_with_another_method_returns_404(running_server) -> None:
    """경로 표는 메서드까지 맞아야 처리 함수로 넘긴다(읽기 전용 API에 PUT을 보내도 집계를 돌리지 않는다)."""
    request = urllib.request.Request(f"{running_server}/api/browsers", method="PUT")
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(request, timeout=2)

    assert exc_info.value.code == 404


def test_an_unexpected_error_in_a_handler_becomes_500_and_is_logged(running_server, monkeypatch, caplog) -> None:
    """처리 함수가 예상 못 한 예외를 내도 연결을 끊지 않고 500(api_error 형식)으로 답하고, 원인은 hub 로그에 남는다."""

    def broken(self) -> None:
        raise RuntimeError("처리 중 고장")

    monkeypatch.setattr(_Handler, "_get_browsers", broken)
    with caplog.at_level(logging.ERROR, logger="hub"), pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(f"{running_server}/api/browsers", timeout=2)

    assert exc_info.value.code == 500
    error = json.loads(exc_info.value.read())["error"]
    assert error["code"] == "internal"
    assert "고장" not in error["message"]  # 내부 사정은 응답이 아니라 로그에만
    assert any(record.exc_info and record.exc_info[0] is RuntimeError for record in caplog.records)


def test_an_error_after_the_response_started_does_not_send_a_second_response(running_server, monkeypatch) -> None:
    """응답을 보낸 뒤에 난 예외는 500을 덧붙이지 않는다(받은 응답이 깨지지 않는다)."""

    def answers_then_breaks(self) -> None:
        self._send_json(200, {"browsers": []})
        raise RuntimeError("응답 뒤 고장")

    monkeypatch.setattr(_Handler, "_get_browsers", answers_then_breaks)
    # urllib은 Content-Length만큼만 읽어 뒤에 덧붙은 응답을 보지 못한다 — 소켓에서 연결이 닫힐 때까지 받은 바이트를 모두 본다.
    port = urllib.parse.urlsplit(running_server).port
    with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
        connection.sendall(b"GET /api/browsers HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        received = b""
        while chunk := connection.recv(4096):
            received += chunk

    head, _, body = received.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.0 200")
    assert body == json.dumps({"browsers": []}).encode("utf-8")  # 뒤에 아무것도 붙지 않았다


def test_main_exits_with_already_running_code_when_lock_is_held(tmp_path, monkeypatch) -> None:
    """다른 hub가 이미 같은 포트의 lock을 잡고 있으면, 포트 바인딩을 시도하다가
    알기 어려운 에러로 죽는 대신 바로 EXIT_ALREADY_RUNNING으로 종료해야 한다."""
    port = 59123
    monkeypatch.setattr(sys, "argv", ["hub", "--port", str(port)])
    monkeypatch.setattr(hub_main, "DEFAULT_LOG_PATH", tmp_path / "hub.log")

    held_lock = acquire_lock(_lock_path_for_port(port))
    try:
        with pytest.raises(SystemExit) as exc_info:
            main()
    finally:
        held_lock.release()
        hub_main.logger.handlers.clear()

    assert exc_info.value.code == EXIT_ALREADY_RUNNING


def test_icon_endpoint_serves_png_with_cache_headers(running_server, ui_request) -> None:
    with urllib.request.urlopen(
        ui_request(f"{running_server}/api/icons/chrome.exe"), timeout=2
    ) as response:
        body = response.read()
        headers = response.headers

    assert body == b"PNG-fake"
    assert headers["Content-Type"] == "image/png"
    assert "max-age" in headers["Cache-Control"]
    assert headers["ETag"]


def test_icon_endpoint_returns_304_for_matching_etag(running_server, ui_request) -> None:
    url = f"{running_server}/api/icons/chrome.exe"
    with urllib.request.urlopen(ui_request(url), timeout=2) as response:
        etag = response.headers["ETag"]

    request = ui_request(url, **{"If-None-Match": etag})
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(request, timeout=2)

    assert exc_info.value.code == 304


def test_icon_endpoint_treats_a_pre_migration_database_as_no_icon(
    tmp_path, ui_request
) -> None:
    """exe_path 컬럼이 아직 없는 옛 DB는 503이 아니라 아이콘 없음(404)이어야 하고,
    recorder가 컬럼과 경로를 채우면 같은 서버에서 바로 아이콘(200)이 나와야 한다."""
    old_db = tmp_path / "old.db"
    conn = sqlite3.connect(old_db)
    conn.execute("CREATE TABLE processes (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)")
    conn.execute("INSERT INTO processes (name) VALUES ('chrome.exe')")
    conn.commit()
    conn.close()

    exe = tmp_path / "chrome.exe"
    exe.write_bytes(b"fake exe")

    _Handler.db_path = old_db
    _Handler.icon_store = IconStore(tmp_path / "icons", lambda path: b"PNG-fake")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/api/icons/chrome.exe"
    try:
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(ui_request(url), timeout=2)
        assert exc_info.value.code == 404

        # recorder가 새 코드로 떠서 컬럼을 추가하고 경로를 기록한 상황.
        conn = sqlite3.connect(old_db)
        conn.execute("ALTER TABLE processes ADD COLUMN exe_path TEXT")
        conn.execute("UPDATE processes SET exe_path = ? WHERE name = 'chrome.exe'", (str(exe),))
        conn.commit()
        conn.close()

        with urllib.request.urlopen(ui_request(url), timeout=2) as response:
            assert response.status == 200
            assert response.read() == b"PNG-fake"
    finally:
        server.shutdown()


@pytest.mark.parametrize("name", ["unknown.exe", "..%2F..%2Fwindows%2Fsystem32%2Fnotepad.exe"])
def test_icon_endpoint_404_for_unknown_process_and_never_opens_arbitrary_paths(
    running_server, ui_request, name
) -> None:
    """이름은 DB에 기록된 프로세스만 허용한다 — 경로처럼 생긴 값으로 파일을 읽을 수 없다."""
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(ui_request(f"{running_server}/api/icons/{name}"), timeout=2)

    assert exc_info.value.code == 404
    assert json.loads(exc_info.value.read())["error"]["code"] == "not_found"
    assert "max-age" in exc_info.value.headers["Cache-Control"]  # 없음도 잠시 캐시


def _process_url(base: str, name: str, edges: list[datetime]) -> str:
    query = urllib.parse.urlencode({"edges": ",".join(e.isoformat() for e in edges)})
    return f"{base}/api/processes/{urllib.parse.quote(name)}/usage?{query}"


def test_process_usage_endpoint_returns_one_row_per_bucket(running_server) -> None:
    edges = [_TICK_AT - timedelta(minutes=1), _TICK_AT + timedelta(minutes=1), _TICK_AT + timedelta(hours=1)]

    with urllib.request.urlopen(_process_url(running_server, "chrome.exe", edges), timeout=2) as response:
        payload = json.loads(response.read())

    assert payload["process"] == "chrome.exe"
    assert len(payload["buckets"]) == 2
    assert payload["buckets"][0]["active_seconds"] == 15.0
    assert payload["buckets"][1]["total_seconds"] == 0.0


def test_process_usage_endpoint_404_for_unknown_process(running_server) -> None:
    edges = [_TICK_AT, _TICK_AT + timedelta(hours=1)]

    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(_process_url(running_server, "nope.exe", edges), timeout=2)

    assert exc_info.value.code == 404
    assert json.loads(exc_info.value.read())["error"]["code"] == "not_found"


@pytest.mark.parametrize(
    "edges",
    [
        "",  # 없음
        "2026-10-28T00:00:00Z",  # 1개
        "2026-10-28T01:00:00Z,2026-10-28T00:00:00Z",  # 내림차순
        "2026-10-28T00:00:00,2026-10-28T01:00:00",  # 타임존 없음
        "yesterday,today",  # ISO 아님
        "2026-01-01T00:00:00Z,2026-03-01T00:00:00Z",  # 31일 초과
        ",".join(f"2026-10-28T{h:02d}:00:00Z" for h in range(24))
        + ",2026-10-29T00:00:00Z,2026-10-29T01:00:00Z,"
        + ",".join(f"2026-10-29T{h:02d}:00:00Z" for h in range(2, 12)),  # 칸 수 초과
    ],
)
def test_process_usage_endpoint_rejects_invalid_edges(running_server, edges) -> None:
    query = urllib.parse.urlencode({"edges": edges})

    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(f"{running_server}/api/processes/chrome.exe/usage?{query}", timeout=2)

    assert exc_info.value.code == 400
    assert json.loads(exc_info.value.read())["error"]["code"] == "invalid_request"


@pytest.mark.parametrize(
    ("referer", "trusted"),
    [
        ("http://127.0.0.1:8787/", True),
        ("http://localhost:5173/some/page?x=1", True),
        ("http://127.0.0.1/", True),
        ("", False),
        ("https://evil.example/", False),
        ("http://127.0.0.1.evil.example/", False),
        ("http://127.0.0.1@evil.example/", False),
        ("https://127.0.0.1:8787/", False),
        ("not a url", False),
    ],
)
def test_is_trusted_page_accepts_only_the_ui_origins(referer: str, trusted: bool) -> None:
    allowed = {"http://127.0.0.1:8787", "http://localhost:5173", "http://127.0.0.1"}
    assert is_trusted_page(referer, allowed) is trusted


def test_is_trusted_page_does_not_accept_other_local_ports_by_default() -> None:
    assert is_trusted_page("http://localhost:5173/") is True
    assert is_trusted_page("http://localhost:3000/") is False
    assert is_trusted_page("http://127.0.0.1:53412/") is False


@pytest.mark.parametrize("path", ["/api/icons/chrome.exe", "/api/icons/unknown.exe"])
@pytest.mark.parametrize("referer", [None, "https://evil.example/", "http://127.0.0.1@evil.example/"])
def test_icon_requests_from_other_pages_get_the_same_answer_whether_or_not_it_was_recorded(
    running_server, path, referer
) -> None:
    """다른 웹페이지가 <img>로 아이콘을 불러 보고 기록된 프로세스를 알아내지 못해야 한다 —
    기록된 것(chrome.exe)과 아닌 것(unknown.exe)이 똑같이 캐시되지 않는 404여야 한다."""
    headers = {"Referer": referer} if referer else {}
    request = urllib.request.Request(f"{running_server}{path}", headers=headers)

    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(request, timeout=2)

    assert exc_info.value.code == 404
    assert exc_info.value.headers["Cache-Control"] == "no-store"
    assert json.loads(exc_info.value.read())["error"]["code"] == "not_found"


def test_usage_endpoint_includes_the_range_summary(running_server) -> None:
    """화면의 "총 사용 시간"·"가장 많이 사용한 프로그램"이 서버가 계산한 요약을 그대로 쓴다."""
    start = _TICK_AT - timedelta(minutes=1)
    end = _TICK_AT + timedelta(minutes=1)

    with urllib.request.urlopen(_usage_url(running_server, start, end), timeout=2) as response:
        payload = json.loads(response.read())

    assert payload["summary"] == {
        "active_seconds": 15.0,
        "idle_seconds": 0.0,
        "top": {"process": "chrome.exe", "active_seconds": 15.0},
    }


def test_browsers_endpoint_lists_the_supported_browser_processes(running_server) -> None:
    from chromium.browsers import BROWSERS

    with urllib.request.urlopen(f"{running_server}/api/browsers", timeout=2) as response:
        payload = json.loads(response.read())

    assert payload == {"browsers": [browser.process_name for browser in BROWSERS]}
    assert "chrome.exe" in payload["browsers"] and "msedge.exe" in payload["browsers"]


def test_a_write_refused_before_its_body_is_read_still_gets_its_answer(running_server) -> None:
    """허용되지 않은 출처의 쓰기는 본문을 읽기 전에 403으로 거절한다. 본문이 소켓에 남은 채 닫으면 Windows가 연결을 강제로 끊어(RST)
    클라이언트가 403 대신 연결 오류를 볼 수 있다 — 응답 뒤에 남은 본문을 받아 버리고 닫는지 본다(큰 본문은 거의 늘 끊겼다)."""
    port = urllib.parse.urlsplit(running_server).port
    body = b"x" * 500_000
    for _ in range(3):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as connection:
            connection.sendall(
                b"POST /api/account/delete HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: http://evil.example\r\n"
                b"Content-Type: application/json\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n"
            )
            connection.sendall(body)
            received = b""
            while chunk := connection.recv(4096):
                received += chunk

        assert received.startswith(b"HTTP/1.0 403")


def test_every_route_answers_a_shape_from_hubapi() -> None:
    """경로 표의 줄마다 답하는 모양은 `hubapi.shapes`의 모양이거나 None(본문 없음·JSON 아님)이다 — 화면의 TS 선언이 그 모양에서 만들어진다."""
    from typing import is_typeddict

    from hubapi import shapes

    from hub.__main__ import _ROUTES

    known = {value for value in vars(shapes).values() if is_typeddict(value)}
    for route in _ROUTES:
        assert route.answers is None or route.answers in known, (route.method, route.path.pattern, route.answers)


def test_every_route_calls_handlers_the_handler_has() -> None:
    """경로 표의 줄마다, 그 줄이 부르는 처리 함수·설정이 영역들을 모은 핸들러에 있다(영역을 빠뜨리거나 이름을 틀리면 요청 때 500이 된다)."""
    import dis

    from hub.__main__ import _ROUTES, AREAS

    assert len(_ROUTES) == sum(len(area.__dict__["ROUTES"]) for area in AREAS)
    for route in _ROUTES:
        # 람다가 핸들러(첫 인자 h)에서 바로 꺼내는 이름들(h.<이름>)
        instructions = list(dis.get_instructions(route.handle))
        handler_name = route.handle.__code__.co_varnames[0]
        used = [
            after.argval
            for before, after in zip(instructions, instructions[1:])
            if before.opname.startswith("LOAD_FAST") and before.argval == handler_name and after.opname in ("LOAD_ATTR", "LOAD_METHOD")
        ]
        assert used, f"{route.method} {route.path.pattern}: 핸들러에서 꺼내는 것이 없다"
        missing = [name for name in used if not hasattr(_Handler, name)]
        assert missing == [], f"{route.method} {route.path.pattern}: 핸들러에 없는 {missing}"


def test_every_area_is_part_of_the_handler() -> None:
    """영역 목록(AREAS)의 클래스가 모두 핸들러의 부모다 — 경로 표와 처리 함수가 한 목록에서 나온다."""
    from hub.__main__ import AREAS

    assert _Handler.__bases__ == AREAS
