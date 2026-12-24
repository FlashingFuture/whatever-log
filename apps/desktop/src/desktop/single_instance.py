"""창은 하나만: 이미 창이 떠 있으면 두 번째 실행은 첫 창에 "앞으로 오고 이 화면으로 가라"를 넘기고 끝난다.

시작 메뉴로 한 번 더 열거나 알림을 누르면 창(desktop)이 또 실행된다. 같은 화면의 앱 창이 여러 개 쌓이지 않게 중복
실행 lock을 잡은 첫 창만 남긴다(여러 개를 보고 싶으면 브라우저 탭으로 연다). 넘기는 통로는 이 PC 안(127.0.0.1)의 임시 포트이고, 포트는 데이터 폴더의 파일로 알린다. 받을 수 있는 화면 주소는
`common.app_links.is_valid_route`가 허락하는 것(홈, 목표 개요, 그날의 보고서)뿐이라 다른 프로그램이 이 통로를 써도 창을 앞으로 가져오는 것 말고는 할 수 있는 일이 없다.
"""

import ctypes
import json
import logging
import os
import queue
import socket
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from common.app_links import is_valid_route

from desktop.window_icon import find_own_window

logger = logging.getLogger("desktop.single_instance")

_MAX_MESSAGE_BYTES = 1024
_SW_RESTORE = 9


def _allow_foreground(pid: int) -> None:
    """첫 창(pid)이 이 뒤에 앞으로 올 수 있게 그 프로세스에만 허락한다. Windows는 지금 사용자가 누른 프로세스(두 번째 실행)만 다른 창을 앞으로 가져오게 둔다."""
    if sys.platform == "win32":
        ctypes.windll.user32.AllowSetForegroundWindow(pid)


def _read_port_file(port_file: Path) -> tuple[int, int]:
    """포트 파일의 (포트, 첫 창의 pid). 모양이 다르면 ValueError."""
    port, pid = port_file.read_text(encoding="ascii").split()
    return int(port), int(pid)


def send_to_running_window(port_file: Path, route: str, *, timeout: float = 10.0) -> bool:
    """이미 떠 있는 창에 화면 주소를 넘긴다. 받았다고 답하면 True. 첫 창이 아직 통로를 열기 전일 수 있어 timeout 동안 다시 시도한다."""
    deadline = time.monotonic() + timeout
    message = json.dumps({"route": route}).encode("utf-8") + b"\n"
    while True:
        try:
            port, pid = _read_port_file(port_file)
            _allow_foreground(pid)
            with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
                connection.sendall(message)
                if connection.makefile("rb").readline(16).strip() == b"ok":
                    return True
        except (OSError, ValueError):
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


class HandoffListener:
    """첫 창이 두 번째 실행의 요청을 받는 통로. 받은 화면 주소가 올바르면 "ok"로 답하고(아니면 "no") on_route에 넘긴다.

    on_route는 통로와 다른 작업 스레드가 받은 순서대로 부른다 — 창을 옮기는 일(pywebview의 `evaluate_js`)은 페이지가 뜰 때까지 기다릴 수 있어서, 통로에서
    부르면 그동안 다음 요청을 받지 못한다. 그래서 창이 만들어지기 전(lock 직후)에 열어 두어도 된다: 그때 받은 화면은 창이 준비되면 처리된다.
    """

    def __init__(self, port_file: Path, on_route: Callable[[str], None]) -> None:
        self._port_file = port_file
        self._on_route = on_route
        self._socket: socket.socket | None = None
        self._port: int | None = None
        self._routes: queue.Queue[str | None] = queue.Queue()

    def start(self) -> None:
        """127.0.0.1의 빈 포트에서 듣기 시작하고, 그 포트와 이 프로세스의 pid를 파일로 알린다(두 번째 실행이 이 pid에만 포그라운드를 허락한다)."""
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(4)
        self._socket = server
        self._port = server.getsockname()[1]
        self._port_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._port_file.with_suffix(".tmp")
        temporary.write_text(f"{self._port} {os.getpid()}", encoding="ascii")
        temporary.replace(self._port_file)
        threading.Thread(target=self._serve, daemon=True).start()
        threading.Thread(target=self._dispatch, daemon=True).start()

    def _dispatch(self) -> None:
        while (route := self._routes.get()) is not None:
            try:
                self._on_route(route)
            except Exception:  # 창을 앞으로 가져오지 못해도 다음 요청은 계속 받는다
                logger.exception("넘겨받은 화면으로 옮기지 못했습니다.")

    def _serve(self) -> None:
        server = self._socket
        while server is not None:
            try:
                connection, _ = server.accept()
            except OSError:
                return  # 닫혔다
            with connection:
                self._handle(connection)

    def _handle(self, connection: socket.socket) -> None:
        try:
            connection.settimeout(2)
            line = connection.makefile("rb").readline(_MAX_MESSAGE_BYTES)
            route = json.loads(line).get("route")
            accepted = isinstance(route, str) and is_valid_route(route)
            connection.sendall(b"ok\n" if accepted else b"no\n")
        except (OSError, ValueError, AttributeError):
            return
        if accepted:
            self._routes.put(route)

    def close(self) -> None:
        """듣기를 멈추고, 포트 파일이 이 창의 것이면 지운다."""
        if self._socket is not None:
            self._socket.close()
            self._socket = None
        self._routes.put(None)
        try:
            if self._port is not None and _read_port_file(self._port_file)[0] == self._port:
                self._port_file.unlink()
        except (OSError, ValueError):
            pass


def bring_to_front(title: str) -> bool:
    """이 프로세스의 창(제목 title)을 복원하고 앞으로 가져온다. 창을 찾았으면 True."""
    hwnd = find_own_window(title)
    if hwnd is None:
        return False
    user32 = ctypes.windll.user32
    user32.ShowWindow(ctypes.c_void_p(hwnd), _SW_RESTORE)
    user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    return True
