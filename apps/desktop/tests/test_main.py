import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import MagicMock, patch

import pytest
from common.ports import HUB_SERVER_NAME

from desktop.__main__ import (
    DEV_SERVER_URL,
    _dev_server_is_up,
    window_url,
)
from desktop.hub_check import HUB_READY, NO_ANSWER, OTHER_PROGRAM, probe_hub, wait_for_hub


@pytest.fixture(autouse=True)
def _isolated_window_files(tmp_path, monkeypatch):
    """창 lock·통로 파일·로그를 임시 폴더로 돌린다 — 이 PC에 앱 창이 떠 있으면 main()이 실제 창에 화면을 넘기고 끝나 버린다."""
    import desktop.__main__ as main_module

    monkeypatch.setattr(main_module, "DEFAULT_LOCK_PATH", tmp_path / "desktop.lock")
    monkeypatch.setattr(main_module, "DEFAULT_PORT_FILE", tmp_path / "desktop.port")
    monkeypatch.setattr(main_module, "DEFAULT_LOG_PATH", tmp_path / "desktop.log")
    yield
    main_module.logger.handlers.clear()


def _answering_server(server_name: str) -> HTTPServer:
    """GET에 그 Server 헤더로 답하는 작은 서버(임시 포트). hub인 척하거나 다른 프로그램인 척한다."""

    class _Handler(BaseHTTPRequestHandler):
        server_version = server_name
        sys_version = ""

        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# --- 창이 여는 주소와 hub 확인 ---


def test_window_opens_the_hub_address_marked_as_the_app_window() -> None:
    """창은 hub가 내는 화면을 연다 — 브라우저 탭과 같은 주소에 `?window=app`만 붙여 화면이 앱 창인 것을 안다."""
    assert window_url(False, "#/goal/3") == "http://127.0.0.1:8787/?window=app#/goal/3"
    assert window_url(True, "#/") == f"{DEV_SERVER_URL}/?window=app#/"


@pytest.mark.parametrize(("server_name", "expected"), [(HUB_SERVER_NAME, HUB_READY), ("SomethingElse/1.0", OTHER_PROGRAM)])
def test_probe_tells_the_hub_from_another_program(server_name, expected) -> None:
    server = _answering_server(server_name)
    try:
        assert probe_hub(server.server_address[1]) == expected
    finally:
        server.shutdown()
        server.server_close()


