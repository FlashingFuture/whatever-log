"""hub API: 계정 — 로그인·로그아웃·계정 삭제(`/api/account*`). 서버를 부르는 것은 계정 서비스(cloud_adapter) 뒤에 있다."""

import sqlite3
from typing import ClassVar

from common import api_error
from goals import GoalStore, SchemaVersionError
from hubapi import shapes

from hub.account_service import AccountUnavailable, LoginInProgress, LogoutProblem, SyncBusy, SyncProblem, UnknownProvider
from hub.http_base import Route, exact, logger
from hub.routes.cloud_base import MAX_EMAIL_LENGTH, MAX_SESSION_KEY_LENGTH, CloudRoutesBase, optional_text


class AccountRoutes(CloudRoutesBase):
    def _send_account(self, status: int, extra: dict | None = None) -> None:
        """현재 계정 상태를 응답한다(토큰은 어디에도 없다). 계정 기능을 못 읽으면 503."""
        try:
            payload = self.account.snapshot()
        except Exception as error:  # 자격 증명 관리자 등 환경 문제 — 다른 API에 영향 없이 이 응답만 실패한다
            logger.error("계정 상태를 읽지 못했습니다: %s", type(error).__name__)
            self._send_error(503, api_error.UNAVAILABLE, "계정 상태를 읽지 못했어요.")
            return
        self._send_json(
            status,
            {
                **payload,
                "sync_enabled": self._sync_enabled(),
                "deletion_uncertain": self._deletion_uncertain(payload.get("session")),
                **(extra or {}),
            },
        )

    def _deletion_uncertain(self, session: object) -> bool:
        """이 로그인에서 보낸 계정 삭제의 결과를 알 수 없는 채로 남아 있는가(goals.db의 표시가 지금 세션과 같을 때만).

        이전 세션의 표시는 지금 로그인과 무관하므로 세지 않는다. 읽지 못하면 아니라고 본다(화면에 근거 없는 경고를 띄우지 않는다).
        """
        if not isinstance(session, str):
            return False
        try:
            with GoalStore(self.goals_db_path) as store:
                return store.sync.get_meta("deletion_uncertain") == session
        except (sqlite3.Error, SchemaVersionError):
            return False

    def _start_login(self) -> None:
        """POST /api/account/login {"provider"} — 로그인을 시작한다(브라우저가 열린다). 진행은 GET /api/account로 본다."""
        body = self._check_write(json_body=True)
        if body is None:
            return
        provider = body.get("provider")
        if set(body) != {"provider"} or not isinstance(provider, str):
            self._send_error(400, api_error.INVALID_REQUEST, "provider 칸 하나만 보내야 해요.")
            return
        try:
            self.account.start_login(provider)
        except UnknownProvider:
            self._send_error(400, api_error.INVALID_REQUEST, "지원하지 않는 로그인 방식이에요.")
            return
        except LoginInProgress:
            self._send_error(409, api_error.INVALID_REQUEST, "이미 로그인이 진행 중이에요.")
            return
        except SyncBusy:
            self._send_error(409, api_error.INVALID_REQUEST, "계정을 지우는 중이라 지금은 로그인할 수 없어요. 잠시 뒤 다시 시도해 주세요.")
            return
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        self._send_account(202)

    def _cancel_login(self) -> None:
        """DELETE /api/account/login — 진행 중인 로그인을 취소한다(진행 중이 아니어도 같다)."""
        if self._check_write(json_body=False) is None:
            return
        self.account.cancel_login()
        self._send_account(200)

    def _logout(self) -> None:
        """POST /api/account/logout — 이 PC의 로그인 정보를 지운다(서버 토큰 폐기는 가능하면)."""
        if self._check_write(json_body=False) is None:
            return
        try:
            revoked = self.account.sign_out()
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except LogoutProblem as error:
            self._send_error(500, api_error.INTERNAL, error.message)
            return
        self._send_account(200, {"revoked_on_server": revoked})

    def _delete_account(self) -> None:
        """POST /api/account/delete {"email", "session"} — 서버의 계정과 모든 데이터를 지운다(되돌릴 수 없다). email·session은 사용자가
        확인한 로그인이고, 지금 로그인과 다르면 거절한다. 서버 삭제에 성공한 뒤에만 이 PC의 로그인·동기화 연결을 정리한다."""
        body = self._check_write(json_body=True)
        if body is None:
            return
        email = body.get("email")
        session = body.get("session")
        if (
            set(body) != {"email", "session"}
            or not optional_text(email, MAX_EMAIL_LENGTH)
            or not (isinstance(session, str) and 0 < len(session) <= MAX_SESSION_KEY_LENGTH)
        ):
            self._send_error(400, api_error.INVALID_REQUEST, "email과 session 칸만 보내야 해요.")
            return
        try:
            result = self.account.delete_account(self.goals_db_path, email, session)
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncBusy:
            self._send_error(409, api_error.INVALID_REQUEST, "다른 동기화 작업을 처리하는 중이에요.")
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        self._send_account_after_delete(result)

    def _send_account_after_delete(self, result: dict) -> None:
        """계정 삭제 뒤의 응답. 서버에서 이미 지워졌으므로, 상태를 읽지 못해도 503을 보내지 않고 삭제 결과를 200으로 알린다.

        (503을 보내면 화면은 "지우지 못했다"로 안내한다 — 이미 지워진 계정에 대해 틀린 말이다.) 다만 **읽지 못한 것은 단정하지 않는다**:
        계정 상태를 읽지 못했으면 로그인 여부를 응답에 넣지 않고(화면이 다시 읽는다), 동기화 설정은 실제로 읽은 값을 준다 — 이 PC의 정리
        (`connections_cleared`)가 실패해 설정이 켜진 채 남았다면 켜져 있다고 그대로 알린다.
        """
        payload: dict = {}
        try:
            payload = self.account.snapshot()
        except Exception as error:
            logger.error("계정 삭제 뒤 상태를 읽지 못했습니다: %s", type(error).__name__)
        self._send_json(
            200,
            {**payload, "sync_enabled": self._sync_enabled(), "deletion_uncertain": False, "state_known": bool(payload), **result},
        )

    # 이 영역의 경로 → 처리 함수(전체 일치). 처리 함수는 자기가 아는 실패를 스스로 응답한다. `__main__`이 영역마다 이 표를 모은다.
    ROUTES: ClassVar[tuple[Route, ...]] = (
        Route("GET", exact("/api/account"), lambda h, m, q: h._send_account(200), answers=shapes.AccountSnapshot),
        Route("POST", exact("/api/account/login"), lambda h, m, q: h._start_login(), answers=shapes.AccountSnapshot),
        Route("DELETE", exact("/api/account/login"), lambda h, m, q: h._cancel_login(), answers=shapes.AccountSnapshot),
        Route("POST", exact("/api/account/logout"), lambda h, m, q: h._logout(), answers=shapes.LogoutResponse),
        Route("POST", exact("/api/account/delete"), lambda h, m, q: h._delete_account(), answers=shapes.DeleteAccountResult),
    )
