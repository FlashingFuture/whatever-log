"""hub API: 목표 동기화 — 로그인 직후의 확인 창(`/api/sync/plan`·`/api/sync/apply`)과 상태(`/api/sync/status`)."""

import sqlite3
from datetime import UTC, datetime
from typing import ClassVar

from common import api_error
from goals import META_SYNC_ENABLED, GoalStore, SchemaVersionError, sync_status
from hubapi import shapes

from hub.account_service import AccountUnavailable, SyncBusy, SyncProblem
from hub.http_base import Route, exact, logger
from hub.routes.cloud_base import MAX_EMAIL_LENGTH, MAX_SESSION_KEY_LENGTH, CloudRoutesBase, optional_text

# 확인 창에서 한 번에 보낼 수 있는 선택 개수와 항목 이름의 길이(목표는 최대 20개씩 두 쪽이다).
MAX_SYNC_CHOICES = 100
MAX_SYNC_KEY_LENGTH = 100


class SyncRoutes(CloudRoutesBase):
    def _get_sync_plan(self) -> None:
        """GET /api/sync/plan — 로그인 직후 "무엇을 서버에 올릴까요?" 확인 창의 내용(서버 목록과 이 PC 목록을 견준 것)."""
        try:
            plan = self.account.sync_plan(self.goals_db_path)
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, plan)

    def _apply_sync(self) -> None:
        """POST /api/sync/apply {"accepted": [key…], "email", "session"} — 체크한 항목만 서버에 올리고·합치고·가져온다. 체크하지 않은 이 PC 목표는 올리지 않는다."""
        body = self._check_write(json_body=True)
        if body is None:
            return
        accepted = body.get("accepted")
        email = body.get("email")
        session = body.get("session")
        if set(body) != {"accepted", "email", "session"}:
            # 어느 칸이 어긋났는지 로그에 남긴다(값은 남기지 않는다). 화면이 낡은 빌드일 때 원인을 바로 알 수 있다.
            logger.warning("sync apply 본문 칸이 맞지 않음: 받은 칸=%s", sorted(str(key) for key in body))
        if (
            set(body) != {"accepted", "email", "session"}
            or not optional_text(email, MAX_EMAIL_LENGTH)
            or not optional_text(session, MAX_SESSION_KEY_LENGTH)
            or not isinstance(accepted, list)
            or len(accepted) > MAX_SYNC_CHOICES
            or not all(isinstance(key, str) and 0 < len(key) <= MAX_SYNC_KEY_LENGTH for key in accepted)
        ):
            self._send_error(
                400, api_error.INVALID_REQUEST, "accepted(항목 이름 목록), email·session(확인한 로그인) 칸만 보내야 해요."
            )
            return
        try:
            result = self.account.sync_apply(self.goals_db_path, accepted, email, session)
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncBusy:
            self._send_error(409, api_error.INVALID_REQUEST, "이미 동기화를 처리하는 중이에요.")
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, result)

    def _get_sync_status(self) -> None:
        """GET /api/sync/status — 동기화가 잘 되고 있는지(꺼짐/기다리는 중/곧 동기화/정상/오류/에이전트 멈춤). 이 PC의 goals.db만 읽고
        서버를 부르지 않는다."""
        try:
            with GoalStore(self.goals_db_path) as store:
                enabled = store.sync.get_meta(META_SYNC_ENABLED) == "1"
                record = sync_status.read_record(store)
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        described = sync_status.describe(
            record, enabled=enabled, now=datetime.now(UTC), signed_in_since=self.account.signed_in_since()
        )
        self._send_json(200, described)

    ROUTES: ClassVar[tuple[Route, ...]] = (
        Route("GET", exact("/api/sync/plan"), lambda h, m, q: h._get_sync_plan(), answers=shapes.SyncPlan),
        Route("POST", exact("/api/sync/apply"), lambda h, m, q: h._apply_sync(), answers=shapes.SyncResult),
        Route("GET", exact("/api/sync/status"), lambda h, m, q: h._get_sync_status(), answers=shapes.SyncStatus),
    )
