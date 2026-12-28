"""whatever.log 화면을 네이티브 창(webview)으로 띄운다 — 창 열기, 창 하나, 아이콘만 맡는다.

화면(apps/ui)과 API는 모두 상시 구성 요소인 hub가 `http://127.0.0.1:8787/`에서 낸다(docs/hub.md). 창은 그 주소를 열 뿐이라 브라우저 탭과 같은
화면이다 — pywebview가 OS의 네이티브 webview(Windows는 WebView2)를 그대로 쓰기 때문에, Electron처럼 Chromium을 따로 묶어 배포하지 않는다
(docs/ui.md 참고). 창 주소에는 `?window=app`을 붙여 화면이 앱 창인 것을 안다(앱 창에서만 "브라우저에서 열기"를 보인다).

hub는 launcher가 창을 열기 전에 켠다(`whatever-log start`/`open`). 창은 hub가 답할 때까지 잠깐 기다리고, 끝내 답이 없거나 그 포트에서 다른
프로그램이 답하면 그 사실을 창 안에 알린다(콘솔이 없어 다른 곳에선 볼 수 없다).

사용법:
    uv run python -m desktop            # hub(8787)가 내는 화면 열기
    uv run python -m desktop --dev      # Vite dev server(기본 http://localhost:5173) 열기

`--dev`는 desktop이 Vite dev server를 대신 띄워주는 게 아니라 그 주소를
가리키기만 한다 — apps/ui에서 `pnpm run dev`를 먼저 실행해둬야 한다. 화면이 부르는 hub도 따로 떠 있어야 한다(`uv run python -m hub`).
`--dev`일 때는 webview의 DevTools도 켜진다(`webview.start(debug=True)`) —
이 앱은 pythonw.exe의 콘솔 없는 환경에서 돌아서 평소엔 브라우저 개발자
도구로 디버깅할 방법이 없기 때문이다.
"""

import argparse
import html
import http.client
import json
import logging
import os
import socket
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from urllib.parse import urlparse

import webview
from common.app_links import HOME_ROUTE, is_valid_route
from common.paths import data_path
from common.ports import HUB_PORT, HUB_SERVER_NAME
from supervision.lock import AlreadyRunningError, acquire_lock
from supervision.log_setup import configure_logging

from desktop.single_instance import HandoffListener, bring_to_front, send_to_running_window
from desktop.window_icon import apply_window_icon, set_app_user_model_id

DEV_SERVER_URL = "http://localhost:5173"

#: WebView2(Chromium)에 넘길 실행 인자. `--disable-gpu`는 GPU 프로세스를 따로 띄우지 않게 한다 — 이 화면은 글자·막대 몇 개라 GPU 가속이 필요 없고,
#: 이 PC에서 잰 값으로 WebView2 전체가 약 110MB → 63MB로 줄었다(CPU 사용은 같다). 사용자가 같은 환경변수를 이미 정해 두었으면 그것을 따른다.
WEBVIEW2_ARGUMENTS_ENV = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
WEBVIEW2_ARGUMENTS = "--disable-gpu"


def configure_webview2() -> None:
    """WebView2가 만들어지기 **전에** 불러야 한다(첫 창을 만들 때 환경이 정해진다). 사용자가 이미 값을 주었으면 덮어쓰지 않는다."""
    os.environ.setdefault(WEBVIEW2_ARGUMENTS_ENV, WEBVIEW2_ARGUMENTS)


WINDOW_TITLE = "whatever.log"

_APP_DIR = Path(__file__).resolve().parents[2]

#: 창이 여는 hub의 주소. 화면은 `?window=app`으로 앱 창인 것을 안다.
HUB_URL = f"http://127.0.0.1:{HUB_PORT}/"
APP_WINDOW_QUERY = "?window=app"

