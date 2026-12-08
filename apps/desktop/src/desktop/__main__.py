"""apps/ui(Vite로 빌드한 조회 화면)를 네이티브 창(webview)으로 띄운다.

개발 중엔 Vite dev server를 가리키고(HMR을 그대로 쓸 수 있음), 빌드 후엔
apps/ui/dist를 로컬 HTTP로 띄워서 연다 — pywebview가 OS의 네이티브
webview(Windows는 WebView2)를 그대로 쓰기 때문에, Electron처럼 Chromium을
따로 묶어 배포하지 않는다 (docs/ui.md 참고).

dist를 file://로 직접 열지 않는 이유: Chromium 계열 엔진은 ES 모듈
스크립트(`<script type="module">`)를 fetch()로 로드하는데, fetch()의
file:// 접근 자체를 막아둬서 코드가 여러 청크로 쪼개지면(동적 import 등)
화면이 안 뜰 수 있다. 지금처럼 번들이 파일 하나뿐이면 당장은 재현 안
되지만, 화면이 복잡해지기 전에 로컬 HTTP 서빙으로 미리 막아둔다.

창을 띄우기 전에 hub(apps/hub, 집계 API 서버)를 자식 프로세스로 함께
띄우고, 떠 있는 동안 계속 감시한다(packages/supervision의 supervise()) —
apps/ui가 "오늘 사용 현황" 등을 그 API로 fetch하기 때문이다. recorder의
수집 루프와는 완전히 분리된 별도 프로세스라, hub가 느려지거나 죽어도
recorder에는 영향이 없다(docs/hub.md 참고). 창이
닫히면 hub 감시도 같이 멈추고 hub를 종료시킨다 — supervise()의
stop_event로 신호를 보낸다.

사용법:
    uv run python -m desktop            # 빌드된 apps/ui/dist 열기
    uv run python -m desktop --dev      # Vite dev server(기본 http://localhost:5173) 열기

`--dev`는 desktop이 Vite dev server를 대신 띄워주는 게 아니라 그 주소를
가리키기만 한다 — apps/ui에서 `pnpm run dev`를 먼저 실행해둬야 한다. 안
그러면 webview가 연결 거부로 빈 화면(또는 알아보기 힘든 오류)만 보여준다.
`--dev`일 때는 webview의 DevTools도 켜진다(`webview.start(debug=True)`) —
이 앱은 pythonw.exe의 콘솔 없는 환경에서 돌아서 평소엔 브라우저 개발자
도구로 디버깅할 방법이 없기 때문이다.
"""

import argparse
import html
import json
import logging
import os
import socket
import sys
import threading
import time
from collections.abc import Callable
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, urlsplit

import webview
from common.app_links import HOME_ROUTE, is_valid_route
from common.paths import data_path
from common.ports import HUB_PORT
from supervision.lock import AlreadyRunningError, acquire_lock
from supervision.log_setup import configure_logging
from supervision.supervisor import standard_exit_classifier, supervise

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
_UI_DIST_DIR = _APP_DIR.parent / "ui" / "dist"
_UI_DIST_INDEX = _UI_DIST_DIR / "index.html"

_HUB_READY_TIMEOUT_SECONDS = 5.0
DEFAULT_HUB_SUPERVISOR_LOG_PATH = data_path(_APP_DIR, "hub-supervisor.log", subdir="logs")
# 창은 하나만(single_instance): 중복 실행 lock과, 첫 창이 두 번째 실행의 요청을 받는 포트를 알리는 파일.
DEFAULT_LOCK_PATH = data_path(_APP_DIR, "desktop.lock")
DEFAULT_PORT_FILE = data_path(_APP_DIR, "desktop.port")

hub_supervisor_logger = logging.getLogger("desktop.hub_supervisor")


class _DistRequestHandler(SimpleHTTPRequestHandler):
    """빌드된 화면 파일을 내주는 핸들러. 요청 로그를 stderr 대신 파일 로그(오류만)로 남긴다.

    기본 핸들러는 요청마다 `sys.stderr.write`로 로그를 쓰는데, 콘솔 없이 뜬 창(번들의 whatever-log.exe)에서는
    `sys.stderr`가 None이라 응답을 보내기 전에 예외가 나고 연결이 그냥 끊긴다 — 창에는 ERR_EMPTY_RESPONSE만 보인다.
    (venv의 pythonw.exe일 때는 pywebview가 실행 파일 이름을 보고 stderr를 채워 줘서 가려져 있었다.)
    """

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """정상 요청 로그는 남기지 않는다 — 화면 파일 몇 개를 내주는 것뿐이라 남길 내용이 없다."""

    def log_error(self, format: str, *args: object) -> None:  # noqa: A002
        """없는 파일 요청 등 오류는 hub-supervisor.log에 남긴다(콘솔이 없어 다른 곳에선 볼 수 없다).

        어느 화면 파일이 없는지 알 수 있게 요청 경로를 함께 남긴다 — 쿼리는 빼고, 제어 문자가 로그 줄을 깨지 않게 repr로.
        요청 줄을 읽지 못한 오류(400 등)에서는 경로가 아직 없다.
        """
        path = urlsplit(getattr(self, "path", "")).path or "(경로 없음)"
        hub_supervisor_logger.warning("화면 서버: %s (경로 %r)", format % args, path)


