"""hub API: 목표·달성도·알림 규칙·옛 보고서 일정 — `/api/goals`·`/api/goals/progress`·`/api/goals/all-devices`·`/api/alerts`·`/api/goals/<id>/alerts`·`/report-schedule`.

처리 함수와 경로 표(클래스의 `ROUTES`) — `GoalRoutes`). `__main__`의 `_Handler`가 영역들을 모아 하나의 핸들러로 쓴다(docs/hub.md)."""

import re
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import ClassVar
from urllib.parse import parse_qs

from aggregation.range import (
    active_seconds_by_target,
)
from chromium.browsers import BROWSERS
from common import api_error
from hubapi import shapes
from goals import (
    GoalNotFoundError,
    GoalStore,
    GoalValidationError,
    SchemaVersionError,
    StaleRevisionError,
    alert_states,
    compute_progress,
    counting_segments,
    days_between,
    local_midnight,
    period_target_minutes,
)
from supervision import heartbeat

from hub.account_service import (
    AccountUnavailable,
    SyncProblem,
)
from hub.goals_service import (
    BadRequest,
    alert_fields,
    alert_json,
    browsers_with_sites,
    check_write_origin,
    goal_fields,
    goal_json,
    progress_payload,
    read_json_object,
    reject_body,
    schedule_fields,
    schedule_json,
    take_base_revision,
    today_alerts_payload,
    validation_error_body,
)
from hub.http_base import ALERT_NOT_FOUND, GOAL_NOT_FOUND, HandlerBase, Route, exact, logger
from hub.query_params import day_bounds, usage_bounds

_GOAL_PATH = re.compile(r"/api/goals/(\d{1,9})")

# 알림 규칙(목표 아래)과 보고서 일정(목표당 하나)
_ALERTS_PATH = re.compile(r"/api/goals/(\d{1,9})/alerts")

_ALERT_PATH = re.compile(r"/api/goals/(\d{1,9})/alerts/(\d{1,9})")

_SCHEDULE_PATH = re.compile(r"/api/goals/(\d{1,9})/report-schedule")

# 알림 에이전트의 박동이 이보다 오래 없으면 멈춘 것으로 본다. supervisor가 멈춤으로 판단하는 기본 허용 시간(기본 주기 60초 × 5)과 같다 —
# 그 사이 supervisor가 다시 띄우므로, 이보다 오래 끊겼다면 supervisor까지 꺼져 있다(로그인 때 자동 시작이 안 됐거나 직접 껐다).
# 주기는 기본값(60초)으로 본다: 자동 시작(launcher의 구성 요소 표)과 `whatever-log start`는 `--interval`을 넘기지 않는다. 손으로 주기를 늘려 띄운
# 개발용 실행에서는 멈춤 경고가 일찍 보일 수 있다 — 그 주기를 hub에 전하는 통로는 실제로 필요해지면 만든다.
NOTIFIER_SILENT_SECONDS = 300.0


