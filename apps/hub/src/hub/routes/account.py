"""hub API: 계정(로그인·로그아웃·삭제)·목표 동기화·기기·보고서 메일 — 서버를 부르는 것은 `cloud_adapter`(계정 서비스) 뒤에 있다.

처리 함수와 경로 표(클래스의 `ROUTES`) — `AccountRoutes`). `__main__`의 `_Handler`가 영역들을 모아 하나의 핸들러로 쓴다(docs/hub.md)."""

import re
import sqlite3
import unicodedata
from datetime import UTC, datetime
from typing import ClassVar
from urllib.parse import parse_qs

from common import api_error
from hubapi import shapes
from goals import (
    META_SYNC_ENABLED,
    GoalStore,
    SchemaVersionError,
    sync_status,
)

from hub.account_service import (
    AccountUnavailable,
    LoginInProgress,
    LogoutProblem,
    MailProblem,
    SyncBusy,
    SyncProblem,
    UnknownProvider,
)
from hub.goals_service import (
    BadRequest,
    check_write_origin,
    read_json_object,
)
from hub.http_base import HandlerBase, Route, exact, logger
from hub.mail_service import status_request, subscription_request

# 동기화 확인 창에서 한 번에 보낼 수 있는 선택 개수와 항목 이름의 길이(목표는 최대 20개씩 두 쪽이다).
MAX_SYNC_CHOICES = 100

MAX_SYNC_KEY_LENGTH = 100

MAX_EMAIL_LENGTH = 320

MAX_SESSION_KEY_LENGTH = 64

def _optional_text(value: object, limit: int) -> bool:
    """None이거나 limit 이하의 문자열인지(확인한 이메일·세션 키 칸 검사)."""
    return value is None or (isinstance(value, str) and len(value) <= limit)

_DEVICE_PATH = re.compile(r"/api/devices/([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})")
_DEVICE_NAME_PATH = re.compile(r"/api/devices/([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})/name")

# 기기 이름의 최대 글자 수(서버 `DEVICE_NAME_MAX_CHARS`와 같다 — 서버도 같은 규칙으로 거절한다).
DEVICE_NAME_MAX_LENGTH = 30


def _device_name_ok(name: object) -> bool:
    """기기 이름 칸: None(이름 지우기)이거나, NFC이고 제어 문자·앞뒤 공백이 없는 1~30자. 고쳐 받지 않는다(화면이 먼저 다듬어 보낸다)."""
    if name is None:
        return True
    return (
        isinstance(name, str)
        and 1 <= len(name) <= DEVICE_NAME_MAX_LENGTH
        and name == name.strip()
        and unicodedata.normalize("NFC", name) == name
        and not any(unicodedata.category(char).startswith("C") for char in name)
    )

# 결과를 알 수 없는 실패(요청을 보냈지만 응답을 받지 못함)에 쓰는 상태 코드. 화면은 이것을 "지워졌는지 확인하라"로 안내한다.
STATUS_OUTCOME_UNKNOWN = 504