#: hub가 답할 때까지 기다리는 시간. launcher가 막 켠 hub는 supervisor와 hub가 차례로 뜨는 동안(느린 PC·첫 실행) 몇 초 걸린다.
_HUB_READY_TIMEOUT_SECONDS = 20.0
DEFAULT_LOG_PATH = data_path(_APP_DIR, "desktop.log", subdir="logs")
# 창은 하나만(single_instance): 중복 실행 lock과, 첫 창이 두 번째 실행의 요청을 받는 포트를 알리는 파일.
DEFAULT_LOCK_PATH = data_path(_APP_DIR, "desktop.lock")
DEFAULT_PORT_FILE = data_path(_APP_DIR, "desktop.port")

logger = logging.getLogger("desktop")

#: 8787에서 답한 것: hub / 다른 프로그램 / 아무도 듣지 않음.
HUB_READY, OTHER_PROGRAM, NO_ANSWER = "ready", "other", "none"


def probe_hub(port: int = HUB_PORT, timeout: float = 1.0) -> str:
    """그 포트에서 답하는 것이 hub인지 본다(응답의 Server 헤더 — `common.ports.HUB_SERVER_NAME`).

    헤더만으로 정하고 본문은 기다리지 않는다 — 다른 프로그램이 헤더 뒤 본문을 늦게 보내도 "답이 없다"가 아니라 "다른 프로그램"으로 알린다.
    """
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/", headers={"Host": f"127.0.0.1:{port}"})
        server = connection.getresponse().getheader("Server") or ""
    except (OSError, http.client.HTTPException):
        return NO_ANSWER
    finally:
        connection.close()
    return HUB_READY if server.split(" ")[0] == HUB_SERVER_NAME else OTHER_PROGRAM


def wait_for_hub(port: int, timeout: float, probe: Callable[[int], str] = probe_hub) -> str:
    """hub가 답할 때까지 기다린다. 다른 프로그램이 답하면 기다리지 않고 바로 알린다(그 프로그램이 비켜 주지 않는 한 hub는 그 포트를 쓰지 못한다)."""
    deadline = time.monotonic() + timeout
    while True:
        answer = probe(port)
        if answer != NO_ANSWER or time.monotonic() >= deadline:
            return answer
        time.sleep(0.2)


#: hub를 열지 못했을 때 창에 보이는 안내(docs/install-and-run.md "문제가 생기면").
OTHER_PROGRAM_MESSAGE = (
    f"화면을 열지 못했어요.\n127.0.0.1:{HUB_PORT}을 다른 프로그램이 쓰고 있어요. 그 프로그램을 끈 뒤 whatever.log를 다시 열어 주세요."
)
NO_ANSWER_MESSAGE = (
    "화면을 열지 못했어요.\n화면 서버(hub)가 아직 답하지 않아요. 잠시 뒤 아래 '다시 시도'를 눌러 주세요.\n"
    "계속되면 시작 메뉴에서 whatever.log를 다시 열거나, 로그(hub-supervisor.log, hub.log)를 확인해 주세요."
)


def _dev_server_is_up(timeout: float) -> bool:
    """Vite dev server(DEV_SERVER_URL)가 떠 있는지 확인한다.

    --dev는 desktop이 그 서버를 대신 띄워주는 게 아니라 가리키기만 하므로,
    apps/ui에서 `pnpm run dev`를 먼저 실행해놓지 않으면 webview가 연결
    거부로 빈 화면만 보여준다 — 그 상태에서는 콘솔도 없어서 원인을 알기
    어렵다. 미리 확인해서 바로 알려준다.
    """
    parsed = urlparse(DEV_SERVER_URL)
    try:
        with socket.create_connection((parsed.hostname, parsed.port), timeout=timeout):
            return True
    except OSError:
        return False


def _message_page(message: str, retry_url: str | None = None) -> str:
    """창 안에 보일 안내 페이지. retry_url이 있으면 그 주소로 다시 여는 링크를 붙인다(hub가 늦게 뜬 경우)."""
    lines = "<br>".join(html.escape(line) for line in message.splitlines())
    retry = f'<p><a href="{html.escape(retry_url)}">다시 시도</a></p>' if retry_url else ""
    return f'<body style="font-family: system-ui, sans-serif; margin: 2rem;">{lines}{retry}</body>'