def test_probe_decides_by_the_header_without_waiting_for_the_body() -> None:
    """다른 프로그램이 헤더 뒤 본문을 늦게 보내도 "답이 없다"(다시 기다림)가 아니라 "다른 프로그램"이다."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    release = threading.Event()

    def stall() -> None:
        connection, _ = listener.accept()
        connection.recv(4096)
        connection.sendall(b"HTTP/1.1 200 OK\r\nServer: Other\r\nContent-Length: 10\r\n\r\n")
        release.wait(5)  # 본문은 보내지 않고 붙잡아 둔다
        connection.close()

    threading.Thread(target=stall, daemon=True).start()
    try:
        assert probe_hub(listener.getsockname()[1], timeout=0.3) == OTHER_PROGRAM
    finally:
        release.set()
        listener.close()


def test_probe_reports_no_answer_when_nothing_listens() -> None:
    # 65535는 실제로 열려 있을 가능성이 거의 없는 포트라 연결이 계속 거부된다.
    assert probe_hub(65535, timeout=0.3) == NO_ANSWER


def test_wait_for_hub_keeps_asking_until_the_hub_answers() -> None:
    """launcher가 막 켠 hub는 몇 초 뒤에 뜬다 — 그동안 다시 묻는다."""
    answers = iter([NO_ANSWER, NO_ANSWER, HUB_READY])
    assert wait_for_hub(1, timeout=5.0, probe=lambda port: next(answers)) == HUB_READY


def test_wait_for_hub_stops_at_once_when_another_program_answers() -> None:
    """다른 프로그램이 포트를 쓰고 있으면 기다려도 hub가 그 포트를 쓰지 못한다 — 바로 알린다."""
    probe = MagicMock(return_value=OTHER_PROGRAM)
    assert wait_for_hub(1, timeout=5.0, probe=probe) == OTHER_PROGRAM
    probe.assert_called_once()


def test_wait_for_hub_gives_up_after_the_timeout() -> None:
    assert wait_for_hub(1, timeout=0.05, probe=lambda port: NO_ANSWER) == NO_ANSWER


def test_dev_server_is_up_detects_a_listening_port(monkeypatch) -> None:
    """Vite dev server가 떠 있으면(포트가 열려 있으면) True를 돌려줘야 한다."""
    import desktop.__main__ as main_module

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    threading.Thread(target=server.accept, daemon=True).start()

    try:
        monkeypatch.setattr(main_module, "DEV_SERVER_URL", f"http://127.0.0.1:{port}")
        assert _dev_server_is_up(timeout=1.0) is True
    finally:
        server.close()


def test_dev_server_is_up_returns_false_when_nothing_is_listening(monkeypatch) -> None:
    """Vite dev server를 안 띄워놓고 --dev로 실행하면, webview가 연결 거부로
    빈 화면만 보여주기 전에 미리 알아챌 수 있어야 한다."""
    import desktop.__main__ as main_module

    # 65535는 실제로 열려 있을 가능성이 거의 없는 포트라 연결이 계속 거부된다.
    monkeypatch.setattr(main_module, "DEV_SERVER_URL", "http://127.0.0.1:65535")
    assert _dev_server_is_up(timeout=0.3) is False


def test_main_exits_without_opening_the_app_when_dev_server_is_down(monkeypatch) -> None:
    """--dev인데 Vite dev server가 안 떠 있으면, 화면 창을 열기 전에 바로 종료해서 안내 메시지가 보이게 해야 한다."""
    import desktop.__main__ as main_module

    monkeypatch.setattr(sys, "argv", ["desktop", "--dev"])
    monkeypatch.setattr(main_module, "DEV_SERVER_URL", "http://127.0.0.1:65535")
    probe = MagicMock()
    monkeypatch.setattr(main_module, "probe_hub", probe)

    with patch("desktop.__main__.webview") as mock_webview, pytest.raises(SystemExit) as exc_info:
        main_module.main()

    assert exc_info.value.code == 1
    probe.assert_not_called()
    assert "html" in mock_webview.create_window.call_args.kwargs


def test_dev_server_missing_message_is_shown_in_window_without_console(monkeypatch) -> None:
    """pythonw.exe로 띄우면 sys.stderr가 None이라 콘솔 안내가 어디에도 안
    보인다 — 창 안에도 같은 안내를 띄워야 창 없이 조용히 종료되지 않는다."""
    import desktop.__main__ as main_module

    monkeypatch.setattr(sys, "argv", ["desktop", "--dev"])
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(main_module, "DEV_SERVER_URL", "http://127.0.0.1:65535")

    with patch("desktop.__main__.webview") as mock_webview, pytest.raises(SystemExit):
        main_module.main()

    page = mock_webview.create_window.call_args.kwargs["html"]
    assert "pnpm run dev" in page
    mock_webview.start.assert_called_once()


def _hub_answers(monkeypatch, answer: str) -> None:
    import desktop.__main__ as main_module

    monkeypatch.setattr(main_module, "probe_hub", lambda port: answer)
    monkeypatch.setattr(main_module, "_HUB_READY_TIMEOUT_SECONDS", 0.05)


def _run_main(argv: list[str]) -> MagicMock:
    """webview를 가짜로 바꿔 main()을 돌리고 그 가짜를 돌려준다."""
    import desktop.__main__ as main_module

    sys.argv = argv
    with patch("desktop.__main__.webview") as mock_webview:
        main_module.main()
    return mock_webview


def test_main_opens_the_hub_screen_when_the_hub_answers(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", sys.argv)
    _hub_answers(monkeypatch, HUB_READY)

    mock_webview = _run_main(["desktop", "--route", "#/goal/3"])

    mock_webview.create_window.assert_called_once_with("whatever.log", "http://127.0.0.1:8787/?window=app#/goal/3")
    assert mock_webview.start.call_args.kwargs == {"debug": False}


def test_main_enables_devtools_in_dev_mode(monkeypatch) -> None:
    """--dev일 때는 DevTools를 켜야 한다 — pythonw.exe의 콘솔 없는 환경에서
    브라우저 개발자 도구 없이는 디버깅할 방법이 없다."""
    import desktop.__main__ as main_module

    monkeypatch.setattr(sys, "argv", sys.argv)
    monkeypatch.setattr(main_module, "_dev_server_is_up", lambda timeout: True)
    _hub_answers(monkeypatch, HUB_READY)
    shown_handlers: list = []

    class _Event:
        def __iadd__(self, handler):
            shown_handlers.append(handler)
            return self

    with patch("desktop.__main__.webview") as mock_webview:
        mock_webview.create_window.return_value.events.shown = _Event()
        sys.argv = ["desktop", "--dev"]
        main_module.main()

    mock_webview.start.assert_called_once()
    assert mock_webview.start.call_args.kwargs == {"debug": True}
    # 아이콘은 창이 실제로 보일 때(shown 이벤트) 붙인다 — 시간을 정해 두고 기다리지 않는다
    assert len(shown_handlers) == 1


def test_main_explains_in_the_window_when_the_hub_does_not_answer(monkeypatch) -> None:
    """hub가 끝내 답하지 않으면 창을 아예 안 띄우지 않고(콘솔이 없어 아무것도 못 본다) 까닭과 '다시 시도'를 창 안에 보인다."""
    monkeypatch.setattr(sys, "argv", sys.argv)
    _hub_answers(monkeypatch, NO_ANSWER)

    mock_webview = _run_main(["desktop"])

    page = mock_webview.create_window.call_args.kwargs["html"]
    assert "화면 서버(hub)가 아직 답하지 않아요" in page
    assert 'href="http://127.0.0.1:8787/?window=app#/"' in page
    mock_webview.start.assert_called_once()


def test_main_says_which_port_is_taken_when_another_program_answers(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", sys.argv)
    _hub_answers(monkeypatch, OTHER_PROGRAM)

    mock_webview = _run_main(["desktop"])

    page = mock_webview.create_window.call_args.kwargs["html"]
    assert "127.0.0.1:8787을 다른 프로그램이 쓰고 있어요" in page
    assert "다시 시도" not in page  # 그 프로그램이 비키기 전에는 다시 해도 같다


# --- 메모리: hub 모듈을 불러오지 않고, WebView2의 GPU 프로세스를 끈다 ---


def test_desktop_does_not_import_the_hub() -> None:
    """창 프로세스가 hub 모듈(집계·목표·로그인 어댑터가 딸려 온다)을 불러오면 그만큼 메모리를 더 잡는다 — 포트·이름은 common에 있다."""
    import subprocess
    import sys

    code = "import sys, desktop.__main__ as m; assert not any(n == 'hub' or n.startswith('hub.') for n in sys.modules), 'hub를 불러왔다'; assert m.HUB_PORT == 8787"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


def test_webview2_gets_the_gpu_free_arguments_unless_the_user_already_chose(monkeypatch) -> None:
    import desktop.__main__ as main_module

    monkeypatch.delenv(main_module.WEBVIEW2_ARGUMENTS_ENV, raising=False)
    main_module.configure_webview2()
    assert main_module.os.environ[main_module.WEBVIEW2_ARGUMENTS_ENV] == "--disable-gpu"

    monkeypatch.setenv(main_module.WEBVIEW2_ARGUMENTS_ENV, "--user-choice")
    main_module.configure_webview2()
    assert main_module.os.environ[main_module.WEBVIEW2_ARGUMENTS_ENV] == "--user-choice"  # 사용자가 정한 값은 덮어쓰지 않는다


def test_the_dev_server_error_window_also_gets_the_webview2_arguments(monkeypatch) -> None:
    """Vite dev server가 꺼져 있으면 안내 창을 띄우고 끝난다 — 그 창도 WebView2라서, 이 경로에서도 인자가 먼저 들어가 있어야 한다."""
    import desktop.__main__ as main_module

    seen = {}
    monkeypatch.delenv(main_module.WEBVIEW2_ARGUMENTS_ENV, raising=False)
    monkeypatch.setattr(sys, "argv", ["desktop", "--dev"])
    monkeypatch.setattr(main_module, "_dev_server_is_up", lambda timeout: False)

    def create_window(*args, **kwargs):
        seen["env"] = main_module.os.environ.get(main_module.WEBVIEW2_ARGUMENTS_ENV)
        return MagicMock()

    with patch("desktop.__main__.webview") as mock_webview:
        mock_webview.create_window.side_effect = create_window
        with pytest.raises(SystemExit) as stopped:
            main_module.main()

    assert stopped.value.code == 1 and seen["env"] == "--disable-gpu"


def test_main_configures_webview2_before_any_window_exists(monkeypatch) -> None:
    """WebView2 환경은 첫 창을 만들 때 정해진다 — 그 전에 인자가 들어가 있어야 효과가 있다."""
    import desktop.__main__ as main_module

    seen = {}
    monkeypatch.delenv(main_module.WEBVIEW2_ARGUMENTS_ENV, raising=False)
    monkeypatch.setattr(sys, "argv", ["desktop"])
    _hub_answers(monkeypatch, HUB_READY)
    with patch("desktop.__main__.webview") as mock_webview:

        def create_window(*args, **kwargs):
            seen["env"] = main_module.os.environ.get(main_module.WEBVIEW2_ARGUMENTS_ENV)  # 창을 만드는 순간에 이미 들어가 있어야 한다
            return MagicMock()

        mock_webview.create_window.side_effect = create_window
        main_module.main()

    assert seen["env"] == "--disable-gpu"


# --- 창은 하나만 ---


def test_a_second_window_hands_its_route_to_the_first_and_stops(tmp_path, monkeypatch) -> None:
    """이미 창이 있으면(lock이 잡혀 있으면) 창을 만들지 않고 첫 창에 화면을 넘긴 뒤 끝난다."""
    import desktop.__main__ as main_module
    from supervision.lock import acquire_lock

    monkeypatch.setattr(sys, "argv", ["desktop", "--route", "#/goal/7"])
    probe = MagicMock()
    monkeypatch.setattr(main_module, "probe_hub", probe)
    handed = MagicMock(return_value=True)
    monkeypatch.setattr(main_module, "send_to_running_window", handed)

    first = acquire_lock(tmp_path / "desktop.lock")
    try:
        with patch("desktop.__main__.webview") as mock_webview:
            main_module.main()
    finally:
        first.release()

    handed.assert_called_once_with(tmp_path / "desktop.port", "#/goal/7")
    mock_webview.create_window.assert_not_called()
    probe.assert_not_called()


@pytest.mark.parametrize("route", ["#/goal/abc", "javascript:alert(1)", "#/process/x.exe", ""])
def test_only_home_and_goal_routes_are_accepted(monkeypatch, route) -> None:
    import desktop.__main__ as main_module

    monkeypatch.setattr(sys, "argv", ["desktop", "--route", route])
    with pytest.raises(SystemExit) as exit_info:
        main_module.main()
    assert exit_info.value.code == 2


def test_a_second_launch_opens_its_own_window_when_the_first_was_closing(tmp_path, monkeypatch) -> None:
    """넘기지 못했는데 그사이 첫 창이 닫혀 lock이 풀렸다면, 이 실행이 창을 연다(요청이 사라지지 않게)."""
    import desktop.__main__ as main_module
    from supervision.lock import acquire_lock

    monkeypatch.setattr(main_module, "DEFAULT_LOCK_PATH", tmp_path / "desktop.lock")
    monkeypatch.setattr(main_module, "DEFAULT_PORT_FILE", tmp_path / "desktop.port")
    first = acquire_lock(tmp_path / "desktop.lock")

    def first_window_closes(port_file, route):
        first.release()
        return False

    monkeypatch.setattr(main_module, "send_to_running_window", first_window_closes)
    lock = main_module._take_window_lock("#/goal/4")
    try:
        assert lock is not None
    finally:
        if lock is not None:
            lock.release()


# --- 넘겨받은 화면 보이기 ---


def _app_window(monkeypatch, *, showing_message: bool, hub_answer: str = HUB_READY):
    """창이 안내(html로 연 페이지 — WebView2에서는 about:blank)나 hub의 화면을 보이는 중인 앱 창."""
    import desktop.__main__ as main_module

    monkeypatch.setattr(main_module, "bring_to_front", lambda title: True)
    monkeypatch.setattr(main_module, "probe_hub", lambda port: hub_answer)
    window = MagicMock()
    window.get_current_url.return_value = "about:blank" if showing_message else "http://127.0.0.1:8787/?window=app#/"
    return main_module.AppWindow(window, use_dev_server=False)


def test_a_handed_route_only_changes_the_hash_of_the_hub_screen(monkeypatch) -> None:
    app = _app_window(monkeypatch, showing_message=False)
    app.show_route("#/goal/4")

    app.window.evaluate_js.assert_called_once_with('location.hash = "#/goal/4"')
    app.window.load_url.assert_not_called()


def test_a_handed_route_opens_the_hub_screen_in_place_of_the_message_once_the_hub_answers(monkeypatch) -> None:
    """안내(hub를 못 열었음)를 보이는 창은 해시만 바꿔서는 화면이 열리지 않는다 — hub가 이제 답하면 그 화면 주소를 통째로 연다."""
    app = _app_window(monkeypatch, showing_message=True)
    app.show_route("#/goal/4")

    app.window.load_url.assert_called_once_with("http://127.0.0.1:8787/?window=app#/goal/4")


def test_the_message_stays_while_the_hub_still_does_not_answer(monkeypatch) -> None:
    app = _app_window(monkeypatch, showing_message=True, hub_answer=NO_ANSWER)
    app.show_route("#/goal/4")

    app.window.load_url.assert_not_called()
    app.window.evaluate_js.assert_not_called()


def test_a_window_recovered_by_the_retry_link_only_changes_the_hash(monkeypatch) -> None:
    """안내의 '다시 시도'(창 안의 링크)로 화면을 연 창은 이제 화면을 보이는 중이다 — 넘긴 화면은 해시만 바꾸고,
    그때 hub 확인이 잠깐 실패해도 넘긴 화면을 버리지 않는다."""
    app = _app_window(monkeypatch, showing_message=True, hub_answer=NO_ANSWER)
    app.window.get_current_url.return_value = "http://127.0.0.1:8787/?window=app#/goal/1"
    app.show_route("#/goal/4")

    app.window.evaluate_js.assert_called_once_with('location.hash = "#/goal/4"')
    app.window.load_url.assert_not_called()
