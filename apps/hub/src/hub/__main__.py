"""recorder.db를 읽어 집계 결과를 로컬 HTTP API로 제공하고, 빌드된 화면(apps/ui/dist)도 같은 주소에서 내는 중앙 관리소.

로그인 시 자동으로 뜨는 상시 구성 요소다(`hub.supervisor`가 감독한다). 앱 창(apps/desktop)과 브라우저 탭이 모두 이 주소
(`http://127.0.0.1:8787/`)를 열고, 화면(apps/ui)은 같은 주소의 /api/* 엔드포인트를 fetch로 호출한다. recorder의
수집 루프와는 완전히 분리된 별도 프로세스다 — 조회 쿼리가 느려지거나 죽어도 수집에는 영향이 없다(docs/hub.md 참고).

recorder와 같은 방식으로 lock을 쓴다 — 두 인스턴스가 겹치면, 포트 바인딩 실패라는 알기 어려운 에러 대신 "이미
실행 중"을 명확하게 감지해서 바로 멈춘다. 로그도 recorder와 같은 방식(파일 로테이션)으로 남긴다 — 콘솔 없이 뜨므로
print()로는 아무것도 안 남는다.

영역별 경로 표와 처리 함수는 `hub/routes/`에, 응답 도우미와 공통 검사는 `hub/http_base.py`에 있다. 이 파일은 그것들을 모은
핸들러(`_Handler` — 설정 기본값, 공통 입구 `_dispatch`, 접근 로그)와 서버 시작(`main`)만 맡는다.

사용법: python -m hub --port 8787 --db-path path/to/recorder.db
"""

import argparse
import re
import socket
import sys
import time
import webbrowser
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, urlsplit

from chromium.snapshot import remove_stale_work_dirs
from common import api_error
from common.exit_codes import EXIT_ALREADY_RUNNING
from common.memory import keep_trimmed
from common.paths import bundle_info, data_path, goals_db_path, notifier_heartbeat_path, recorder_db_path, sync_db_path
from common.ports import HUB_PORT, HUB_SERVER_NAME
from common.updates import UpdateChecker, default_checker
from supervision.lock import AlreadyRunningError, acquire_lock
from supervision.log_setup import configure_logging

from hub.account_service import AccountService
from hub.cloud_adapter import create_cloud_ports
from hub.external_links import open_link
from hub.http_base import (
    DEFAULT_ALLOWED_ORIGINS,
    UNKNOWN_REQUEST,
    HandlerBase,
    Route,
    default_allowed_origins,
    hub_origins,
    logger,
)
from hub.icons import IconStore
from hub.process_launch import (
    HiddenLaunchStore,
    ProgramStarter,
    SiteStarter,
    start_program,
    start_site,
)
from hub.routes.account import AccountRoutes
from hub.routes.alerts import AlertRoutes
from hub.routes.devices import DeviceRoutes
from hub.routes.app import AppRoutes
from hub.routes.goals import GoalRoutes
from hub.routes.launch import LaunchRoutes
from hub.routes.mail import MailRoutes
from hub.routes.reports import ReportRoutes
from hub.routes.sync import SyncRoutes
from hub.routes.tasks import TaskRoutes
from hub.routes.ui import UiRoutes
from hub.routes.usage import UsageRoutes
from hub.site_icons import WORK_DIR_PREFIX, SiteIconStore

DEFAULT_PORT = HUB_PORT

_APP_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = recorder_db_path()
DEFAULT_LOG_PATH = data_path(_APP_DIR, "hub.log", subdir="logs")
DEFAULT_ICON_CACHE_DIR = data_path(_APP_DIR, "icon-cache")
# 사용자의 목표 설정. recorder.db와 파일을 나눈다(쓰기 주체가 섞이지 않게 — docs/goals.md).
DEFAULT_GOALS_DB_PATH = goals_db_path()
# 동기화 에이전트(apps/sync)의 자기 상태. 이 PC의 기기 ID를 알아보려고 읽기 전용으로만 연다.
DEFAULT_SYNC_DB_PATH = sync_db_path()
DEFAULT_UI_DIR = _APP_DIR.parent / "ui" / "dist"