def window_url(use_dev_server: bool, route: str) -> str:
    """창이 여는 주소: hub(또는 개발 중이면 Vite dev server)의 화면 + 앱 창 표시 + 화면 주소(해시)."""
    base = f"{DEV_SERVER_URL}/" if use_dev_server else HUB_URL
    return f"{base}{APP_WINDOW_QUERY}{route}"


def _set_icon(title: str) -> None:
    """창이 보이게 된 뒤(shown 이벤트) 앱 아이콘을 붙인다. 붙이지 못해도 앱은 그대로 쓸 수 있어 로그만 남긴다."""
    if not apply_window_icon(title):
        logger.warning("창 아이콘을 붙이지 못했습니다.")


def _route_type(value: str) -> str:
    """`--route` 검사: 받을 수 있는 화면 주소(common.app_links)만. 아니면 argparse 오류."""
    if not is_valid_route(value):
        raise argparse.ArgumentTypeError(f"`{value}`는 열 수 있는 화면 주소가 아니에요.")
    return value


@dataclass
class AppWindow:
    """떠 있는 앱 창. 두 번째 실행이 넘긴 화면을 이 창에 보인다."""

    window: webview.Window
    use_dev_server: bool

    def shows_app_screen(self) -> bool:
        """지금 화면(hub나 Vite의 주소)을 보이는 중인지 — 아니면 안내(hub를 열지 못한 까닭)를 보이는 중이다.

        창이 지금 연 주소로 정한다. 안내의 '다시 시도'는 창 안의 링크라 이 프로그램을 거치지 않고 화면으로 바뀌므로, 따로 적어 둔 표시로는 알 수 없다.
        """
        current = self.window.get_current_url() or ""
        return current.startswith(window_url(self.use_dev_server, ""))

    def show_route(self, route: str) -> None:
        """두 번째 실행이 넘긴 화면으로: 창을 앞으로 가져오고 그 화면을 보인다. route는 검사를 통과한 값이고 JSON으로 감싸 넣는다.

        안내를 보이는 중이면 해시만 바꿔서는 화면이 열리지 않는다 — hub가 이제 답하면 그 화면의 주소를 통째로 연다(아니면 안내를 그대로 둔다).
        """
        if not bring_to_front(WINDOW_TITLE):
            logger.warning("창을 앞으로 가져오지 못했습니다.")
        if self.shows_app_screen():
            self.window.evaluate_js(f"location.hash = {json.dumps(route)}")
        elif probe_hub(HUB_PORT) == HUB_READY:
            self.window.load_url(window_url(self.use_dev_server, route))


def main() -> None:
    """CLI 인자(`--dev`, `--route`)를 파싱해서 hub의 화면을 webview 창으로 연다. 이미 창이 떠 있으면 그 창에 화면을 넘기고 끝난다."""
    parser = argparse.ArgumentParser(description="whatever.log 데스크톱 창")
    parser.add_argument(
        "--dev",
        action="store_true",
        help=f"hub의 화면 대신 Vite dev server({DEV_SERVER_URL})를 연다",
    )
    parser.add_argument(
        "--route",
        type=_route_type,
        default=HOME_ROUTE,
        help="처음 열 화면(예: #/goal/3). 이미 창이 떠 있으면 그 창이 이 화면으로 간다",
    )
    args = parser.parse_args()
    # 창을 만들기 전에 — Vite dev server 오류 안내 창도 WebView2로 뜨므로, 이 분기보다 앞에서 한다.
    configure_webview2()

    if args.dev and not _dev_server_is_up(timeout=1.0):
        message = (
            f"Vite dev server({DEV_SERVER_URL})가 떠 있지 않아요.\n"
            "apps/ui에서 `pnpm run dev`를 먼저 실행한 뒤 다시 시도해 주세요."
        )
        if sys.stderr is not None:
            print(message, file=sys.stderr)
        # pythonw.exe로 띄우면 sys.stderr가 None이라 위 출력이 어디에도 안
        # 남고 창도 없이 종료돼버린다 — 창 안에도 같은 안내를 띄운다.
        webview.create_window("whatever.log", html=_message_page(message))
        webview.start()
        sys.exit(1)

    configure_logging(logger, DEFAULT_LOG_PATH)
    lock = _take_window_lock(args.route)
    if lock is None:
        return
    # 창이 만들어지면 채워진다. 통로는 lock 직후에 열어(창보다 먼저) 차가운 시작 중에 온 요청도 받고, 받은 화면은 창이 준비되면 옮긴다.
    window_ready = threading.Event()
    windows: list[AppWindow] = []

    def show_when_ready(route: str) -> None:
        window_ready.wait()
        windows[0].show_route(route)

    listener = HandoffListener(DEFAULT_PORT_FILE, show_when_ready)
    listener.start()
    try:
        _run_window(args, on_window=lambda window: (windows.append(window), window_ready.set()))
    finally:
        listener.close()
        lock.release()


