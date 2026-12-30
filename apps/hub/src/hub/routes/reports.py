"""hub API: 하루·구간 보고서와 회고, 하루 보고서 알림 설정 — `/api/daily-report/settings`·`/api/daily-reports/<날짜>`·`/reflection`·`/api/period-reports`.

처리 함수와 경로 표(클래스의 `ROUTES`) — `ReportRoutes`). `__main__`의 `_Handler`가 영역들을 모아 하나의 핸들러로 쓴다(docs/hub.md)."""

import re
import sqlite3
from typing import ClassVar
from urllib.parse import parse_qs, unquote

from goals import (
    GoalStore,
    GoalValidationError,
    SchemaVersionError,
)
from reports import ReportNotReadyError, period_report, write_report

from hubapi import shapes
from hub.goals_service import validation_error_body
from hub.request_checks import BadRequest, check_write_origin, read_json_object
from hub.http_base import HandlerBase, Route, exact
from hub.report_service import (
    REPORT_NONE,
    REPORT_NOT_READY,
    REPORT_OUT_OF_RANGE,
    REPORT_READY,
    parse_period,
    parse_report_day,
    period_response,
    reflection_value,
    report_response,
    settings_fields,
    settings_json,
    writable_window,
)

# 하루 보고서(날짜마다 하나)와 그 회고
_DAILY_REPORT_PATH = re.compile(r"/api/daily-reports/([^/]*)")

_REFLECTION_PATH = re.compile(r"/api/daily-reports/([^/]*)/reflection")


class ReportRoutes(HandlerBase):
    """하루·구간 보고서와 회고, 하루 보고서 알림 설정의 처리 함수."""

    def _get_report_settings(self) -> None:
        """GET /api/daily-report/settings — 하루 보고서 알림 설정(앱 전체에 하나, 정한 적이 없으면 기본 — 보고서 설정 화면)."""
        try:
            with GoalStore(self.goals_db_path) as store:
                settings = store.reports.settings()
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, settings_json(settings))

    def _write_report_settings(self) -> None:
        """PUT /api/daily-report/settings — 하루 보고서 알림을 켜고 끄거나 받을 시각을 바꾼다(앱 전체에 하나, 아무 시각이나)."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            fields = settings_fields(read_json_object(self.headers, self.rfile))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                saved = store.reports.set_settings(**fields)
        except GoalValidationError as error:
            self._send_json(400, validation_error_body(error))
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, settings_json(saved))

    def _get_daily_report(self, raw_day: str) -> None:
        """GET /api/daily-reports/<날짜> — 그날의 보고서. 아직 없고 쓸 수 있는 날(지난 60일 ~ 어제, 오늘 00:05 뒤)이면 **지금 작성한다**
        (알림 에이전트보다 먼저 열었을 때 — 먼저 쓴 쪽이 남는다, packages/reports). 이미 쓴 보고서는 범위와 상관없이 보인다. 서버를 부르지 않는다."""
        try:
            day = parse_report_day(unquote(raw_day))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        now = self.local_now()
        today = now.date()
        first, last = writable_window(today)
        try:
            with GoalStore(self.goals_db_path) as store:
                report = store.reports.get(day)
                status = REPORT_READY
                if report is None and not first <= day <= last:
                    status = REPORT_OUT_OF_RANGE
                elif report is None:
                    report = write_report(store, self.db_path, day, now=now)
                    status = REPORT_READY if report is not None else REPORT_NONE
        except ReportNotReadyError:
            report, status = None, REPORT_NOT_READY
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB·집계 DB", error)
            return
        self._send_json(200, report_response(day, status, report, today=today))

    def _get_period_report(self, raw_query: str) -> None:
        """GET /api/period-reports?start=YYYY-MM-DD&end=YYYY-MM-DD — 구간(양끝 포함, 31일까지) 안 하루 보고서들을 합친 지표.
        아직 없는 날은 하루 보고서 API처럼 **지금 작성한다**(지난 60일 ~ 어제). 서버를 부르지 않는다."""
        try:
            start, end = parse_period(parse_qs(raw_query))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                report = period_report(store, self.db_path, start, end, now=self.local_now())
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB·집계 DB", error)
            return
        self._send_json(200, period_response(report))

    def _write_reflection(self, raw_day: str) -> None:
        """PUT /api/daily-reports/<날짜>/reflection — 그날 보고서의 회고를 쓰거나 고치거나 지운다(`{"reflection": 글 또는 null}`).
        보고서에서 바꿀 수 있는 것은 이것뿐이다. 보고서가 없으면 404."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            day = parse_report_day(unquote(raw_day))
            value = reflection_value(read_json_object(self.headers, self.rfile))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                saved = store.reports.set_reflection(day, value)
        except GoalValidationError as error:
            self._send_json(400, validation_error_body(error))
            return
        except LookupError:
            self._not_found("그날의 보고서가 아직 없어요.")
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, {"reflection": saved.reflection, "reflection_updated_at": saved.reflection_updated_at})

    # 이 영역의 경로 → 처리 함수(전체 일치). 처리 함수는 자기가 아는 실패를 스스로 응답한다. `__main__`이 영역마다 이 표를 모은다.
    ROUTES: ClassVar[tuple[Route, ...]] = (
        # 하루 보고서: 앱 전체의 알림 설정, 그날의 보고서(없으면 작성), 회고
        Route("GET", exact("/api/daily-report/settings"), lambda h, m, q: h._get_report_settings(), answers=shapes.DailyReportSettings),
        Route("PUT", exact("/api/daily-report/settings"), lambda h, m, q: h._write_report_settings(), answers=shapes.DailyReportSettings),
        Route("GET", _DAILY_REPORT_PATH, lambda h, m, q: h._get_daily_report(m[1]), answers=shapes.DailyReportDay),
        # 구간(주·월) 보고서: 구간 안의 하루 보고서를 합친다(저장하지 않는다 — packages/reports)
        Route("GET", exact("/api/period-reports"), lambda h, m, q: h._get_period_report(q), answers=shapes.PeriodReport),
        Route("PUT", _REFLECTION_PATH, lambda h, m, q: h._write_reflection(m[1]), answers=shapes.ReflectionSaved),
    )