class GoalRoutes(HandlerBase):
    """목표·달성도·알림 규칙·옛 보고서 일정의 처리 함수."""

    def _get_goals(self) -> None:
        """저장된 목표 목록."""
        try:
            with GoalStore(self.goals_db_path) as store:
                goals = store.list_goals()
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, {"goals": [goal_json(goal) for goal in goals]})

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

    def _get_goal_progress(self, raw_query: str) -> None:
        """구간의 목표별 수행 시간과 요약(홈 왼쪽 요약용). 수행 시간 = 연결 프로세스의 활성 시간 합."""
        try:
            start, end = usage_bounds(parse_qs(raw_query))
        except ValueError as exc:
            self._send_error(400, api_error.INVALID_REQUEST, str(exc))
            return
        try:
            days = days_between(start, end)
        except (OverflowError, OSError, ValueError):
            # 이 PC의 시간대로 바꿀 수 없는 먼 날짜(Windows는 1970년 이전도 OSError)다. 처리하지 않으면 응답 없이 연결이 끊긴다.
            self._send_error(400, api_error.INVALID_REQUEST, "start/end가 이 PC의 시간대로 바꿀 수 있는 날짜 범위를 벗어났어요.")
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                goals = store.list_goals()
                # 달성률의 분모: 구간의 각 날짜(이 PC의 시간대)에 그날 적용된 목표의 하루 목표 분을 더한 것(정의는 goals.targets)
                targets = period_target_minutes(store, days)
                # 분자: 날마다 그날의 연결로 센다. 연결(과 기간 안인 목표)이 같은 연속된 날은 한 조각이라, 바꾼 적이 없으면 한 번만 잰다.
                segments = counting_segments(store, days, goals)
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                measured = []
                for segment_days, counting in segments:
                    if not counting:
                        continue  # 그 날들에 세는 목표가 없다(모두 기간 밖이거나 아직 없던 목표)
                    window_start = max(start, local_midnight(segment_days[0]))
                    window_end = min(end, local_midnight(segment_days[-1] + timedelta(days=1)))
                    if window_start >= window_end:
                        continue
                    by_process, sites = active_seconds_by_target(
                        conn, window_start, window_end, browsers_with_sites(counting)
                    )
                    measured.append((counting, by_process, sites))
            finally:
                conn.close()
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return
        self._send_json(
            200,
            progress_payload(goals, start.astimezone(UTC).isoformat(), end.astimezone(UTC).isoformat(), measured, targets),
        )

    def _get_goal_totals(self, raw_query: str) -> None:
        """GET /api/goals/all-devices?from=YYYY-MM-DD&to=YYYY-MM-DD — 목표별 모든 기기의 수행 시간 합계(분, 끝날 포함).

        홈 요약의 "전체 xx분 | 현 기기 xx분"에서 **전체**를 채운다(현 기기는 `/api/goals/progress`). 이 요청은 **항상 200**이다 —
        다른 기기의 기록을 받을 수 없어도(로그인 전, 동기화 꺼짐, 서버에 닿지 못함) 화면은 이 PC의 값을 그대로 보여 주고, 합계 칸만 달라지면 된다.
        `state`: `local`(받을 수 없는 상태 — 이 PC의 값이 전체다) / `synced`(서버 합계) / `unavailable`(받으려 했지만 실패 — 합계 칸을 "-"로 둔다).
        입력(날짜 형식, 끝날이 시작일보다 앞, 400일 초과)이 틀린 경우만 400이다.
        """
        try:
            start_day, end_day = day_bounds(parse_qs(raw_query))
        except ValueError as exc:
            self._send_error(400, api_error.INVALID_REQUEST, str(exc))
            return
        try:
            result = self.account.goal_totals(self.goals_db_path, start_day, end_day)
        except AccountUnavailable:
            result = {"state": "local", "goals": []}
        except SyncProblem as problem:
            logger.info("모든 기기 합계를 받지 못했습니다: %s", "로그인 필요" if problem.signed_out else "서버 문제")
            result = {"state": "unavailable", "goals": []}
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, result)

    def _write_goal(self, goal_id: int | None) -> None:
        """목표 생성(goal_id가 None)·교체. 출처·본문 형식을 먼저 검사하고, 입력은 goals가 엄격하게 검증한다.

        연결할 프로세스는 recorder가 기록한 이름이어야 한다(기록된 적 없는 이름을 연결해 수행 시간이
        영원히 0이 되는 일을 막는다). 교체는 읽은 판(`base_revision`)이 필요하고, 그사이 다른 곳(다른 창·탭, 동기화 에이전트)이 먼저
        바꿨으면 409 — 화면이 다시 읽고 바꾸려던 것을 다시 얹는다(docs/goals.md "동시에 고치기").
        """
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            body = read_json_object(self.headers, self.rfile)
            revision = None if goal_id is None else take_base_revision(body)
            fields = goal_fields(body)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        # 연결할 것이 없으면 기록 DB를 읽을 이유가 없다 — DB를 못 읽는 중에도 연결 없는 목표는 저장된다.
        recorded: list[str] | None = None
        if fields["processes"]:
            recorded = self._recorded_process_names()
            if recorded is None:
                return
        recorded_sites: set[tuple[str, str]] | None = None
        if fields["sites"]:
            recorded_sites = self._recorded_sites()
            if recorded_sites is None:
                return
        known = {
            "known_processes": recorded,
            "known_sites": recorded_sites,
            "known_browsers": {browser.process_name for browser in BROWSERS},
            # 기간의 시작·종료가 오늘 이후인지 확인하는 기준: 이 PC의 로컬 날짜(구간을 정하는 화면과 같은 시계)
            "today": datetime.now().astimezone().date(),
        }
        try:
            with GoalStore(self.goals_db_path) as store:
                if goal_id is None:
                    goal = store.create(**fields, **known)
                else:
                    goal = store.update(goal_id, **fields, **known, base_revision=revision)
        except StaleRevisionError:
            self._send_error(409, api_error.CONFLICT, "다른 곳에서 이 목표를 먼저 고쳤어요. 다시 불러와 주세요.")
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
        self._send_json(201 if goal_id is None else 200, goal_json(goal))

    def _delete_goal(self, goal_id: int) -> None:
        """목표를 지운다(연결 정보도 같이). 출처를 검사하고, 지난 날의 스냅샷은 남는다."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            reject_body(self.headers)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                store.delete(goal_id)
        except GoalNotFoundError:
            self._not_found(GOAL_NOT_FOUND)
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_empty(204)

    # 이 영역의 경로 → 처리 함수(전체 일치). 처리 함수는 자기가 아는 실패를 스스로 응답한다. `__main__`이 영역마다 이 표를 모은다.
    ROUTES: ClassVar[tuple[Route, ...]] = (
        # 목표와 달성도
        Route("GET", exact("/api/goals"), lambda h, m, q: h._get_goals(), answers=shapes.GoalList),
        Route("POST", exact("/api/goals"), lambda h, m, q: h._write_goal(None), answers=shapes.Goal),
        Route("PUT", _GOAL_PATH, lambda h, m, q: h._write_goal(int(m[1])), answers=shapes.Goal),
        Route("DELETE", _GOAL_PATH, lambda h, m, q: h._delete_goal(int(m[1])), answers=None),
        Route("GET", exact("/api/goals/progress"), lambda h, m, q: h._get_goal_progress(q), answers=shapes.GoalProgressResponse),
        Route("GET", exact("/api/goals/all-devices"), lambda h, m, q: h._get_goal_totals(q), answers=shapes.GoalTotals),
        # 목표의 알림 규칙과 보고서 일정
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