_ORIGIN_FORMAT = re.compile(r"http://(127\.0\.0\.1|localhost):\d{1,5}")


def parse_origin(text: str) -> str:
    """`--allowed-origin` 값 검사: 로컬 주소의 `http://호스트:포트`(경로 없음)만 받는다. 아니면 argparse 오류."""
    if _ORIGIN_FORMAT.fullmatch(text) is None:
        raise argparse.ArgumentTypeError(
            f"`{text}`는 http://127.0.0.1:<포트> 또는 http://localhost:<포트> 모양이어야 해요."
        )
    return text


def _lock_path_for_port(port: int) -> Path:
    """포트별로 고유한 lock 경로를 쓴다.

    hub 두 인스턴스가 같은 포트를 두고 경쟁하면, 나중 것은 포트 바인딩
    실패(OSError)로 죽는데 그 메시지만 보고는 "이미 떠 있어서"인지 다른
    문제인지 구분하기 어렵다. lock으로 먼저 "이미 실행 중"을 명확하게
    감지한다.
    """
    return data_path(_APP_DIR, f"hub-{port}.lock")


#: 기본 포트의 lock(launcher가 "같은 데이터로 이미 떠 있는 hub가 있는지" 볼 때 쓴다).
DEFAULT_LOCK_PATH = _lock_path_for_port(DEFAULT_PORT)


# 로그에 남길 때 식별자(프로세스 이름·사이트 도메인·기기 ID·목표 번호)를 가리는 경로 모양. 앞쪽부터 맞는 첫 규칙을 쓴다.
_LOG_PATH_RULES = (
    (re.compile(r"^/api/processes/.+/usage$"), "/api/processes/:name/usage"),
    (re.compile(r"^/api/icons/.+$"), "/api/icons/:name"),
    (re.compile(r"^/api/site-icons/.+$"), "/api/site-icons/:domain"),
    (re.compile(r"^/api/devices/.+$"), "/api/devices/:id"),
    (re.compile(r"^/api/goals/\d+$"), "/api/goals/:id"),
)


def loggable_path(path: str) -> str:
    """접근 로그에 남길 경로. 프로세스 이름·사이트 도메인 같은 사용 식별자는 `:name` 같은 자리표시로 바꾼다.

    알 수 없는 경로는 `/api/...`가 아니면 그대로 두지 않고 `/other`로 적는다(모르는 경로에 식별자가 있어도 남기지 않는다).
    """
    for rule, shown in _LOG_PATH_RULES:
        if rule.match(path):
            return shown
    return path if path.startswith("/api/") and path.count("/") <= 3 else "/other"


# hub API의 영역들. 새 영역은 hub/routes/에 파일 하나(처리 함수 + 클래스의 ROUTES)를 만들고 **여기에만** 더한다 —
# 핸들러의 부모와 전체 경로 표가 모두 이 목록에서 나온다(한쪽만 잇다가 404나 500이 되지 않게).
AREAS: tuple[type[HandlerBase], ...] = (
    UsageRoutes,
    LaunchRoutes,
    GoalRoutes,
    AlertRoutes,
    TaskRoutes,
    ReportRoutes,
    AccountRoutes,
    SyncRoutes,
    DeviceRoutes,
    MailRoutes,
    AppRoutes,
    UiRoutes,
)

# 경로 → 처리 함수(영역 표의 합). 전체 일치로 비교하고 경로끼리 겹치지 않아 순서는 상관없다. 예상 못 한 예외는 _dispatch가 500으로 답한다.
# 영역의 표는 그 클래스에 직접 적힌 것만 읽는다(표를 빠뜨린 영역은 불러올 때 KeyError로 멈춘다).
_ROUTES: tuple[Route, ...] = tuple(route for area in AREAS for route in area.__dict__["ROUTES"])