def _serve_dist(directory: Path) -> str:
    """directory를 로컬 HTTP(127.0.0.1)로 띄우고 base URL을 반환한다.

    포트 0으로 바인딩해서 OS가 비어 있는 포트를 고르게 한다 — 이 창 하나를
    위한 임시 서버라 고정 포트를 쓸 이유가 없다. 창이 떠 있는 동안만
    필요해서 데몬 스레드로 돌리고(메인 프로세스 종료 시 함께 끝남), LAN에
    노출되지 않도록 127.0.0.1에만 바인딩한다.
    """
    handler = partial(_DistRequestHandler, directory=str(directory))
    server = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/"


def _resolve_url(use_dev_server: bool) -> str:
    """열 URL을 결정한다 — dev면 Vite dev server, 아니면 로컬 HTTP로 띄운 빌드 결과."""
    if use_dev_server:
        return DEV_SERVER_URL

    if not _UI_DIST_INDEX.exists():
        raise FileNotFoundError(
            f"빌드된 UI를 찾을 수 없습니다: {_UI_DIST_INDEX}\n"
            "apps/ui에서 `pnpm run build`를 먼저 실행하세요."
        )
    return _serve_dist(_UI_DIST_DIR)


def _origin_of(url: str) -> str:
    """URL의 origin(`스킴://호스트:포트`). hub가 이 origin의 요청만 받게 알려 주는 데 쓴다."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _hub_command(ui_url: str) -> list[str]:
    """hub를 띄우는 명령. UI의 실제 origin만 허용하게 한다 — 이 PC의 다른 로컬 웹 서버가 hub의 목표를
    읽거나 바꾸지 못하게 하려는 것이다(UI 포트는 창마다 임의라서 hub가 미리 알 수 없다)."""
    return [sys.executable, "-m", "hub", "--allowed-origin", _origin_of(ui_url)]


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


def _message_page(message: str) -> str:
    lines = "<br>".join(html.escape(line) for line in message.splitlines())
    return f'<body style="font-family: system-ui, sans-serif; margin: 2rem;">{lines}</body>'


#: hub가 재시도해도 안 풀리는 종료 코드로 죽었으면 멈출 사유를, 크래시면 None을 돌려준다(공통 기준).
_classify_hub_exit = standard_exit_classifier("hub")


def _wait_for_hub_port(port: int, timeout: float) -> None:
    """hub가 포트를 열 때까지 기다린다.

    안 기다리면 창이 뜬 직후 apps/ui의 첫 fetch가 hub가 아직 리스닝하기
    전이라 연결 거부로 실패할 수 있다. hub가 계속 크래시를 반복해도 여기서는
    그냥 타임아웃으로 처리한다 — 왜 못 떴는지는 hub-supervisor.log에 남는다.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.1)
    raise TimeoutError(f"hub가 {timeout}초 안에 포트 {port}를 열지 않았습니다.")


def _set_icon(title: str) -> None:
    """창이 보이게 된 뒤(shown 이벤트) 앱 아이콘을 붙인다. 붙이지 못해도 앱은 그대로 쓸 수 있어 로그만 남긴다."""
    if not apply_window_icon(title):
        hub_supervisor_logger.warning("창 아이콘을 붙이지 못했습니다.")


def _route_type(value: str) -> str:
    """`--route` 검사: 받을 수 있는 화면 주소(홈, 목표 개요)만. 아니면 argparse 오류."""
    if not is_valid_route(value):
        raise argparse.ArgumentTypeError(f"`{value}`는 열 수 있는 화면 주소가 아닙니다.")
    return value


def _show_route(window: webview.Window, route: str) -> None:
    """두 번째 실행이 넘긴 화면으로: 창을 앞으로 가져오고 화면 주소(해시)를 바꾼다. route는 검사를 통과한 값이고 JSON으로 감싸 넣는다."""
    if not bring_to_front(WINDOW_TITLE):
        hub_supervisor_logger.warning("창을 앞으로 가져오지 못했습니다.")
    window.evaluate_js(f"location.hash = {json.dumps(route)}")


