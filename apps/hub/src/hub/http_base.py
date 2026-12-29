"""hub 핸들러의 공통 바탕: 경로 표의 줄(`Route`), 응답 도우미, 쓰기 요청 검사, 여러 영역이 함께 읽는 기록 DB.

영역별 처리 함수(`hub.routes.*`)는 `HandlerBase`를 물려받아 이것들만 쓴다. 설정 값(DB 경로·허용 출처·저장소 등)의 기본값은
`__main__`의 `_Handler`가 정한다(경로 기본값을 그 모듈에서 정해야 `common.paths` 시험이 다시 불러와 확인할 수 있다)."""

import json
import logging
import re
import sqlite3
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from datetime import datetime
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aggregation.range import (
    is_missing_site_schema,
)
from common import api_error
from common.updates import UpdateChecker

from hub.account_service import (
    AccountService,
)
from hub.goals_service import (
    BadRequest,
    check_write_origin,
    is_local_host,
    read_json_object,
    reject_body,
)
from hub.icons import IconStore
from hub.process_launch import (
    HiddenLaunchStore,
    ProgramStarter,
    SiteStarter,
)
from hub.site_icons import SiteIconStore

logger = logging.getLogger("hub")

# 화면(apps/ui)은 이 hub가 내는 주소(`http://127.0.0.1:8787/`)에서 앱 창과 브라우저 탭으로 열린다. 응답에는
# 프로세스별 사용 시간(개인 활동 정보)이 들어 있어서, Access-Control-Allow-Origin을 와일드카드(*)로 열면 사용자가
# 띄워둔 아무 웹사이트나 이 API를 fetch해서 읽어갈 수 있다 — 127.0.0.1에만 바인딩한 것만으로는 그걸 막지 못한다
# (브라우저의 로컬 네트워크 접근 제한에 기대지 않는다). 요청의 Origin이 허용 목록에 **정확히** 있을 때만 그 origin을
# 그대로 돌려줘서 허용한다. 목록은 hub 자신의 주소(`hub_origins` — `localhost`로 연 탭도 같은 hub다)와, 개발할 때의
# Vite dev server(5173, `--allowed-origin`으로 바꿀 수 있다 — 릴리스 번들에서는 빼서 hub 자신뿐)다. "아무 localhost 포트"를 허용하지 않으므로,
# 이 PC에서 도는 다른 로컬 웹 서버의 페이지는 읽지도 쓰지도 못한다.
DEFAULT_ALLOWED_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")


def default_allowed_origins(*, bundled: bool) -> frozenset[str]:
    """`--allowed-origin`을 주지 않았을 때 hub 자신 밖에 더 허용할 origin.

    개발용 저장소에서는 Vite dev server(5173)를 허용하고, 사용자에게 배포한 릴리스 번들에서는 아무것도 더하지 않는다 —
    hub가 로그인 때부터 늘 떠 있으니, 번들에서도 5173을 열어 두면 같은 PC의 다른 개발 서버(다른 프로젝트의 Vite 등)가 기록을 읽고 목표를 고칠 수 있다.
    """
    return frozenset() if bundled else frozenset(DEFAULT_ALLOWED_ORIGINS)


def hub_origins(port: int) -> frozenset[str]:
    """hub 자신이 내는 화면의 origin들. 화면이 이 hub에서 열리므로 늘 허용한다."""
    return frozenset({f"http://127.0.0.1:{port}", f"http://localhost:{port}"})


def is_trusted_page(referer: str, allowed_origins: Collection[str] = DEFAULT_ALLOWED_ORIGINS) -> bool:
    """아이콘 요청을 보낸 페이지(Referer)가 우리 UI인지.

    아이콘은 <img>로 불려서 CORS 검사를 받지 않는다. 방문 중인 아무 웹페이지가 이 주소들을
    <img>로 불러 보고 onload/onerror로 "기록된 프로세스·사이트인지"를 알아낼 수 있다. 그래서
    UI(허용된 origin)가 보낸 요청에만 응답하고, 그 밖에는 기록 여부와 무관하게 똑같은 답(404)을
    준다. Referer는 다른 사이트가 꾸며 낼 수 없고, 빼 버리면 거부될 뿐이라 정보가 새지 않는다.
    """
    parts = urlsplit(referer)
    return f"{parts.scheme}://{parts.netloc}" in allowed_origins


