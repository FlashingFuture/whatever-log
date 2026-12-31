"""hub API: 동기화하는 기기들 — 목록·이름·기록 지우기(`/api/devices`). 기기 정보는 서버에 있다(docs/server.md "기기")."""

import re
import unicodedata
from typing import ClassVar

from common import api_error
from hubapi import shapes

from hub.cloud_ports import AccountUnavailable, SyncProblem
from hub.http_base import Route, exact
from hub.routes.cloud_base import MAX_EMAIL_LENGTH, MAX_SESSION_KEY_LENGTH, CloudRoutesBase, optional_text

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


class DeviceRoutes(CloudRoutesBase):
    def _get_devices(self) -> None:
        """GET /api/devices — 동기화하는 기기들(서버에서 받는다 — 종류·이름·마지막 동기화·다시 나타남·줄 수). 이 PC의 기기에는 `is_this_device`가 켜진다."""
        try:
            result = self.account.devices().list_devices(self.goals_db_path, self.sync_db_path)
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
            or not optional_text(body.get("email"), MAX_EMAIL_LENGTH)
            or not optional_text(body.get("session"), MAX_SESSION_KEY_LENGTH)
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
            device = self.account.devices().rename_device(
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
        login = self._confirmed_login(query)
        if login is None:
            return
        try:
            self.account.devices().delete_device(self.goals_db_path, self.sync_db_path, device_id, *login)
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        self._send_empty(204)

    ROUTES: ClassVar[tuple[Route, ...]] = (
        Route("GET", exact("/api/devices"), lambda h, m, q: h._get_devices(), answers=shapes.DeviceList),
        Route("DELETE", _DEVICE_PATH, lambda h, m, q: h._delete_device(m[1], q), answers=None),
        Route("PUT", _DEVICE_NAME_PATH, lambda h, m, q: h._put_device_name(m[1]), answers=shapes.DeviceRow),
    )
