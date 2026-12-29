"""hub API: 새 버전 확인과 바깥 링크 열기 — `/api/update`·`/api/update/check`·`/api/update/settings`·`/api/links/open`·`/api/app/open-in-browser`.

처리 함수와 경로 표(클래스의 `ROUTES`) — `AppRoutes`). `__main__`의 `_Handler`가 영역들을 모아 하나의 핸들러로 쓴다(docs/hub.md)."""


from typing import ClassVar

from common import api_error
from hubapi import shapes
from common.updates import UpdateSettingsFailed

from hub.external_links import LINK_FAILED, LINK_OPENED, LINKS
from hub.goals_service import (
    BadRequest,
    check_write_origin,
    read_json_object,
)
from hub.http_base import HandlerBase, Route, exact
from hub.ui_files import page_url


class AppRoutes(HandlerBase):
    """새 버전 확인과 바깥 링크 열기의 처리 함수."""

    def _check_update(self) -> None:
        """POST /api/update/check — 하루를 기다리지 않고 지금 GitHub에 묻는다("지금 확인")."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        self._send_json(200, self.update_checker.state(force=True))

    def _set_update_settings(self) -> None:
        """POST /api/update/settings {"enabled": bool} 또는 {"dismissed": "<버전>"} — 새 버전 확인을 켜고 끄거나, 그 버전을 "나중에"로 넘긴다.
        저장하지 못하면 503(바뀐 것처럼 답하지 않는다)."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            body = read_json_object(self.headers, self.rfile)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        enabled = set(body) == {"enabled"} and isinstance(body["enabled"], bool)
        dismissed = set(body) == {"dismissed"} and isinstance(body["dismissed"], str) and len(body["dismissed"]) <= 64
        if not (enabled or dismissed):
            self._send_error(400, api_error.INVALID_REQUEST, "enabled(true/false) 또는 dismissed(버전) 하나만 보내야 해요.")
            return
        try:
            state = (
                self.update_checker.set_enabled(body["enabled"])
                if enabled
                else self.update_checker.dismiss(body["dismissed"])
            )
        except ValueError:
            self._send_error(400, api_error.INVALID_REQUEST, "dismissed는 버전이어야 해요.")
            return
        except UpdateSettingsFailed as error:
            self._send_error(503, api_error.UNAVAILABLE, str(error))
            return
        self._send_json(200, state)

    def _update_download_url(self) -> str:
        """"받기"가 열 주소: 알고 있는 새 버전의 설치 프로그램(없으면 그 릴리스 페이지, 새 버전이 없으면 목록)."""
        latest = self.update_checker.state()["latest"]
        return latest["download_url"] if latest else LINKS["releases"]

    def _open_link(self) -> None:
        """POST /api/links/open {"link"} — 고정된 목록의 바깥 링크를 시스템 브라우저로 연다."""
        body = self._check_write(json_body=True)
        if body is None:
            return
        link = body.get("link")
        if set(body) != {"link"} or not isinstance(link, str):
            self._send_error(400, api_error.INVALID_REQUEST, "link 칸 하나만 보내야 해요.")
            return
        outcome = self.link_opener(link, update_url=self._update_download_url)
        if outcome == LINK_OPENED:
            self._send_empty(204)
        elif outcome == LINK_FAILED:
            # 화면이 직접 열기를 시도할 수 있게 실패를 알린다(204로 답하면 열린 줄 안다).
            self._send_error(503, api_error.UNAVAILABLE, "브라우저를 열지 못했어요.")
        else:
            self._send_error(400, api_error.INVALID_REQUEST, "열 수 없는 링크예요.")

    def _open_in_browser(self) -> None:
        """POST /api/app/open-in-browser {"route"} — 앱 창의 지금 화면을 같은 주소(hub)로 기본 브라우저에서 연다(메뉴의 "브라우저에서 열기").

        여는 주소는 이 hub의 주소뿐이고 화면 주소(해시)만 받는다 — 화면이 임의의 주소를 열게 하지 않는다.
        """
        body = self._check_write(json_body=True)
        if body is None:
            return
        route = body.get("route")
        url = page_url(self.server.server_address[1], route) if set(body) == {"route"} and isinstance(route, str) else None
        if url is None:
            self._send_error(400, api_error.INVALID_REQUEST, "route(화면 주소, `#/`로 시작) 칸 하나만 보내야 해요.")
            return
        try:
            opened = self.browser_opener(url)
        except Exception:  # 브라우저 실행기 자체가 실패해도 hub가 오류로 끊기지 않게
            opened = False
        if opened:
            self._send_empty(204)
        else:
            self._send_error(503, api_error.UNAVAILABLE, "브라우저를 열지 못했어요.")

    # 이 영역의 경로 → 처리 함수(전체 일치). 처리 함수는 자기가 아는 실패를 스스로 응답한다. `__main__`이 영역마다 이 표를 모은다.
    ROUTES: ClassVar[tuple[Route, ...]] = (
        # 새 버전 알림과 바깥 링크 열기
        Route("GET", exact("/api/update"), lambda h, m, q: h._send_json(200, h.update_checker.state()), answers=shapes.UpdateState),
        Route("POST", exact("/api/update/check"), lambda h, m, q: h._check_update(), answers=shapes.UpdateState),
        Route("POST", exact("/api/update/settings"), lambda h, m, q: h._set_update_settings(), answers=shapes.UpdateState),
        Route("POST", exact("/api/links/open"), lambda h, m, q: h._open_link(), answers=None),
        Route("POST", exact("/api/app/open-in-browser"), lambda h, m, q: h._open_in_browser(), answers=None),
    )