# 화면이 그대로 보이는 실패 문장(해요체 — docs/architecture.md "API 에러 형식"). 여러 경로가 같이 쓰는 것만 여기 둔다.
RECORDS_UNAVAILABLE = "사용 기록을 읽지 못했어요. 잠시 뒤 다시 시도해 주세요."
DATA_UNAVAILABLE = "저장된 내용을 읽거나 쓰지 못했어요. 잠시 뒤 다시 시도해 주세요."
GOAL_NOT_FOUND = "목표가 없어요. 그사이 지워졌을 수 있어요."
ALERT_NOT_FOUND = "알림이 없어요. 그사이 지워졌을 수 있어요."
#: hub가 모르는 주소·방법. 화면이 hub보다 새 버전일 때(앱을 업데이트했는데 hub가 옛 프로세스로 떠 있을 때) 주로 생긴다.
UNKNOWN_REQUEST = "화면 서버가 모르는 요청이에요. whatever.log를 완전히 종료했다가 다시 실행해 주세요."



@dataclass(frozen=True)
class Route:
    """hub API의 경로 하나: 메서드, 경로(전체 일치), 처리 함수(핸들러, 경로 일치 결과, 쿼리 문자열을 받는다), 성공할 때 답하는 JSON의 모양."""

    method: str
    path: re.Pattern[str]
    # 받는 것은 영역들을 모은 핸들러(`__main__._Handler`)다 — 처리 함수가 영역 클래스의 메서드라 HandlerBase로는 적을 수 없다.
    handle: Callable[[Any, re.Match[str], str], None]
    # 2xx로 답하는 JSON의 모양(`hubapi.shapes`, 화면의 TS 선언이 여기서 만들어진다). 본문이 없거나 JSON이 아니면(204, 화면 파일, 아이콘) None.
    # 기본값을 두지 않는다 — 새 경로는 무엇을 답하는지 정해야 한다. hub의 시험이 실제 응답을 이 모양과 견준다.
    answers: object = field(kw_only=True)


def exact(path: str) -> re.Pattern[str]:
    return re.compile(re.escape(path))


def rest_of(prefix: str) -> re.Pattern[str]:
    """`prefix` 뒤의 나머지 전부(빈 값·`/` 포함)를 첫 묶음으로 잡는다 — 아이콘 이름처럼 경로에 실린 값."""
    return re.compile(re.escape(prefix) + "(.*)", re.DOTALL)


