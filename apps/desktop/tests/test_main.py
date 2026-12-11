import socket
import sys
import threading
import urllib.error
import urllib.request
from unittest.mock import MagicMock, patch

import pytest
from common.exit_codes import EXIT_ALREADY_RUNNING, EXIT_ARGUMENT_ERROR

from desktop.__main__ import (
    DEV_SERVER_URL,
    _classify_hub_exit,
    _dev_server_is_up,
    _resolve_url,
    _wait_for_hub_port,
)


@pytest.fixture(autouse=True)
def _isolated_window_lock(tmp_path, monkeypatch) -> None:
    """창 lock·통로 파일을 임시 폴더로 돌린다 — 이 PC에 앱 창이 떠 있으면 main()이 실제 창에 화면을 넘기고 끝나 버린다."""
    import desktop.__main__ as main_module

    monkeypatch.setattr(main_module, "DEFAULT_LOCK_PATH", tmp_path / "desktop.lock")
    monkeypatch.setattr(main_module, "DEFAULT_PORT_FILE", tmp_path / "desktop.port")


def test_dev_flag_returns_dev_server_url() -> None:
    """--dev를 주면 빌드 결과 존재 여부와 무관하게 Vite dev server를 가리켜야 한다."""
    assert _resolve_url(use_dev_server=True) == DEV_SERVER_URL


def test_missing_build_raises_a_clear_error(monkeypatch) -> None:
    """빌드를 안 한 채로 띄우면, webview가 빈 화면을 보여주는 대신 바로 에러로
    "pnpm run build를 먼저 하라"고 알려줘야 한다."""
    import desktop.__main__ as main_module

    monkeypatch.setattr(main_module, "_UI_DIST_INDEX", main_module._UI_DIST_INDEX.parent / "missing.html")

    with pytest.raises(FileNotFoundError):
        _resolve_url(use_dev_server=False)


def test_build_is_served_over_http_not_file(tmp_path, monkeypatch) -> None:
    """file://로 직접 열면 Chromium 계열에서 ES 모듈 스크립트가 fetch()의 file://
    차단으로 안 돌 수 있다 — 빌드 결과는 로컬 HTTP로 띄워서 열어야 한다."""
    import desktop.__main__ as main_module

    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<h1>ok</h1>", encoding="utf-8")

    monkeypatch.setattr(main_module, "_UI_DIST_DIR", dist_dir)
    monkeypatch.setattr(main_module, "_UI_DIST_INDEX", dist_dir / "index.html")

    url = _resolve_url(use_dev_server=False)

    assert url.startswith("http://127.0.0.1:")
    with urllib.request.urlopen(url, timeout=2) as response:
        assert "ok" in response.read().decode("utf-8")


def test_build_is_served_without_stderr(tmp_path, monkeypatch) -> None:
    """콘솔 없이 뜬 창(번들의 whatever-log.exe)은 sys.stderr가 None이다 — 그래도 화면 파일을 내줘야 한다.

    1.0.0-beta.3에서 기본 핸들러가 요청 로그를 None인 stderr에 쓰다 예외가 나, 창이 ERR_EMPTY_RESPONSE만 보였다.
    없는 파일(404) 요청처럼 오류 로그를 남기는 경로도 연결을 끊지 않고 응답해야 한다.
    """
    from desktop.__main__ import _serve_dist

    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<h1>ok</h1>", encoding="utf-8")
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "stdout", None)

    url = _serve_dist(dist_dir)

    with urllib.request.urlopen(url, timeout=2) as response:
        assert response.status == 200
        assert "ok" in response.read().decode("utf-8")
    with pytest.raises(urllib.error.HTTPError) as missing:
        urllib.request.urlopen(url + "missing.js?v=1", timeout=2)
    assert missing.value.code == 404


def test_missing_file_is_logged_with_its_path(tmp_path, caplog) -> None:
    """콘솔 없는 창에서는 hub-supervisor.log가 유일한 단서다 — 404가 나면 어느 화면 파일이 없는지(쿼리 제외) 남겨야 한다."""
    from desktop.__main__ import _serve_dist

    url = _serve_dist(tmp_path)

    with caplog.at_level("WARNING", logger="desktop.hub_supervisor"):
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(url + "assets/missing.js?v=1", timeout=2)

    assert any("'/assets/missing.js'" in message and "v=1" not in message for message in caplog.messages)


