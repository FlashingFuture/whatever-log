"""hub API: 목표와 달성도 — `/api/goals`·`/api/goals/progress`·`/api/goals/all-devices`. 알림 규칙은 routes/alerts.

`__main__`의 `_Handler`가 영역들의 경로 표(`ROUTES`)를 모아 하나의 핸들러로 쓴다(docs/hub.md)."""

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
    counting_segments,
    days_between,
    local_midnight,
    period_target_minutes,
)

from hub.account_service import (
    AccountUnavailable,
    SyncProblem,
)
from hub.goals_service import (
    browsers_with_sites,
    goal_fields,
    goal_json,
    progress_payload,
    take_base_revision,
    validation_error_body,
)
from hub.request_checks import BadRequest, check_write_origin, read_json_object, reject_body
from hub.http_base import GOAL_NOT_FOUND, HandlerBase, Route, exact, logger
from hub.query_params import day_bounds, usage_bounds

_GOAL_PATH = re.compile(r"/api/goals/(\d{1,9})")

class GoalRoutes(HandlerBase):
    """목표·달성도의 처리 함수."""

    def _get_goals(self) -> None:
        """저장된 목표 목록."""
        try:
            with GoalStore(self.goals_db_path) as store:
                goals = store.list_goals()
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, {"goals": [goal_json(goal) for goal in goals]})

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
    )