class HandlerBase(BaseHTTPRequestHandler):
    """hub 핸들러의 공통 바탕(응답·검사·공용 읽기). 설정 값은 `__main__._Handler`가 채운다."""

    # 설정 칸: 여기에는 타입만, **기본값은 `__main__._Handler`**에 둔다(영역 파일이 `__main__`을 불러오지 않게).
    # 새 설정은 두 곳에 함께 더한다 — 기본값을 빠뜨리면 처음 쓰는 요청에서 AttributeError(500)가 난다.

    db_path: Path
    goals_db_path: Path
    sync_db_path: Path
    allowed_origins: frozenset[str]
    icon_store: IconStore
    site_icon_store: SiteIconStore
    account: AccountService
    link_opener: Callable[[str], str]
    program_starter: ProgramStarter
    site_starter: SiteStarter
    hidden_launch: HiddenLaunchStore
    update_checker: UpdateChecker
    notifier_heartbeat: Path
    ui_dir: Path
    browser_opener: Callable[[str], object]
    local_now: Callable[[], datetime]

    # 이 요청에 응답을 보내기 시작했는가(최상위 안전망이 응답을 두 번 보내지 않게). _dispatch가 요청마다 되돌린다.
    _response_started = False

    def send_response(self, code: int, message: str | None = None) -> None:
        """응답 시작을 기록해 두고 보낸다(_dispatch의 안전망이 이미 응답한 요청에 500을 덧붙이지 않게)."""
        self._response_started = True
        super().send_response(code, message)

    def _send_allowed_origin(self) -> None:
        """요청의 Origin이 허용 목록에 **정확히** 있을 때만 그 origin을 CORS 헤더로 돌려준다(DEFAULT_ALLOWED_ORIGINS 위의 설명)."""
        origin = self.headers.get("Origin", "")
        if origin in self.allowed_origins:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

    def _send_json(self, status: int, payload: dict, extra_headers: dict[str, str] | None = None) -> None:
        """JSON 응답. 허용된 UI의 요청이면 CORS 헤더를 붙인다."""
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self._send_allowed_origin()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, status: int, code: str, message: str, extra_headers: dict[str, str] | None = None) -> None:
        """에러 응답(본문은 common.api_error 형식). 사람이 읽는 `message`에 내부 경로·스택을 싣지 않는다."""
        self._send_json(status, api_error.error_body(code, message), extra_headers)

    def _send_empty(self, status: int) -> None:
        """본문 없는 응답(삭제 성공 등). CORS 헤더는 _send_json과 같은 규칙이다."""
        self.send_response(status)
        self._send_allowed_origin()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _host_is_local(self) -> bool:
        """Host 헤더가 로컬 주소가 아니면 403으로 거부한다(모든 요청에 적용 — DNS 리바인딩 방어)."""
        if is_local_host(self.headers.get("Host", "")):
            return True
        self._send_error(403, api_error.FORBIDDEN, "허용되지 않은 호스트예요.")
        return False

    def _send_bad_request(self, error: BadRequest) -> None:
        """BadRequest를 api_error 응답으로."""
        self._send_error(error.status, error.code, error.message)

    def _send_unavailable(self, what: str, error: Exception) -> None:
        """DB를 못 읽거나 쓸 때 503. 원인은 로그에만 남긴다."""
        logger.error("%s를 열지 못했습니다: %s", what, error)
        self._send_error(503, api_error.UNAVAILABLE, DATA_UNAVAILABLE)

    def _check_write(self, *, json_body: bool) -> dict | None:
        """쓰기 요청의 출처·본문 형식을 검사한다. 통과하면 본문(없는 요청이면 빈 dict), 아니면 응답을 보내고 None."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            if not json_body:
                reject_body(self.headers)
                return {}
            return read_json_object(self.headers, self.rfile)
        except BadRequest as error:
            self._send_bad_request(error)
            return None

    def _not_found(self, message: str) -> None:
        """찾는 것이 없을 때 404. message는 화면이 그대로 보이는 문장이다(아래 *_NOT_FOUND)."""
        self._send_error(404, api_error.NOT_FOUND, message)

    def _recorded_process_names(self) -> list[str] | None:
        """recorder가 기록한 프로세스 이름들. DB를 못 읽으면 503을 보내고 None."""
        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                return [row[0] for row in conn.execute("SELECT name FROM processes")]
            finally:
                conn.close()
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return None

    def _recorded_sites(self) -> set[tuple[str, str]] | None:
        """recorder가 기록한 (브라우저 프로세스 이름, 도메인) 쌍들. DB를 못 읽으면 503을 보내고 None.

        사이트 컬럼이 생기기 전의 옛 DB는 hub가 고치지 않고(읽기 전용) 빈 집합으로 본다.
        """
        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                # 먼저 (프로세스 id, 사이트 id) 쌍만 중복 없이 뽑고(recorder가 만든 복합 인덱스로 인덱스만 읽는다),
                # 그 적은 수의 쌍에만 이름을 붙인다. 틱 전체에 조인한 뒤 중복을 제거하지 않는다.
                rows = conn.execute(
                    "SELECT p.name, s.domain FROM ("
                    "  SELECT DISTINCT foreground_process_id, foreground_site_id FROM ticks "
                    "  WHERE foreground_site_id IS NOT NULL AND foreground_process_id IS NOT NULL"
                    ") pairs "
                    "JOIN sites s ON s.id = pairs.foreground_site_id "
                    "JOIN processes p ON p.id = pairs.foreground_process_id"
                ).fetchall()
            finally:
                conn.close()
        except sqlite3.OperationalError as error:
            if is_missing_site_schema(error):
                return set()
            self._send_unavailable("집계 DB", error)
            return None
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return None
        return {(browser, domain) for browser, domain in rows}