def _find_route(method: str, path: str) -> tuple[Route | None, re.Match[str] | None]:
    """메서드와 경로에 맞는 경로 표의 줄. 없으면 (None, None) — 호출부가 404로 답한다."""
    for route in _ROUTES:
        if route.method == method and (match := route.path.fullmatch(path)):
            return route, match
    return None, None


class _Handler(*AREAS):
    """/api/* 요청을 집계 함수로 넘기고 JSON으로 응답한다. 그 밖의 GET은 빌드된 화면 파일이다."""

    # 요청을 읽는 소켓의 제한 시간. 본문을 끝까지 보내지 않고 연결만 열어 두는 클라이언트가 처리 스레드를
    # 무기한 붙잡지 못하게 한다(쓰기 응답이나 아이콘 전송에는 영향이 없다).
    timeout = 15
    # 응답의 Server 헤더. 창(desktop)이 8787에서 답한 것이 이 hub인지(다른 프로그램이 그 포트를 쓰는지) 이것으로 알아본다 — `common.ports.HUB_SERVER_NAME`.
    server_version = HUB_SERVER_NAME

    def version_string(self) -> str:
        """Server 헤더 값: hub의 이름만(파이썬 버전을 알리지 않는다)."""
        return self.server_version

    db_path: Path = DEFAULT_DB_PATH
    goals_db_path: Path = DEFAULT_GOALS_DB_PATH
    sync_db_path: Path = DEFAULT_SYNC_DB_PATH
    # 읽기·쓰기를 허용하는 UI의 origin(정확히 일치): hub 자신의 주소와 개발용 Vite. main()이 포트와 --allowed-origin에 맞춰 바꾼다.
    allowed_origins: frozenset[str] = frozenset(DEFAULT_ALLOWED_ORIGINS) | hub_origins(DEFAULT_PORT)
    icon_store: IconStore = IconStore(DEFAULT_ICON_CACHE_DIR)
    site_icon_store: SiteIconStore = SiteIconStore()
    # 로그인 상태·진행. `cloud`는 처음 계정 API가 불릴 때에야 불러온다(없거나 깨져도 hub의 나머지는 그대로 뜬다).
    account: AccountService = AccountService(create_cloud_ports)
    # 화면이 요청한 바깥 링크를 시스템 브라우저로 여는 함수(테스트가 바꾼다).
    link_opener = staticmethod(open_link)
    # 기록된 프로그램을 띄우는 함수(테스트가 바꾼다).
    program_starter: ProgramStarter = staticmethod(start_program)
    # 브라우저로 주소를 여는 함수(테스트가 바꾼다).
    site_starter: SiteStarter = staticmethod(start_site)
    # 사용자가 실행 목록에서 숨긴 이름들(데이터 폴더의 launch-hidden.json, 테스트가 바꾼다).
    hidden_launch: HiddenLaunchStore = HiddenLaunchStore(data_path(_APP_DIR, "launch-hidden.json"))
    # 새 버전 확인(docs/install-and-run.md 1단계). main()이 이 설치본의 것으로 바꾼다. 기본값은 개발 모양이라 확인하지 않는다.
    update_checker: UpdateChecker = default_checker(_APP_DIR)
    # 알림 에이전트의 박동 파일과, "오늘"을 정하는 지금 시각. 시각은 늘 **이 PC의 시간대**로 준다(오늘 0시를 이 PC의 시간대로 구한다). 테스트가 바꾼다.
    notifier_heartbeat: Path = notifier_heartbeat_path()
    local_now = staticmethod(lambda: datetime.now().astimezone())
    # hub가 내는 빌드된 화면(apps/ui/dist — 번들에서도 같은 자리다)과, "브라우저에서 열기"가 쓰는 기본 브라우저(테스트가 바꾼다).
    ui_dir: Path = DEFAULT_UI_DIR
    browser_opener = staticmethod(webbrowser.open)

    def do_OPTIONS(self) -> None:
        """CORS 사전 요청(preflight). 허용된 UI의 Origin에만 쓰기 메서드를 허용한다고 답한다."""
        if not self._host_is_local():
            return
        if self.headers.get("Origin", "") not in self.allowed_origins:
            self._send_error(403, api_error.FORBIDDEN, "허용되지 않은 출처예요.")
            return
        self.send_response(204)
        self._send_allowed_origin()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        """GET 요청을 경로 표(_ROUTES)에 따라 처리 함수로 넘긴다."""
        self._dispatch("GET")

    def do_POST(self) -> None:
        """POST 요청을 경로 표(_ROUTES)에 따라 처리 함수로 넘긴다."""
        self._dispatch("POST")

    def do_PUT(self) -> None:
        """PUT 요청을 경로 표(_ROUTES)에 따라 처리 함수로 넘긴다."""
        self._dispatch("PUT")

    def do_PATCH(self) -> None:
        """PATCH 요청을 경로 표(_ROUTES)에 따라 처리 함수로 넘긴다."""
        self._dispatch("PATCH")

    def do_DELETE(self) -> None:
        """DELETE 요청을 경로 표(_ROUTES)에 따라 처리 함수로 넘긴다."""
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        """모든 API 요청의 공통 입구: Host 검사 → 경로 표에서 처리 함수 찾기(없으면 404) → 처리 중 예상 못 한 예외는 500.

        처리 함수는 자기가 아는 실패(입력 오류·DB 문제·로그인 필요 등)를 스스로 응답한다. 여기서 잡는 것은 그 밖의 예외다 — 잡지 않으면
        BaseHTTPRequestHandler가 연결을 끊어 화면에는 원인 모를 연결 오류로 보이고, 콘솔 없는 hub에서는 원인도 남지 않는다.
        """
        self._response_started = False
        if not self._host_is_local():
            return
        parsed = urlparse(self.path)
        route, match = _find_route(method, parsed.path)
        if route is None:
            self._send_error(404, api_error.NOT_FOUND, UNKNOWN_REQUEST)
            return
        try:
            route.handle(self, match, parsed.query)
        except Exception:
            logger.exception("%s %s를 처리하다 예상하지 못한 오류가 났습니다.", method, loggable_path(parsed.path))
            if self._response_started:
                self.close_connection = True  # 응답을 이미 보내기 시작했다 — 덧붙이지 않고 연결을 닫는다
            else:
                self._send_error(500, api_error.INTERNAL, "요청을 처리하지 못했어요.")


    # --- 보고서 메일 구독(서버가 보낸다 — docs/server.md) ---


    # --- 새 버전 확인(docs/install-and-run.md) ---


    def finish(self) -> None:
        """응답을 다 보낸 뒤, 연결을 닫기 전에 아직 읽지 않은 요청 본문을 받아 버린다.

        쓰기 요청을 본문을 읽기 전에 거절하면(허용되지 않은 출처 등) 본문이 소켓에 남는다. Windows는 읽지 않은 데이터가 남은 소켓을 닫을 때 연결을 강제로
        끊어(RST) 버려, 클라이언트는 이미 보낸 응답(403 등) 대신 "연결이 끊겼다"를 본다(CI에서 계정 삭제 시험이 가끔 이렇게 실패했다). 본문이 있던 요청만
        쓰기 쪽을 먼저 닫고(응답은 끝났다고 알린다) 남은 것을 잠깐 받아 버린다.
        """
        super().finish()
        if _declared_body_length(getattr(self, "headers", None)) > 0:
            _discard_unread_input(self.connection)

    def log_request(self, code: object = "-", size: object = "-") -> None:
        """요청 한 줄을 hub 로그에 남긴다: 메서드, 경로, 상태 코드만. 쿼리(이메일·세션 키)와 본문은 남기지 않는다."""
        logger.info("%s %s -> %s", self.command, loggable_path(urlsplit(self.path).path), code)

    def log_message(self, log_format: str, *args: object) -> None:
        pass  # 기본 동작(stderr에 접근 로그 출력)을 끈다.