class AccountRoutes(HandlerBase):
    """계정(로그인·로그아웃·삭제)·목표 동기화·기기·보고서 메일의 처리 함수."""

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

    def _sync_enabled(self) -> bool:
        """사용자가 확인 창에서 동기화를 켰는지(이 PC의 goals.db 값 — 서버와 통신하지 않는다). 읽지 못하면 꺼진 것으로 본다."""
        try:
            with GoalStore(self.goals_db_path) as store:
                return store.sync.get_meta(META_SYNC_ENABLED) == "1"
        except (sqlite3.Error, SchemaVersionError):
            return False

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

    def _send_sync_problem(self, problem: SyncProblem) -> None:
        """동기화 요청의 실패: 로그인이 필요하면 409, 결과를 알 수 없으면 504, 서버 문제면 503(사유는 사용자용 문장)."""
        if problem.signed_out:
            self._send_error(409, api_error.INVALID_REQUEST, problem.message)
        elif problem.uncertain:
            self._send_error(STATUS_OUTCOME_UNKNOWN, api_error.UNAVAILABLE, problem.message)
        else:
            self._send_error(503, api_error.UNAVAILABLE, problem.message)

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
            or not _optional_text(email, MAX_EMAIL_LENGTH)
            or not _optional_text(session, MAX_SESSION_KEY_LENGTH)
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

    def _get_devices(self) -> None:
        """GET /api/devices — 동기화하는 기기들(서버에서 받는다 — 종류·이름·마지막 동기화·다시 나타남·줄 수). 이 PC의 기기에는 `is_this_device`가 켜진다."""
        try:
            result = self.account.list_devices(self.goals_db_path, self.sync_db_path)
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        self._send_json(200, result)

    def _put_device_name(self, device_id: str) -> None:
        """PUT /api/devices/<id>/name {"name", "email", "session"} — 기기 이름을 서버에 저장한다(null이면 지운다). 이름은 다른 PC에서도 보인다.

        email·session은 기기 목록을 받았을 때의 로그인이다(삭제와 같은 규칙 — 지금 로그인과 다르면 거절한다). 바뀐 기기 한 줄을 돌려준다.
        """
        body = self._check_write(json_body=True)
        if body is None:
            return
        if (
            set(body) != {"name", "email", "session"}
            or not _optional_text(body.get("email"), MAX_EMAIL_LENGTH)
            or not _optional_text(body.get("session"), MAX_SESSION_KEY_LENGTH)
        ):
            self._send_error(400, api_error.INVALID_REQUEST, "name, email·session(확인한 로그인) 칸만 보내야 해요.")
            return
        if not _device_name_ok(body["name"]):
            # 이름 칸 옆에 보이게 칸별 오류로 준다(화면은 앞뒤 공백을 다듬고 빈 이름은 null로 보낸다 — 규칙은 여기와 서버가 본다).
            message = f"기기 이름은 1~{DEVICE_NAME_MAX_LENGTH}자로, 줄바꿈 같은 제어 문자 없이 써 주세요."
            self._send_json(
                400,
                api_error.error_body(
                    api_error.INVALID_REQUEST, message, fields=[{"field": "name", "code": "invalid", "message": message}]
                ),
            )
            return
        try:
            device = self.account.rename_device(
                self.goals_db_path, self.sync_db_path, device_id, body["name"], body["email"], body["session"]
            )
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        self._send_json(200, device)

    def _delete_device(self, device_id: str, query: str) -> None:
        """DELETE /api/devices/<id>?email=…&session=… — 그 기기가 보낸 달성 기록을 서버에서 지운다.

        email·session은 기기 목록을 받았을 때의 로그인이다. 지금 로그인과 다르면 거절한다(계정 A의 목록에서 누른 삭제가 B의 기록을 지우지 않게).
        이 PC의 기기는 거절하고, 이 PC의 기기를 확인할 수 없을 때(동기화를 켰는데 에이전트가 기기 ID를 아직 알리지 않음)도 거절한다.
        """
        if self._check_write(json_body=False) is None:
            return
        values = parse_qs(query, keep_blank_values=True)
        emails = values.get("email", [])
        sessions = values.get("session", [])
        if (
            set(values) - {"email", "session"}
            or len(emails) != 1
            or len(sessions) != 1
            or len(emails[0]) > MAX_EMAIL_LENGTH
            or not 0 < len(sessions[0]) <= MAX_SESSION_KEY_LENGTH
        ):
            self._send_error(400, api_error.INVALID_REQUEST, "email과 session을 하나씩만 쿼리로 보내야 해요.")
            return
        confirmed = emails[0] or None  # 빈 값은 "이메일을 알 수 없는 로그인"이다
        try:
            self.account.delete_device(self.goals_db_path, self.sync_db_path, device_id, confirmed, sessions[0])
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        self._send_empty(204)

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
            or not _optional_text(email, MAX_EMAIL_LENGTH)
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
        self._mail_request(lambda _: self.account.mail_subscription(self.goals_db_path), write=False)

    def _put_mail_subscription(self) -> None:
        """PUT /api/mail/subscription — 신청·변경. 다른 목표를 구독 중이면 409 subscription_exists(replace로 옮긴다)."""
        self._mail_request(
            lambda request: self.account.put_mail_subscription(self.goals_db_path, request),
            write=True,
            parse=subscription_request,
        )

    def _set_mail_status(self) -> None:
        """POST /api/mail/subscription/status {"status": "active" | "paused"} — 켜고 끈다."""
        self._mail_request(
            lambda request: self.account.set_mail_status(self.goals_db_path, request),
            write=True,
            parse=status_request,
        )

    def _delete_mail_subscription(self, query: str) -> None:
        """DELETE /api/mail/subscription?email=…&session=… — 그만둔다(신청한 것이 없어도 204). email·session은 구독을 읽었을 때의 로그인이고,
        지금 로그인과 다르면 거절한다(기기 삭제와 같은 규칙)."""
        values = parse_qs(query, keep_blank_values=True)
        emails, sessions = values.get("email", []), values.get("session", [])
        if (
            set(values) - {"email", "session"}
            or len(emails) != 1
            or len(sessions) != 1
            or len(emails[0]) > MAX_EMAIL_LENGTH
            or not 0 < len(sessions[0]) <= MAX_SESSION_KEY_LENGTH
        ):
            self._send_error(400, api_error.INVALID_REQUEST, "email과 session을 하나씩만 쿼리로 보내야 해요.")
            return
        confirmed = emails[0] or None

        def run(_):
            self.account.delete_mail_subscription(self.goals_db_path, confirmed, sessions[0])
            return None

        self._mail_request(run, write=True)

    def _send_test_mail(self) -> None:
        """POST /api/mail/test — 로그인한 계정의 주소로 시험 메일을 보낸다."""
        self._mail_request(lambda _: self.account.send_test_mail(self.goals_db_path), write=True)

    def _send_account_unavailable(self) -> None:
        """계정 기능을 쓸 수 없는 환경(cloud 없음)의 요청에 503."""
        self._send_error(503, api_error.UNAVAILABLE, "이 설치에서는 로그인 기능을 쓸 수 없어요.")

    # 이 영역의 경로 → 처리 함수(전체 일치). 처리 함수는 자기가 아는 실패를 스스로 응답한다. `__main__`이 영역마다 이 표를 모은다.
    ROUTES: ClassVar[tuple[Route, ...]] = (
        # 계정(로그인·로그아웃·삭제)
        Route("GET", exact("/api/account"), lambda h, m, q: h._send_account(200), answers=shapes.AccountSnapshot),
        Route("POST", exact("/api/account/login"), lambda h, m, q: h._start_login(), answers=shapes.AccountSnapshot),
        Route("DELETE", exact("/api/account/login"), lambda h, m, q: h._cancel_login(), answers=shapes.AccountSnapshot),
        Route("POST", exact("/api/account/logout"), lambda h, m, q: h._logout(), answers=shapes.LogoutResponse),
        Route("POST", exact("/api/account/delete"), lambda h, m, q: h._delete_account(), answers=shapes.DeleteAccountResult),
        # 목표 동기화와 기기
        Route("GET", exact("/api/sync/plan"), lambda h, m, q: h._get_sync_plan(), answers=shapes.SyncPlan),
        Route("POST", exact("/api/sync/apply"), lambda h, m, q: h._apply_sync(), answers=shapes.SyncResult),
        Route("GET", exact("/api/sync/status"), lambda h, m, q: h._get_sync_status(), answers=shapes.SyncStatus),
        Route("GET", exact("/api/devices"), lambda h, m, q: h._get_devices(), answers=shapes.DeviceList),
        Route("DELETE", _DEVICE_PATH, lambda h, m, q: h._delete_device(m[1], q), answers=None),
        Route("PUT", _DEVICE_NAME_PATH, lambda h, m, q: h._put_device_name(m[1]), answers=shapes.DeviceRow),
        # 보고서 메일 구독
        Route("GET", exact("/api/mail/subscription"), lambda h, m, q: h._get_mail_subscription(), answers=shapes.MailSubscriptionState),
        Route("PUT", exact("/api/mail/subscription"), lambda h, m, q: h._put_mail_subscription(), answers=shapes.MailSubscriptionSaved),
        Route("DELETE", exact("/api/mail/subscription"), lambda h, m, q: h._delete_mail_subscription(q), answers=None),
        Route("POST", exact("/api/mail/subscription/status"), lambda h, m, q: h._set_mail_status(), answers=shapes.MailStatusSaved),
        Route("POST", exact("/api/mail/test"), lambda h, m, q: h._send_test_mail(), answers=shapes.TestMailResult),
    )
