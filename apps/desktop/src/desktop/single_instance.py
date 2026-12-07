"""창은 하나만: 이미 창이 떠 있으면 두 번째 실행은 첫 창에 "앞으로 오고 이 화면으로 가라"를 넘기고 끝난다.

시작 메뉴로 한 번 더 열거나 알림을 누르면 창(desktop)이 또 실행된다. 두 번째 창은 첫 hub의 허용 출처에 없는 주소에서 떠 제대로 동작하지 않으므로, 중복
실행 lock을 잡은 첫 창만 남긴다. 넘기는 통로는 이 PC 안(127.0.0.1)의 임시 포트이고, 포트는 데이터 폴더의 파일로 알린다. 받을 수 있는 화면 주소는
`common.app_links.is_valid_route`가 허락하는 것(홈, 목표 개요)뿐이라 다른 프로그램이 이 통로를 써도 창을 앞으로 가져오는 것 말고는 할 수 있는 일이 없다.
"""

import ctypes
import json
import logging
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
_ASFW_ANY = -1
_SW_RESTORE = 9


def _allow_foreground() -> None:
    """앞의 창이 이 뒤에 앞으로 올 수 있게 허락한다. Windows는 지금 사용자가 누른 프로세스(두 번째 실행)만 다른 창을 앞으로 가져오게 둔다."""
    if sys.platform == "win32":
        ctypes.windll.user32.AllowSetForegroundWindow(_ASFW_ANY)


def send_to_running_window(port_file: Path, route: str, *, timeout: float = 5.0) -> bool:
    """이미 떠 있는 창에 화면 주소를 넘긴다. 받았다고 답하면 True. 첫 창이 아직 통로를 열기 전일 수 있어 timeout 동안 다시 시도한다."""
    _allow_foreground()
    deadline = time.monotonic() + timeout
    message = json.dumps({"route": route}).encode("utf-8") + b"\n"
    while True:
        try:
            port = int(port_file.read_text(encoding="ascii").strip())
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
    """첫 창이 두 번째 실행의 요청을 받는 통로. 받은 화면 주소가 올바르면 on_route를 부르고 "ok"로 답한다(아니면 "no")."""

    def __init__(self, port_file: Path, on_route: Callable[[str], None]) -> None:
        self._port_file = port_file
        self._on_route = on_route
        self._socket: socket.socket | None = None
        self._port: int | None = None

    def start(self) -> None:
        """127.0.0.1의 빈 포트에서 듣기 시작하고 그 포트를 파일로 알린다."""
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(4)
        self._socket = server
        self._port = server.getsockname()[1]
        self._port_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._port_file.with_suffix(".tmp")
        temporary.write_text(str(self._port), encoding="ascii")
        temporary.replace(self._port_file)
        threading.Thread(target=self._serve, daemon=True).start()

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
            try:
                self._on_route(route)
            except Exception:  # 창을 앞으로 가져오지 못해도 통로는 계속 듣는다
                logger.exception("넘겨받은 화면으로 옮기지 못했습니다.")

    def close(self) -> None:
        """듣기를 멈추고, 포트 파일이 이 창의 것이면 지운다."""
        if self._socket is not None:
            self._socket.close()
            self._socket = None
        try:
            if self._port is not None and self._port_file.read_text(encoding="ascii").strip() == str(self._port):
                self._port_file.unlink()
        except OSError:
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