def test_wait_for_hub_port_returns_once_port_is_listening() -> None:
    """포트가 열리면(hub가 준비되면) 바로 리턴해야 한다."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    threading.Thread(target=server.accept, daemon=True).start()

    try:
        _wait_for_hub_port(port, timeout=2.0)
    finally:
        server.close()


def test_wait_for_hub_port_times_out_when_port_never_opens() -> None:
    """포트가 안 열리는 상태가 계속되면(hub가 계속 크래시하는 경우 등)
    타임아웃으로 알려야 한다 — 왜 못 떴는지는 supervise()가 로그에 남긴다."""
    # 65535는 실제로 열려 있을 가능성이 거의 없는 포트라 연결이 계속 거부된다.
    with pytest.raises(TimeoutError):
        _wait_for_hub_port(port=65535, timeout=0.3)


@pytest.mark.parametrize(
    ("exit_code", "expected_fragment"),
    [
        (0, "정상 종료"),
        (EXIT_ARGUMENT_ERROR, "인자가 잘못되었습니다"),
        (EXIT_ALREADY_RUNNING, "이미 실행 중"),
    ],
)
def test_classify_hub_exit_recognizes_known_codes(exit_code, expected_fragment) -> None:
    """알고 있는 종료 코드는 재시작하지 않을 사유를 돌려줘야 한다."""
    reason = _classify_hub_exit(exit_code)
    assert reason is not None
    assert expected_fragment in reason


def test_classify_hub_exit_treats_unknown_codes_as_crashes() -> None:
    """모르는 종료 코드는 크래시로 보고 None을 돌려줘서 supervise()가
    재시도하게 해야 한다."""
    assert _classify_hub_exit(1) is None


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


def test_main_exits_without_launching_hub_when_dev_server_is_down(monkeypatch) -> None:
    """--dev인데 Vite dev server가 안 떠 있으면, hub/webview를 띄우기 전에
    바로 종료해서 안내 메시지가 보이게 해야 한다."""
    import desktop.__main__ as main_module

    monkeypatch.setattr(sys, "argv", ["desktop", "--dev"])
    monkeypatch.setattr(main_module, "DEV_SERVER_URL", "http://127.0.0.1:65535")
    monkeypatch.setattr(main_module, "supervise", MagicMock())

    with patch("desktop.__main__.webview"), pytest.raises(SystemExit) as exc_info:
        main_module.main()

    assert exc_info.value.code == 1
    main_module.supervise.assert_not_called()


def test_dev_server_missing_message_is_shown_in_window_without_console(monkeypatch) -> None:
    """pythonw.exe로 띄우면 sys.stderr가 None이라 콘솔 안내가 어디에도 안
    보인다 — 창 안에도 같은 안내를 띄워야 창 없이 조용히 종료되지 않는다."""
    import desktop.__main__ as main_module

    monkeypatch.setattr(sys, "argv", ["desktop", "--dev"])
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(main_module, "DEV_SERVER_URL", "http://127.0.0.1:65535")
    monkeypatch.setattr(main_module, "supervise", MagicMock())

    with patch("desktop.__main__.webview") as mock_webview, pytest.raises(SystemExit):
        main_module.main()

    page = mock_webview.create_window.call_args.kwargs["html"]
    assert "pnpm run dev" in page
    mock_webview.start.assert_called_once()


def test_main_enables_devtools_in_dev_mode(tmp_path, monkeypatch) -> None:
    """--dev일 때는 DevTools를 켜야 한다 — pythonw.exe의 콘솔 없는 환경에서
    브라우저 개발자 도구 없이는 디버깅할 방법이 없다."""
    import desktop.__main__ as main_module

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    threading.Thread(target=server.accept, daemon=True).start()

    try:
        monkeypatch.setattr(sys, "argv", ["desktop", "--dev"])
        monkeypatch.setattr(main_module, "DEV_SERVER_URL", f"http://127.0.0.1:{port}")
        monkeypatch.setattr(main_module, "HUB_PORT", 65535)
        monkeypatch.setattr(main_module, "_HUB_READY_TIMEOUT_SECONDS", 0.05)
        monkeypatch.setattr(main_module, "DEFAULT_HUB_SUPERVISOR_LOG_PATH", tmp_path / "hub-supervisor.log")
        monkeypatch.setattr(main_module, "supervise", MagicMock())

        try:
            shown_handlers: list = []

            class _Event:
                def __iadd__(self, handler):
                    shown_handlers.append(handler)
                    return self

            with patch("desktop.__main__.webview") as mock_webview:
                mock_webview.create_window.return_value.events.shown = _Event()
                main_module.main()
        finally:
            main_module.hub_supervisor_logger.handlers.clear()

        mock_webview.start.assert_called_once()
        assert mock_webview.start.call_args.kwargs == {"debug": True}
        # 아이콘은 창이 실제로 보일 때(shown 이벤트) 붙인다 — 시간을 정해 두고 기다리지 않는다
        assert len(shown_handlers) == 1
    finally:
        server.close()


def test_main_opens_window_even_when_hub_is_not_ready_in_time(tmp_path, monkeypatch) -> None:
    """hub가 제때 안 뜨면(콜드 스타트 등) 로그만 남기고도 창은 열어야 한다 —
    안 그러면 webview.create_window가 전혀 호출되지 않아 창이 아예 안 뜨고,
    pythonw.exe 환경이라 traceback도 안 보여서 사용자는 아무것도 못 본다."""
    import desktop.__main__ as main_module

    monkeypatch.setattr(sys, "argv", ["desktop"])
    monkeypatch.setattr(main_module, "_HUB_READY_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(main_module, "HUB_PORT", 65535)
    monkeypatch.setattr(main_module, "DEFAULT_HUB_SUPERVISOR_LOG_PATH", tmp_path / "hub-supervisor.log")
    monkeypatch.setattr(main_module, "supervise", MagicMock())
    monkeypatch.setattr(main_module, "_resolve_url", lambda use_dev_server: "http://example.test")

    try:
        with patch("desktop.__main__.webview") as mock_webview:
            main_module.main()
    finally:
        main_module.hub_supervisor_logger.handlers.clear()

    mock_webview.create_window.assert_called_once()
    mock_webview.start.assert_called_once()


def test_hub_is_told_the_real_ui_origin() -> None:
    """hub는 desktop이 서빙하는 UI(임의 포트)의 origin만 허용해야 한다 — 이 PC의 다른 로컬 웹 서버가 목표를
    읽거나 바꾸지 못하게."""
    from desktop.__main__ import _hub_command, _origin_of

    assert _origin_of("http://127.0.0.1:53412/") == "http://127.0.0.1:53412"
    assert _origin_of("http://localhost:5173") == "http://localhost:5173"
    command = _hub_command("http://127.0.0.1:53412/")
    assert command[-2:] == ["--allowed-origin", "http://127.0.0.1:53412"]
    assert command[1:3] == ["-m", "hub"]


def test_main_starts_hub_with_the_origin_of_the_served_ui(tmp_path, monkeypatch) -> None:
    import desktop.__main__ as main_module

    monkeypatch.setattr(sys, "argv", ["desktop"])
    monkeypatch.setattr(main_module, "_HUB_READY_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(main_module, "HUB_PORT", 65535)
    monkeypatch.setattr(main_module, "DEFAULT_HUB_SUPERVISOR_LOG_PATH", tmp_path / "hub-supervisor.log")
    monkeypatch.setattr(main_module, "supervise", MagicMock())
    monkeypatch.setattr(main_module, "_resolve_url", lambda use_dev_server: "http://127.0.0.1:40123/")
    monkeypatch.setattr(main_module, "DEFAULT_LOCK_PATH", tmp_path / "desktop.lock")
    monkeypatch.setattr(main_module, "DEFAULT_PORT_FILE", tmp_path / "desktop.port")

    try:
        with patch("desktop.__main__.webview") as mock_webview:
            main_module.main()
    finally:
        main_module.hub_supervisor_logger.handlers.clear()

    (command,) = main_module.supervise.call_args.args
    assert command[-2:] == ["--allowed-origin", "http://127.0.0.1:40123"]
    mock_webview.create_window.assert_called_once_with("whatever.log", "http://127.0.0.1:40123/#/")


# --- 메모리: hub 모듈을 불러오지 않고, WebView2의 GPU 프로세스를 끈다 ---


def test_desktop_does_not_import_the_hub_just_to_know_its_port() -> None:
    """창 프로세스가 hub 모듈(집계·목표·로그인 어댑터가 딸려 온다)을 통째로 불러오면 그만큼 메모리를 더 잡는다 — 포트 숫자는 common에 있다."""
    import subprocess
    import sys

    code = "import sys, desktop.__main__ as m; assert 'hub.__main__' not in sys.modules, 'hub를 불러왔다'; assert m.HUB_PORT == 8787"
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


def test_main_configures_webview2_before_any_window_exists(tmp_path, monkeypatch) -> None:
    """WebView2 환경은 첫 창을 만들 때 정해진다 — 그 전에 인자가 들어가 있어야 효과가 있다."""
    import socket
    import threading as _threading

    import desktop.__main__ as main_module

    seen = {}
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    _threading.Thread(target=server.accept, daemon=True).start()
    monkeypatch.delenv(main_module.WEBVIEW2_ARGUMENTS_ENV, raising=False)
    # --dev로 연다: 빌드된 화면(apps/ui/dist)이 없는 환경(CI의 파이썬 작업)에서도 돌아야 한다. Vite dev server 대신 위에서 연 소켓을 가리킨다.
    monkeypatch.setattr(sys, "argv", ["desktop", "--dev"])
    monkeypatch.setattr(main_module, "DEV_SERVER_URL", f"http://127.0.0.1:{server.getsockname()[1]}")
    monkeypatch.setattr(main_module, "HUB_PORT", 65535)
    monkeypatch.setattr(main_module, "_HUB_READY_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(main_module, "DEFAULT_HUB_SUPERVISOR_LOG_PATH", tmp_path / "hub-supervisor.log")
    monkeypatch.setattr(main_module, "supervise", lambda *a, **k: None)
    try:
        with patch("desktop.__main__.webview") as mock_webview:

            def create_window(*args, **kwargs):
                seen["env"] = main_module.os.environ.get(main_module.WEBVIEW2_ARGUMENTS_ENV)  # 창을 만드는 순간에 이미 들어가 있어야 한다
                return MagicMock()

            mock_webview.create_window.side_effect = create_window
            main_module.main()
    finally:
        server.close()
        main_module.hub_supervisor_logger.handlers.clear()

    assert seen["env"] == "--disable-gpu"


# --- 창은 하나만 ---


def test_a_second_window_hands_its_route_to_the_first_and_stops(tmp_path, monkeypatch) -> None:
    """이미 창이 있으면(lock이 잡혀 있으면) 창·hub를 만들지 않고 첫 창에 화면을 넘긴 뒤 끝난다."""
    import desktop.__main__ as main_module
    from supervision.lock import acquire_lock

    monkeypatch.setattr(sys, "argv", ["desktop", "--route", "#/goal/7"])
    monkeypatch.setattr(main_module, "DEFAULT_HUB_SUPERVISOR_LOG_PATH", tmp_path / "hub-supervisor.log")
    monkeypatch.setattr(main_module, "DEFAULT_LOCK_PATH", tmp_path / "desktop.lock")
    monkeypatch.setattr(main_module, "DEFAULT_PORT_FILE", tmp_path / "desktop.port")
    monkeypatch.setattr(main_module, "supervise", MagicMock())
    handed = MagicMock(return_value=True)
    monkeypatch.setattr(main_module, "send_to_running_window", handed)

    first = acquire_lock(tmp_path / "desktop.lock")
    try:
        with patch("desktop.__main__.webview") as mock_webview:
            main_module.main()
    finally:
        first.release()
        main_module.hub_supervisor_logger.handlers.clear()

    handed.assert_called_once_with(tmp_path / "desktop.port", "#/goal/7")
    mock_webview.create_window.assert_not_called()
    main_module.supervise.assert_not_called()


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
