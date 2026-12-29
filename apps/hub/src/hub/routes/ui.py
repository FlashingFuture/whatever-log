"""hub가 내는 화면 파일: `/api/`가 아닌 GET 경로 전부(`/`, `/assets/...`).

처리 함수와 경로 표(클래스의 `ROUTES`) — `UiRoutes`). `__main__`의 `_Handler`가 영역들을 모아 하나의 핸들러로 쓴다(docs/hub.md).
파일 찾기·형식·캐시 규칙은 `hub.ui_files`."""

import re
from typing import ClassVar

from common import api_error
from hubapi import shapes

from hub.http_base import HandlerBase, Route
from hub.ui_files import INDEX, find_ui_file


class UiRoutes(HandlerBase):
    """빌드된 화면 파일을 내주는 처리 함수."""

    def _send_ui_file(self, url_path: str) -> None:
        """GET /<화면 파일> — dist 안의 파일을 낸다. 화면이 빌드되지 않아 첫 화면(index.html)이 없으면 503, 그 밖에 없는 파일이면 404.

        다른 웹 페이지가 이 화면을 프레임에 넣어 사용자의 클릭을 가로채지 못하게(클릭재킹) 프레임 안에서는 열리지 않게 한다.
        CORS 헤더는 붙이지 않는다 — 화면은 같은 주소에서 열려 필요 없고, 다른 웹 페이지가 내용을 읽을 이유도 없다.
        """
        found = find_ui_file(self.ui_dir, url_path)
        if found is None:
            if url_path in ("/", f"/{INDEX}") and not (self.ui_dir / INDEX).is_file():
                self._send_error(503, api_error.UNAVAILABLE, "화면 파일이 없어요. 화면을 빌드한 뒤 다시 열어 주세요.")
            else:
                self._not_found("없는 화면 파일이에요.")
            return
        body = found.path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", found.content_type)
        self.send_header("Cache-Control", found.cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    ROUTES: ClassVar[tuple[Route, ...]] = (
        # `/api`로 시작하지 않는 GET 경로는 모두 화면 파일이다(API 경로와 겹치지 않는다).
        Route("GET", re.compile(r"/(?!api(?:/|$)).*", re.DOTALL), lambda h, m, q: h._send_ui_file(m[0]), answers=None),
    )