def _take_window_lock(route: str):
    """창의 중복 실행 lock을 잡는다. 이미 창이 있으면 그 창에 route를 넘기고 None(이 실행은 끝난다).

    넘기지 못했는데 그사이 첫 창이 닫혀 lock이 풀렸다면(닫히는 순간에 들어온 경우) 이 실행이 창을 연다.
    """
    try:
        return acquire_lock(DEFAULT_LOCK_PATH)
    except AlreadyRunningError:
        pass
    # 이미 창이 있다 — 그 창을 앞으로 가져오고 화면을 넘긴다(앱 창은 하나만 둔다).
    if send_to_running_window(DEFAULT_PORT_FILE, route):
        logger.info("이미 떠 있는 창에 화면을 넘겼습니다.")
        return None
    try:
        lock = acquire_lock(DEFAULT_LOCK_PATH)
    except AlreadyRunningError:
        logger.warning("이미 떠 있는 창에 화면을 넘기지 못했습니다.")
        return None
    logger.info("떠 있던 창이 닫혀 이 실행이 창을 엽니다.")
    return lock


def _run_window(args: argparse.Namespace, on_window: Callable[[AppWindow], object]) -> None:
    """창 하나의 생애: hub가 답하기를 기다려 그 화면을 창으로 연다(못 열면 까닭을 창 안에 알린다). 창을 만들면 on_window에 알린다."""
    if not set_app_user_model_id():  # 작업표시줄에서 python.exe의 창과 묶이지 않게(창을 만들기 전에)
        logger.warning("AppUserModelID를 설정하지 못했습니다. 작업표시줄이 이 창을 python.exe와 묶어 보일 수 있습니다.")

    url = window_url(args.dev, args.route)
    answer = wait_for_hub(HUB_PORT, _HUB_READY_TIMEOUT_SECONDS, probe_hub)
    if answer == HUB_READY:
        window = webview.create_window(WINDOW_TITLE, url)
    else:
        # 창을 아예 안 띄우면 콘솔 없는(pythonw) 사용자는 아무것도 못 본다 — 까닭을 창 안에 보인다.
        logger.warning("hub가 답하지 않아 화면을 열지 못했습니다(%s).", answer)
        message = OTHER_PROGRAM_MESSAGE if answer == OTHER_PROGRAM else NO_ANSWER_MESSAGE
        retry_url = url if answer == NO_ANSWER else None
        window = webview.create_window(WINDOW_TITLE, html=_message_page(message, retry_url))
    on_window(AppWindow(window, args.dev))
    # 창이 실제로 만들어졌을 때 아이콘을 붙인다. 시간을 정해 두고 기다리면 창이 늦게 뜰 때(느린 PC, 첫 실행) 아이콘을 놓친다.
    window.events.shown += partial(_set_icon, WINDOW_TITLE)
    # --dev일 때 DevTools를 켠다 — 이 앱은 콘솔 없는 환경(pythonw.exe)에서
    # 돌아서 평소엔 네트워크 탭/콘솔로 디버깅할 방법이 없다.
    webview.start(debug=args.dev)


if __name__ == "__main__":
    main()