# 응답 뒤에 남은 요청 본문을 받아 버릴 때의 한도. 이보다 크거나 늦게 오면 기다리지 않고 닫는다(그때는 클라이언트가 연결 오류를 볼 수 있다).
_DISCARD_MAX_BYTES = 1024 * 1024
_DISCARD_MAX_SECONDS = 1.0


def _declared_body_length(headers: object) -> int:
    """요청이 밝힌 본문 길이(Content-Length). 없거나 읽을 수 없으면 0."""
    try:
        return max(0, int(headers.get("Content-Length", "0")))  # type: ignore[union-attr]
    except (AttributeError, TypeError, ValueError):
        return 0


def _discard_unread_input(connection: socket.socket) -> None:
    """응답을 마친 연결에서 클라이언트가 아직 보내는 것을 한도 안에서 받아 버린다(그다음 닫아도 연결이 강제로 끊기지 않게). 실패해도 조용히 넘어간다."""
    deadline = time.monotonic() + _DISCARD_MAX_SECONDS
    received = 0
    try:
        connection.shutdown(socket.SHUT_WR)
        while received < _DISCARD_MAX_BYTES:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            connection.settimeout(remaining)
            chunk = connection.recv(65536)
            if not chunk:
                return  # 클라이언트가 다 보내고 닫았다
            received += len(chunk)
    except OSError:
        return