def main() -> None:
    """CLI 인자(`--dev`, `--route`)를 파싱해서 hub를 supervise하며 webview 창을 연다. 이미 창이 떠 있으면 그 창에 화면을 넘기고 끝난다."""
    parser = argparse.ArgumentParser(description="whatever.log 데스크톱 창")
    parser.add_argument(
        "--dev",
        action="store_true",
        help=f"빌드된 파일 대신 Vite dev server({DEV_SERVER_URL})를 연다",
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
            f"Vite dev server({DEV_SERVER_URL})가 떠 있지 않습니다.\n"
            "apps/ui에서 `pnpm run dev`를 먼저 실행한 뒤 다시 시도하세요."
        )
        if sys.stderr is not None:
            print(message, file=sys.stderr)
        # pythonw.exe로 띄우면 sys.stderr가 None이라 위 출력이 어디에도 안
        # 남고 창도 없이 종료돼버린다 — 창 안에도 같은 안내를 띄운다.
        webview.create_window("whatever.log", html=_message_page(message))
        webview.start()
        sys.exit(1)

    configure_logging(hub_supervisor_logger, DEFAULT_HUB_SUPERVISOR_LOG_PATH)
    lock = _take_window_lock(args.route)
    if lock is None:
        return
    # 창이 만들어지면 채워진다. 통로는 lock 직후에 열어(창보다 먼저) 차가운 시작 중에 온 요청도 받고, 받은 화면은 창이 준비되면 옮긴다.
    window_ready = threading.Event()
    windows: list[webview.Window] = []

    def show_when_ready(route: str) -> None:
        window_ready.wait()
        _show_route(windows[0], route)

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
    # 이미 창이 있다 — 그 창을 앞으로 가져오고 화면을 넘긴다(창이 둘이면 두 번째 창은 hub의 허용 출처에 없어 동작하지 않는다).
    if send_to_running_window(DEFAULT_PORT_FILE, route):
        hub_supervisor_logger.info("이미 떠 있는 창에 화면을 넘겼습니다.")
        return None
    try:
        lock = acquire_lock(DEFAULT_LOCK_PATH)
    except AlreadyRunningError:
        hub_supervisor_logger.warning("이미 떠 있는 창에 화면을 넘기지 못했습니다.")
        return None
    hub_supervisor_logger.info("떠 있던 창이 닫혀 이 실행이 창을 엽니다.")
    return lock


def _run_window(args: argparse.Namespace, on_window: Callable[[webview.Window], object]) -> None:
    """창 하나의 생애: UI를 서빙하고, hub를 감독하며, 창을 띄운다. 창을 만들면 on_window에 알린다(넘겨받은 화면을 그때부터 옮긴다)."""
    if not set_app_user_model_id():  # 작업표시줄에서 python.exe의 창과 묶이지 않게(창을 만들기 전에)
        hub_supervisor_logger.warning("AppUserModelID를 설정하지 못했습니다. 작업표시줄이 이 창을 python.exe와 묶어 보일 수 있습니다.")

    # UI를 먼저 서빙해 실제 주소(임의 포트)를 알아낸 뒤, 그 origin을 hub에 넘겨 띄운다.
    ui_url = _resolve_url(args.dev)

    stop_event = threading.Event()
    supervisor_thread = threading.Thread(
        target=supervise,
        args=(_hub_command(ui_url),),
        kwargs={
            "logger": hub_supervisor_logger,
            "classify_exit": _classify_hub_exit,
            "stop_event": stop_event,
        },
        daemon=True,
    )
    supervisor_thread.start()

    try:
        try:
            _wait_for_hub_port(HUB_PORT, _HUB_READY_TIMEOUT_SECONDS)
        except TimeoutError:
            # hub가 콜드 스타트 등으로 늦게 뜰 수 있다. 여기서 예외를 던지면
            # webview.create_window가 전혀 호출되지 않아 창이 아예 안 뜨고,
            # pythonw.exe 환경이라 traceback도 안 보여서 사용자는 아무것도
            # 못 본다. 로그에만 남기고 창은 그대로 연다 — apps/ui가 fetch
            # 실패를 감지해서 화면에 에러로 보여준다.
            hub_supervisor_logger.exception("hub 준비를 기다리지 못했지만 창은 엽니다.")
        window = webview.create_window(WINDOW_TITLE, ui_url + args.route)
        on_window(window)
        # 창이 실제로 만들어졌을 때 아이콘을 붙인다. 시간을 정해 두고 기다리면 창이 늦게 뜰 때(느린 PC, 첫 실행) 아이콘을 놓친다.
        window.events.shown += partial(_set_icon, WINDOW_TITLE)
        # --dev일 때 DevTools를 켠다 — 이 앱은 콘솔 없는 환경(pythonw.exe)에서
        # 돌아서 평소엔 네트워크 탭/콘솔로 디버깅할 방법이 없다.
        webview.start(debug=args.dev)
    finally:
        stop_event.set()
        supervisor_thread.join(timeout=10)


if __name__ == "__main__":
    main()
