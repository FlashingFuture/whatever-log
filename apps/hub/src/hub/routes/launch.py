"""hub API: 화면에서 바로 실행하기와 연결한 사이트 열기 — `/api/processes/launchable`·`/api/processes/<이름>/launch`·`/launch-visibility`·`/api/sites/open`.

처리 함수와 경로 표(클래스의 `ROUTES`) — `LaunchRoutes`). `__main__`의 `_Handler`가 영역들을 모아 하나의 핸들러로 쓴다(docs/hub.md)."""

import re
import sqlite3
from typing import ClassVar
from urllib.parse import unquote

from common import api_error
from hubapi import shapes
from goals import (
    GoalStore,
    SchemaVersionError,
    is_valid_domain,
    is_valid_process_name,
    site_key,
)

from hub.http_base import HandlerBase, Route, exact, logger
from hub.process_launch import (
    is_launchable,
    launchable_names,
    recorded_exe_paths,
    site_url,
    split_by_hidden,
)


class LaunchRoutes(HandlerBase):
    """화면에서 바로 실행하기와 연결한 사이트 열기의 처리 함수."""

    def _get_launchable(self) -> None:
        """GET /api/processes/launchable — 화면에서 실행할 수 있는 프로세스 이름들(`processes`)과 그중 사용자가 숨긴 것(`hidden`).

        화면은 `processes`에 있는 항목에만 실행 단추를 그리고, 숨긴 프로세스의 상세 화면에는 "다시 보이기"를 둔다.
        """
        try:
            paths = recorded_exe_paths(self.db_path)
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return
        shown, hidden = split_by_hidden(launchable_names(paths), self.hidden_launch.names())
        self._send_json(200, {"processes": shown, "hidden": hidden})

    def _set_launch_visibility(self, name: str) -> None:
        """POST /api/processes/<이름>/launch-visibility {"hidden": bool} — 이 프로세스를 실행 목록에서 숨기거나 다시 보이게 한다(이 PC에만 저장).

        실행 단추만 숨긴다 — 기록·집계·목표 연결에는 영향이 없다. 저장하지 못하면 503(바뀐 것처럼 답하지 않는다).
        """
        body = self._check_write(json_body=True)
        if body is None:
            return
        if set(body) != {"hidden"} or not isinstance(body["hidden"], bool):
            self._send_error(400, api_error.INVALID_REQUEST, "hidden(true/false) 칸 하나만 보내야 해요.")
            return
        if not is_valid_process_name(name):
            self._send_error(400, api_error.INVALID_REQUEST, "프로그램 이름이 올바르지 않아요.")
            return
        try:
            self.hidden_launch.set_hidden(name, body["hidden"])
        except ValueError as error:
            self._send_error(400, api_error.INVALID_REQUEST, str(error))
            return
        except OSError as error:
            logger.warning("실행 목록 숨김을 저장하지 못했습니다: %s", type(error).__name__)
            self._send_error(503, api_error.UNAVAILABLE, "설정을 저장하지 못했어요.")
            return
        self._send_empty(204)

    def _launch_process(self, name: str) -> None:
        """POST /api/processes/<이름>/launch — recorder가 기록한 그 이름의 프로그램을 띄운다(본문 없음).

        경로는 받지 않는다. 기록이 없거나 실행할 수 없는 것(process_launch.is_launchable)은 404, 띄우지 못하면 503이다. 쓰기 요청과 같은 보호(허용된 Origin,
        본문 없음)를 받는다 — 다른 웹페이지가 이 PC의 프로그램을 띄우지 못하게.
        """
        if self._check_write(json_body=False) is None:
            return
        try:
            paths = recorded_exe_paths(self.db_path)
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return
        exe_path = paths.get(name)
        if not is_launchable(name, exe_path):
            self._send_error(404, api_error.NOT_FOUND, "실행할 수 없는 프로그램이에요.")
            return
        try:
            self.program_starter(exe_path)
        except OSError as error:
            logger.warning("프로그램을 띄우지 못했습니다: %s", type(error).__name__)
            self._send_error(503, api_error.UNAVAILABLE, "프로그램을 실행하지 못했어요.")
            return
        logger.info("화면의 요청으로 프로그램을 띄웠습니다.")
        self._send_empty(204)

    def _open_site(self) -> None:
        """POST /api/sites/open {"browser", "domain"} — 목표에 연결한 사이트를 그 브라우저로 연다(`https://<도메인>/`).

        주소도 경로도 받지 않는다. 어느 목표에든 연결한 (브라우저, 도메인)이고 그 브라우저가 실행할 수 있는 것(process_launch.is_launchable)일 때만 열고,
        아니면 404, 띄우지 못하면 503이다. 쓰기 요청과 같은 보호(허용된 Origin, JSON 본문)를 받는다 — 다른 웹페이지가 이 PC의 브라우저로 아무 주소나 열지 못하게.
        """
        body = self._check_write(json_body=True)
        if body is None:
            return
        browser, domain = body.get("browser"), body.get("domain")
        if set(body) != {"browser", "domain"} or not is_valid_process_name(browser) or not is_valid_domain(domain):
            self._send_error(400, api_error.INVALID_REQUEST, "browser(브라우저 이름)와 domain(도메인) 칸만 보내야 해요.")
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                goals = store.list_goals()
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        wanted = site_key(browser, domain)
        if not any(site_key(site.browser, site.domain) == wanted for goal in goals for site in goal.sites):
            self._send_error(404, api_error.NOT_FOUND, "목표에 연결한 사이트가 아니에요.")
            return
        try:
            paths = recorded_exe_paths(self.db_path)
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return
        exe_path = paths.get(browser)
        if not is_launchable(browser, exe_path):
            self._send_error(404, api_error.NOT_FOUND, "열 수 없는 브라우저예요.")
            return
        try:
            self.site_starter(exe_path, site_url(domain))
        except OSError as error:
            logger.warning("사이트를 열지 못했습니다: %s", type(error).__name__)
            self._send_error(503, api_error.UNAVAILABLE, "사이트를 열지 못했어요.")
            return
        logger.info("화면의 요청으로 사이트를 열었습니다.")  # 도메인은 남기지 않는다(로그에 방문 기록을 남기지 않게)
        self._send_empty(204)

    # 이 영역의 경로 → 처리 함수(전체 일치). 처리 함수는 자기가 아는 실패를 스스로 응답한다. `__main__`이 영역마다 이 표를 모은다.
    ROUTES: ClassVar[tuple[Route, ...]] = (
        # 화면에서 바로 실행하기: 실행할 수 있는 이름들, 실행(이름만 받는다 — process_launch)
        Route("GET", exact("/api/processes/launchable"), lambda h, m, q: h._get_launchable(), answers=shapes.Launchable),
        Route("POST", re.compile(r"/api/processes/(.*)/launch", re.DOTALL), lambda h, m, q: h._launch_process(unquote(m[1])), answers=None),
        Route(
            "POST",
            re.compile(r"/api/processes/(.*)/launch-visibility", re.DOTALL),
            lambda h, m, q: h._set_launch_visibility(unquote(m[1])),
            answers=None,
        ),
        # 목표에 연결한 사이트를 그 브라우저로 열기(브라우저 이름과 도메인만 받는다 — 연결한 것만 연다)
        Route("POST", exact("/api/sites/open"), lambda h, m, q: h._open_site(), answers=None),
    )
