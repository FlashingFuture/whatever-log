"""hub API: 사용량·아이콘·기록된 대상(프로세스·사이트) — `/api/usage`·`/api/processes`·`/api/sites`·`/api/browsers`·`/api/icons`·`/api/site-icons`·`/api/tracked-sites`.

처리 함수와 경로 표(클래스의 `ROUTES`) — `UsageRoutes`). `__main__`의 `_Handler`가 영역들을 모아 하나의 핸들러로 쓴다(docs/hub.md)."""

import re
import sqlite3
from typing import ClassVar
from urllib.parse import parse_qs, unquote

from aggregation.range import (
    is_missing_site_schema,
    process_usage_by_bucket,
    site_usage_by_range,
    usage_by_range,
)
from chromium.browsers import BROWSERS
from common import api_error
from hubapi import shapes
from goals import (
    is_valid_domain,
    is_valid_process_name,
)

from hub.http_base import RECORDS_UNAVAILABLE, HandlerBase, Route, exact, is_trusted_page, logger, rest_of
from hub.query_params import usage_bounds, usage_edges
from hub.site_icons import SITE_ICON_TTL_SECONDS

# 아이콘은 키(경로+수정시각)가 바뀌어야 내용이 바뀐다 — 캐시 키가 ETag라 오래
# 캐시해도 안전하고, 만료돼도 If-None-Match로 304만 받으면 된다.
_ICON_MAX_AGE_SECONDS = 24 * 60 * 60

# 없음은 recorder가 나중에 경로를 채울 수도 있으니 짧게만 기억한다.
_ICON_MISSING_MAX_AGE_SECONDS = 5 * 60


