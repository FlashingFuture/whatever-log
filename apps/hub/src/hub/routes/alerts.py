"""hub API: 알림 규칙과 옛 보고서 메일 일정 — `/api/alerts`·`/api/alerts/today`·`/api/goals/<id>/alerts`·`/api/goals/<id>/report-schedule`.

규칙의 원본은 goals(alerts)이고 여기서는 노출만 한다. 이 PC의 DB만 읽고 서버를 부르지 않는다.
"""

import re
import sqlite3
from typing import ClassVar

from aggregation.range import active_seconds_by_target
from common import api_error
from goals import (
    GoalNotFoundError,
    GoalStore,
    GoalValidationError,
    SchemaVersionError,
    StaleRevisionError,
    alert_states,
    compute_progress,
    local_midnight,
)
from hubapi import shapes
from supervision import heartbeat

from hub.goals_service import (
    alert_fields,
    alert_json,
    browsers_with_sites,
    schedule_fields,
    schedule_json,
    take_base_revision,
    today_alerts_payload,
    validation_error_body,
)
from hub.request_checks import BadRequest, check_write_origin, read_json_object, reject_body
from hub.http_base import ALERT_NOT_FOUND, GOAL_NOT_FOUND, HandlerBase, Route, exact

# 알림 규칙(목표 아래)과 보고서 일정(목표당 하나)
_ALERTS_PATH = re.compile(r"/api/goals/(\d{1,9})/alerts")

_ALERT_PATH = re.compile(r"/api/goals/(\d{1,9})/alerts/(\d{1,9})")

_SCHEDULE_PATH = re.compile(r"/api/goals/(\d{1,9})/report-schedule")

# 알림 에이전트의 박동이 이보다 오래 없으면 멈춘 것으로 본다. supervisor가 멈춤으로 판단하는 기본 허용 시간(기본 주기 60초 × 5)과 같다 —
# 그 사이 supervisor가 다시 띄우므로, 이보다 오래 끊겼다면 supervisor까지 꺼져 있다(로그인 때 자동 시작이 안 됐거나 직접 껐다).
# 주기는 기본값(60초)으로 본다: 자동 시작(launcher의 구성 요소 표)과 `whatever-log start`는 `--interval`을 넘기지 않는다. 손으로 주기를 늘려 띄운
# 개발용 실행에서는 멈춤 경고가 일찍 보일 수 있다 — 그 주기를 hub에 전하는 통로는 실제로 필요해지면 만든다.
NOTIFIER_SILENT_SECONDS = 300.0


