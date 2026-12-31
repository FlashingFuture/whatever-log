"""hub API: 보고서 메일 구독 — 서버가 구독을 저장하고 보낸다(`/api/mail/*`, docs/server.md)."""

from typing import ClassVar

from hubapi import shapes

from hub.cloud_ports import AccountUnavailable, MailProblem, SyncProblem
from hub.request_checks import BadRequest, check_write_origin, read_json_object
from hub.http_base import Route, exact
from hub.mail_service import status_request, subscription_request
from hub.routes.cloud_base import CloudRoutesBase


class MailRoutes(CloudRoutesBase):
    def _mail_request(self, call, *, write: bool, parse=None) -> None:
        """메일 구독 요청의 공통 처리: 쓰기는 출처 확인·본문 읽기, 실패는 종류별 응답(서버가 받지 않음 → 그 상태·코드, 로그인·연결 → 동기화와 같게)."""
        argument = None
        if write:
            try:
                check_write_origin(self.headers.get("Origin"), self.allowed_origins)
                if parse is not None:
                    argument = parse(read_json_object(self.headers, self.rfile))
            except BadRequest as error:
                self._send_bad_request(error)
                return
        try:
            result = call(argument)
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except MailProblem as problem:
            self._send_json(problem.status, {"error": {"code": problem.code, "message": problem.message}})
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        if result is None:
            self._send_empty(204)
            return
        self._send_json(200, result)

    def _get_mail_subscription(self) -> None:
        """GET /api/mail/subscription — 보고서 메일 구독(목표는 이 PC의 id·이름)과 매일 구독 가능 여부."""
        self._mail_request(lambda _: self.account.mail().mail_subscription(self.goals_db_path), write=False)

    def _put_mail_subscription(self) -> None:
        """PUT /api/mail/subscription — 신청·변경. 다른 목표를 구독 중이면 409 subscription_exists(replace로 옮긴다)."""
        self._mail_request(
            lambda request: self.account.mail().put_mail_subscription(self.goals_db_path, request),
            write=True,
            parse=subscription_request,
        )

    def _set_mail_status(self) -> None:
        """POST /api/mail/subscription/status {"status": "active" | "paused"} — 켜고 끈다."""
        self._mail_request(
            lambda request: self.account.mail().set_mail_status(self.goals_db_path, request),
            write=True,
            parse=status_request,
        )

    def _delete_mail_subscription(self, query: str) -> None:
        """DELETE /api/mail/subscription?email=…&session=… — 그만둔다(신청한 것이 없어도 204). email·session은 구독을 읽었을 때의 로그인이고,
        지금 로그인과 다르면 거절한다(기기 삭제와 같은 규칙)."""
        login = self._confirmed_login(query)
        if login is None:
            return

        def run(_):
            self.account.mail().delete_mail_subscription(self.goals_db_path, *login)
            return None

        self._mail_request(run, write=True)

    def _send_test_mail(self) -> None:
        """POST /api/mail/test — 로그인한 계정의 주소로 시험 메일을 보낸다."""
        self._mail_request(lambda _: self.account.mail().send_test_mail(self.goals_db_path), write=True)

    ROUTES: ClassVar[tuple[Route, ...]] = (
        Route("GET", exact("/api/mail/subscription"), lambda h, m, q: h._get_mail_subscription(), answers=shapes.MailSubscriptionState),
        Route("PUT", exact("/api/mail/subscription"), lambda h, m, q: h._put_mail_subscription(), answers=shapes.MailSubscriptionSaved),
        Route("DELETE", exact("/api/mail/subscription"), lambda h, m, q: h._delete_mail_subscription(q), answers=None),
        Route("POST", exact("/api/mail/subscription/status"), lambda h, m, q: h._set_mail_status(), answers=shapes.MailStatusSaved),
        Route("POST", exact("/api/mail/test"), lambda h, m, q: h._send_test_mail(), answers=shapes.TestMailResult),
    )