class UsageRoutes(HandlerBase):
    """사용량·아이콘·기록된 대상(프로세스·사이트)의 처리 함수."""

    def _get_tracked_processes(self) -> None:
        """추적된(기록된) 프로세스 중 목표에 연결할 수 있는 이름들 — 연결 화면의 선택 목록.

        목표 입력 검증과 같은 규칙(is_valid_process_name)으로 거르므로, 목록에 있는 이름은 연결하면 거부되지
        않는다(설치 도구의 `.tmp` 같은 것은 빠진다).
        """
        names = self._recorded_process_names()
        if names is None:
            return
        linkable = sorted((n for n in names if is_valid_process_name(n)), key=str.casefold)
        self._send_json(200, {"processes": linkable})

    def _get_tracked_sites(self) -> None:
        """추적된 브라우저 사이트 중 목표에 연결할 수 있는 (브라우저, 도메인)들 — 연결 화면의 선택 목록.

        목표 입력 검증과 같은 규칙으로 거른다(지원하는 브라우저, 올바른 도메인). 브라우저 이름 순, 그 안에서 도메인 순이다.
        """
        recorded = self._recorded_sites()
        if recorded is None:
            return
        browsers = {browser.process_name for browser in BROWSERS}
        linkable = sorted(
            (
                (browser, domain)
                for browser, domain in recorded
                if browser in browsers and is_valid_domain(domain)
            ),
            key=lambda pair: (pair[0].casefold(), pair[1]),
        )
        self._send_json(
            200, {"sites": [{"browser": browser, "domain": domain} for browser, domain in linkable]}
        )

    def _get_usage(self, raw_query: str) -> None:
        """읽기 전용(mode=ro)으로 연다 — hub는 조회만 하는 쪽이라 쓰기 가능한
        연결을 열어둘 이유가 없고, recorder가 쓰는 도중에도 안전하게 읽을 수
        있다(WAL 모드). DB가 아직 없거나(recorder가 한 번도 안 돈 경우) 읽는
        중 문제가 생기면, 응답 없이 연결이 끊기는 대신 503으로 알린다.
        """
        try:
            start, end = usage_bounds(parse_qs(raw_query))
        except ValueError as exc:
            self._send_error(400, api_error.INVALID_REQUEST, str(exc))
            return

        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                payload = usage_by_range(conn, start, end)
            finally:
                conn.close()
        except sqlite3.Error:
            logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
            self._send_error(503, api_error.UNAVAILABLE, RECORDS_UNAVAILABLE)
            return

        self._send_json(200, payload)

    def _get_browsers(self) -> None:
        """사이트(도메인)를 기록하는 브라우저 프로세스 이름 목록.

        화면이 어느 프로세스의 상세에 사이트 목록을 붙일지 알려고 쓴다. 목록의 원본은
        chromium.browsers(recorder가 쓰는 것과 같은 표)라서, 화면이 자기 목록을 따로 들고 있다가
        서로 어긋나는 일이 없다. 기록된 데이터가 아니라 지원 범위라 DB를 읽지 않고, 민감하지 않아
        아이콘처럼 요청한 페이지를 따지지 않는다.
        """
        self._send_json(200, {"browsers": [browser.process_name for browser in BROWSERS]})

    def _get_site_usage(self, raw_query: str) -> None:
        """구간의 사이트(도메인)별 사용 시간(브라우저 상세 화면의 사이트 목록용).

        process 쿼리 파라미터가 어느 브라우저의 사용 시간인지 정한다.

        사이트 컬럼이 생기기 전의 옛 DB는 hub가 고치지 않고(읽기 전용) 빈 목록으로 답한다.
        """
        query = parse_qs(raw_query)
        try:
            start, end = usage_bounds(query)
            process = query.get("process", [""])[0]
            if not process:
                raise ValueError("process가 필요해요.")
        except ValueError as exc:
            self._send_error(400, api_error.INVALID_REQUEST, str(exc))
            return

        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                payload = site_usage_by_range(conn, process, start, end)
            finally:
                conn.close()
        except sqlite3.OperationalError as exc:
            if not is_missing_site_schema(exc):
                logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
                self._send_error(503, api_error.UNAVAILABLE, RECORDS_UNAVAILABLE)
                return
            payload = {
                "start": start.isoformat(),
                "end": end.isoformat(),
                "by_site": [],
            }
        except sqlite3.Error:
            logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
            self._send_error(503, api_error.UNAVAILABLE, RECORDS_UNAVAILABLE)
            return

        self._send_json(200, payload)

    def _get_site_icon(self, domain: str) -> None:
        """도메인 → Chrome이 저장해 둔 아이콘 PNG.

        recorder가 기록한 도메인(sites 테이블)만 받는다 — 임의의 도메인에 대한 아이콘 조회가
        브라우저 기록을 더듬는 통로가 되지 않게 한다. UI가 아닌 페이지의 요청은 기록 여부를
        드러내지 않도록 똑같이 거부한다(is_trusted_page). 요청은 이 PC의 파일만 읽고 외부로
        나가지 않는다.
        """
        if not self._is_from_trusted_page():
            self._send_icon_denied()
            return
        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                known = conn.execute(
                    "SELECT 1 FROM sites WHERE domain = ?", (domain,)
                ).fetchone()
            finally:
                conn.close()
        except sqlite3.OperationalError as exc:
            if not is_missing_site_schema(exc):
                logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
                self._send_error(503, api_error.UNAVAILABLE, RECORDS_UNAVAILABLE)
                return
            known = None
        except sqlite3.Error:
            logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
            self._send_error(503, api_error.UNAVAILABLE, RECORDS_UNAVAILABLE)
            return

        self._send_icon(
            self.site_icon_store.get(domain) if known else None,
            SITE_ICON_TTL_SECONDS,
        )

    def _get_process_usage(self, process_name: str, raw_query: str) -> None:
        """한 프로세스의 사용 시간을 edges가 나누는 칸별로 돌려준다(상세 화면용)."""
        try:
            edges = usage_edges(parse_qs(raw_query))
        except ValueError as exc:
            self._send_error(400, api_error.INVALID_REQUEST, str(exc))
            return

        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                known = conn.execute(
                    "SELECT 1 FROM processes WHERE name = ?", (process_name,)
                ).fetchone()
                payload = (
                    process_usage_by_bucket(conn, process_name, edges) if known else None
                )
            finally:
                conn.close()
        except sqlite3.Error:
            logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
            self._send_error(503, api_error.UNAVAILABLE, RECORDS_UNAVAILABLE)
            return

        if payload is None:
            self._not_found("기록에 없는 프로그램이에요.")
            return
        self._send_json(200, payload)

    def _get_icon(self, process_name: str) -> None:
        """프로세스 이름 → exe 경로(DB) → 아이콘 PNG.

        클라이언트가 경로를 주지 않고 이름만 준다 — 임의 경로의 파일을 열어 보는
        요청이 되지 않도록, 경로는 recorder가 기록해 둔 것만 쓴다. 아이콘이 없는
        경우에도 잠시 캐시하게 해서(브라우저가 같은 404를 계속 다시 묻지 않게)
        차트가 15초마다 다시 그려져도 요청이 늘어나지 않는다. UI가 아닌 페이지의
        요청은 기록 여부를 드러내지 않도록 거부한다(is_trusted_page).
        """
        if not self._is_from_trusted_page():
            self._send_icon_denied()
            return
        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                row = conn.execute(
                    "SELECT exe_path FROM processes WHERE name = ?", (process_name,)
                ).fetchone()
            finally:
                conn.close()
        except sqlite3.OperationalError as exc:
            if "no such column: exe_path" not in str(exc):
                logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
                self._send_error(503, api_error.UNAVAILABLE, RECORDS_UNAVAILABLE)
                return
            # 새 recorder가 컬럼을 추가하기 전의 옛 DB — hub는 읽기 전용이라 직접 고치지
            # 않고, 경로가 없는 것(아이콘 없음)으로 취급한다.
            row = None
        except sqlite3.Error:
            logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
            self._send_error(503, api_error.UNAVAILABLE, RECORDS_UNAVAILABLE)
            return

        self._send_icon(
            self.icon_store.get(row[0]) if row and row[0] else None,
            _ICON_MAX_AGE_SECONDS,
        )

    def _is_from_trusted_page(self) -> bool:
        """이 요청이 우리 UI 페이지에서 온 것인지(Referer 기준 — is_trusted_page 참고)."""
        return is_trusted_page(self.headers.get("Referer", ""), self.allowed_origins)

    def _send_icon_denied(self) -> None:
        """UI가 아닌 곳의 아이콘 요청. "아이콘 없음"과 같은 모양의 404지만 캐시하지 않는다."""
        self._send_error(404, api_error.NOT_FOUND, "아이콘이 없어요.", {"Cache-Control": "no-store"})

    def _send_icon(self, icon: tuple[str, bytes] | None, max_age_seconds: int) -> None:
        """(키, PNG)를 캐시 헤더와 함께 보낸다. None이면 404(짧게 캐시)."""
        if icon is None:
            self._send_error(
                404, api_error.NOT_FOUND, "아이콘이 없어요.", {"Cache-Control": f"private, max-age={_ICON_MISSING_MAX_AGE_SECONDS}"}
            )
            return

        key, png = icon
        etag = f'"{key}"'
        headers = {
            "ETag": etag,
            "Cache-Control": f"private, max-age={max_age_seconds}",
        }
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            return

        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(png)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(png)

    # 이 영역의 경로 → 처리 함수(전체 일치). 처리 함수는 자기가 아는 실패를 스스로 응답한다. `__main__`이 영역마다 이 표를 모은다.
    ROUTES: ClassVar[tuple[Route, ...]] = (
        # 사용량: 전체 집계(요약 포함), 한 프로세스의 칸별 집계, 한 브라우저의 사이트별 집계, 사이트를 기록하는 브라우저 목록
        Route("GET", exact("/api/usage"), lambda h, m, q: h._get_usage(q), answers=shapes.RangeUsage),
        Route("GET", re.compile(r"/api/processes/(.*)/usage", re.DOTALL), lambda h, m, q: h._get_process_usage(unquote(m[1]), q), answers=shapes.ProcessSeries),
        Route("GET", exact("/api/sites"), lambda h, m, q: h._get_site_usage(q), answers=shapes.SiteRangeUsage),
        Route("GET", exact("/api/browsers"), lambda h, m, q: h._get_browsers(), answers=shapes.BrowserList),
        # 아이콘 PNG(프로세스·사이트)
        Route("GET", rest_of("/api/icons/"), lambda h, m, q: h._get_icon(unquote(m[1])), answers=None),
        Route("GET", rest_of("/api/site-icons/"), lambda h, m, q: h._get_site_icon(unquote(m[1])), answers=None),
        # 목표에 연결할 수 있는(기록된) 프로세스·사이트
        Route("GET", exact("/api/processes"), lambda h, m, q: h._get_tracked_processes(), answers=shapes.TrackedProcesses),
        Route("GET", exact("/api/tracked-sites"), lambda h, m, q: h._get_tracked_sites(), answers=shapes.TrackedSites),
    )