class AlertRoutes(HandlerBase):
    def _get_alerts(self, goal_id: int) -> None:
        """GET /api/goals/<id>/alerts — 목표의 알림 규칙들(만든 순서)."""
        try:
            with GoalStore(self.goals_db_path) as store:
                if store.get(goal_id) is None:
                    self._not_found(GOAL_NOT_FOUND)
                    return
                alerts = store.alerts.list(goal_id)
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, {"alerts": [alert_json(alert) for alert in alerts]})

    def _notifier_running(self) -> bool:
        """알림 에이전트가 돌고 있는가(박동 파일이 NOTIFIER_SILENT_SECONDS 안에 갱신됐다). 멈췄으면 알림이 가지 않는다."""
        age = heartbeat.age_seconds(self.notifier_heartbeat)
        return age is not None and age <= NOTIFIER_SILENT_SECONDS

    def _get_all_alerts(self) -> None:
        """GET /api/alerts — 목표 설정 화면: 모든 목표의 알림 규칙(만든 순서, 꺼진 것 포함)과 알림 에이전트가 돌고 있는지.

        보여 주기만 하는 화면이라 오늘의 상태는 계산하지 않는다(그건 /api/alerts/today). 이 PC의 goals.db만 읽는다.
        """
        try:
            with GoalStore(self.goals_db_path) as store:
                alerts = store.alerts.list()
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(
            200, {"alerts": [alert_json(alert) for alert in alerts], "notifier_running": self._notifier_running()}
        )

    def _get_today_alerts(self) -> None:
        """GET /api/alerts/today — 홈 "오늘의 알림": 오늘 적용되는 알림 규칙의 상태(채움·진행 중·놓침)와 알림 에이전트가 돌고 있는지.

        알림 에이전트와 같은 규칙(`goals.alert_states`)과 같은 측정(오늘 이 PC의 자정부터 지금까지, 지금의 연결)으로 계산해서, 화면의 상태와 실제
        알림이 어긋나지 않는다. 이 PC의 DB만 읽고 서버를 부르지 않는다. 규칙이 없으면 기록 DB를 열지 않는다.
        """
        now = self.local_now()
        try:
            with GoalStore(self.goals_db_path) as store:
                alerts = store.alerts.list()
                goals = store.list_goals()
                fired = store.alerts.fired_ids(now.date())
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        by_process: dict[str, float] = {}
        goal_seconds: dict[int, float] = {}
        if alerts:
            midnight = local_midnight(now.date())  # 서머타임이 바뀌는 날도 그날 자정의 오프셋으로(알림 에이전트와 같은 경계)
            try:
                conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
                try:
                    by_process, by_site = active_seconds_by_target(conn, midnight, now, browsers_with_sites(goals))
                finally:
                    conn.close()
            except sqlite3.Error as error:
                self._send_unavailable("집계 DB", error)
                return
            progress, _ = compute_progress(goals, by_process, by_site)
            goal_seconds = {item.goal_id: item.active_seconds for item in progress}
        states = alert_states(
            alerts, goals, now=now, seconds_by_process=by_process, goal_seconds=goal_seconds, already_fired=fired
        )
        payload = today_alerts_payload(
            states, goals_with_rules=[alert.goal_id for alert in alerts], notifier_running=self._notifier_running()
        )
        self._send_json(200, payload)

    def _write_alert(self, goal_id: int, alert_id: int | None) -> None:
        """알림 규칙 만들기(alert_id가 None, 201)·통째로 바꾸기(200). 출처·본문 형식을 먼저 검사하고 입력은 goals가 검증한다.

        바꾸기는 읽은 판(`base_revision`)이 필요하고, 그사이 다른 곳이 먼저 바꿨으면 409(덮지 않는다 — docs/goals.md "동시에 고치기")."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            body = read_json_object(self.headers, self.rfile)
            revision = None if alert_id is None else take_base_revision(body)
            fields = alert_fields(body)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                if alert_id is not None:
                    current = store.alerts.get(alert_id)
                    if current is None or current.goal_id != goal_id:
                        self._not_found(ALERT_NOT_FOUND)
                        return
                    alert = store.alerts.update(alert_id, **fields, base_revision=revision)
                else:
                    alert = store.alerts.create(goal_id, **fields)
        except StaleRevisionError:
            self._send_error(409, api_error.CONFLICT, "다른 창에서 이 알림을 먼저 고쳤어요. 창을 닫고 다시 열어 바뀐 내용을 확인해 주세요.")
            return
        except GoalValidationError as error:
            self._send_json(400, validation_error_body(error))
            return
        except GoalNotFoundError:
            self._not_found(GOAL_NOT_FOUND)
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(201 if alert_id is None else 200, alert_json(alert))

    def _delete_alert(self, goal_id: int, alert_id: int) -> None:
        """DELETE /api/goals/<id>/alerts/<alert_id> — 알림 규칙을 지운다."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            reject_body(self.headers)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                current = store.alerts.get(alert_id)
                if current is None or current.goal_id != goal_id:
                    self._not_found(ALERT_NOT_FOUND)
                    return
                store.alerts.delete(alert_id)
        except GoalNotFoundError:
            self._not_found(ALERT_NOT_FOUND)
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_empty(204)

    def _get_schedule(self, goal_id: int) -> None:
        """GET /api/goals/<id>/report-schedule — 보고서 일정(없으면 schedule이 null)."""
        try:
            with GoalStore(self.goals_db_path) as store:
                if store.get(goal_id) is None:
                    self._not_found(GOAL_NOT_FOUND)
                    return
                schedule = store.reports.schedule(goal_id)
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, {"schedule": None if schedule is None else schedule_json(schedule)})

    def _write_schedule(self, goal_id: int) -> None:
        """PUT /api/goals/<id>/report-schedule — 보고서 일정을 만들거나 통째로 바꾼다."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            fields = schedule_fields(read_json_object(self.headers, self.rfile))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                schedule = store.reports.set_schedule(goal_id, **fields)
        except GoalValidationError as error:
            self._send_json(400, validation_error_body(error))
            return
        except GoalNotFoundError:
            self._not_found(GOAL_NOT_FOUND)
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, schedule_json(schedule))

    def _delete_schedule(self, goal_id: int) -> None:
        """DELETE /api/goals/<id>/report-schedule — 보고서 일정을 지운다."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            reject_body(self.headers)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                store.reports.delete_schedule(goal_id)
        except GoalNotFoundError:
            # 지울 일정이 없다(이미 지웠거나 목표가 없다) — 목표가 남아 있어도 두 번 지우면 여기로 온다.
            self._not_found("보고서 일정이 없어요.")
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_empty(204)

    ROUTES: ClassVar[tuple[Route, ...]] = (
        Route("GET", exact("/api/alerts"), lambda h, m, q: h._get_all_alerts(), answers=shapes.AllAlerts),
        Route("GET", exact("/api/alerts/today"), lambda h, m, q: h._get_today_alerts(), answers=shapes.TodayAlerts),
        Route("GET", _ALERTS_PATH, lambda h, m, q: h._get_alerts(int(m[1])), answers=shapes.GoalAlertList),
        Route("POST", _ALERTS_PATH, lambda h, m, q: h._write_alert(int(m[1]), None), answers=shapes.GoalAlert),
        Route("PUT", _ALERT_PATH, lambda h, m, q: h._write_alert(int(m[1]), int(m[2])), answers=shapes.GoalAlert),
        Route("DELETE", _ALERT_PATH, lambda h, m, q: h._delete_alert(int(m[1]), int(m[2])), answers=None),
        Route("GET", _SCHEDULE_PATH, lambda h, m, q: h._get_schedule(int(m[1])), answers=shapes.ReportScheduleAnswer),
        Route("PUT", _SCHEDULE_PATH, lambda h, m, q: h._write_schedule(int(m[1])), answers=shapes.ReportSchedule),
        Route("DELETE", _SCHEDULE_PATH, lambda h, m, q: h._delete_schedule(int(m[1])), answers=None),
    )