def main() -> None:
    """CLI 인자(`--port`, `--db-path`)를 파싱해서 lock을 잡고 API 서버를 띄운다."""
    parser = argparse.ArgumentParser(description="whatever.log 집계 API 서버")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--goals-db-path", type=Path, default=DEFAULT_GOALS_DB_PATH)
    parser.add_argument("--sync-db-path", type=Path, default=DEFAULT_SYNC_DB_PATH, help="동기화 에이전트의 sync.db(이 PC의 기기 ID를 읽기 전용으로 확인한다)")
    parser.add_argument(
        "--allowed-origin",
        action="append",
        type=parse_origin,
        help="hub 자신의 주소 밖에 읽기·쓰기를 허용할 UI의 origin(여러 번 줄 수 있다). 주면 기본값(개발용 저장소에서는 Vite dev server, 릴리스 번들에서는 없음)을 대체한다.",
    )
    args = parser.parse_args()

    configure_logging(logger, DEFAULT_LOG_PATH)
    keep_trimmed()  # 쉬는 시간이 긴 백그라운드 프로세스 — 안 쓰는 물리 메모리를 돌려준다(common.memory)

    try:
        lock = acquire_lock(_lock_path_for_port(args.port))
    except AlreadyRunningError:
        logger.exception("시작하지 못했습니다.")
        sys.exit(EXIT_ALREADY_RUNNING)

    try:
        # 이전 실행이 비정상 종료하며 남긴 즐겨찾기 아이콘 복사본(방문 주소가 들어 있다)을 지운다.
        # 중복 실행 lock을 잡은 뒤, 이 프로세스가 작업 폴더를 만들기 전에 한 번만 한다.
        remove_stale_work_dirs(WORK_DIR_PREFIX)
        _Handler.db_path = args.db_path
        _Handler.goals_db_path = args.goals_db_path
        _Handler.sync_db_path = args.sync_db_path
        extra_origins = args.allowed_origin or default_allowed_origins(bundled=bundle_info() is not None)
        _Handler.allowed_origins = frozenset(extra_origins) | hub_origins(args.port)
        logger.info("포트 %d에서 집계 API를 시작합니다. DB: %s", args.port, args.db_path)
        try:
            server = ThreadingHTTPServer(("127.0.0.1", args.port), _Handler)
        except OSError:
            # 다른 프로그램이 이 포트를 쓰고 있다(대부분). 창은 이때 사용자에게 알린다(desktop). supervisor는 크래시로 보고 몇 번 다시 시도한다.
            logger.exception("포트 %d를 열지 못했습니다. 다른 프로그램이 이 포트를 쓰고 있을 수 있습니다.", args.port)
            raise
        server.serve_forever()
    finally:
        lock.release()


if __name__ == "__main__":
    main()
