"""hub가 서버 쪽 기능에 바라는 것(포트)과 그 결과·실패의 모양. 진짜 구현은 `hub.cloud_adapter`, 시험은 가짜를 넣는다.

포트는 역할마다 하나다 — 경로 영역은 자기 역할의 포트만 안다. 새 역할(예: 공유)은 포트 하나와 `CloudPorts`의 칸 하나로 더한다.
"""

from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


class LoginProblem(Exception):
    """로그인이 끝나지 못했다. message는 사용자에게 그대로 보여 줄 수 있는 문장이고, cancelled면 사용자의 선택이다."""

    def __init__(self, message: str, *, cancelled: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.cancelled = cancelled


class LogoutProblem(Exception):
    """이 PC의 로그인 정보를 지우지 못했다. message는 사용자에게 보여 줄 수 있다."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class UnknownProvider(Exception):
    """없는 로그인 방식."""


class LoginInProgress(Exception):
    """이미 로그인이 진행 중이다."""


class AccountUnavailable(Exception):
    """계정 기능을 쓸 수 없다(`cloud`를 불러오지 못한 환경)."""


class SyncProblem(Exception):
    """동기화 확인 창의 요청을 처리하지 못했다. message는 사용자에게 그대로 보여 줄 수 있는 문장이고, signed_out이면 로그인이
    필요한 상황(로그인 전·만료)이다."""

    def __init__(self, message: str, *, signed_out: bool = False, uncertain: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.signed_out = signed_out
        self.uncertain = uncertain


class MailProblem(Exception):
    """서버가 메일 구독 요청을 받지 않았다. status·code는 서버의 것(subscription_exists·daily_full·mail_suppressed·goal_ended …)이고
    hub가 정한 것(goal_not_synced)도 있다. message는 사용자에게 그대로 보여 줄 수 있는 문장이다."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class SyncBusy(Exception):
    """이미 다른 동기화 적용이 진행 중이다."""


@dataclass(frozen=True)
class ProviderInfo:
    """화면의 로그인 버튼 하나: 요청에 쓰는 id와 버튼에 보이는 이름."""

    id: str
    label: str


@dataclass(frozen=True)
class Identity:
    """지금 로그인한 사람. 화면에 보이는 것은 이메일과 세션 키뿐이다(토큰은 어디에도 나가지 않는다).

    session은 이 로그인(토큰)을 가리키는 불투명한 키다 — 토큰의 salt 친 해시의 앞부분이라 토큰을 알아낼 수 없다. 화면이 "이 계정에서
    확인했다"는 표시로 되돌려 보내면, hub가 그 사이 로그인이 바뀌었는지 알아본다. 이메일은 같은 사람이 다시 로그인해도, 이메일을 알 수
    없는 두 계정(None)이어도 구분하지 못하지만 세션 키는 로그인마다 다르다.
    """

    email: str | None
    session: str | None = None
    # 어느 로그인 방식(ProviderInfo.id)으로 로그인했는지. 모르면 None.
    provider: str | None = None


class AccountPort(Protocol):
    """로그인·로그아웃·계정 삭제."""

    def providers(self) -> tuple[ProviderInfo, ...]:
        """쓸 수 있는 로그인 방식들."""
        ...

    def current(self) -> Identity | None:
        """유효한 로그인 정보. 로그인 안 됐거나 만료됐으면 None."""
        ...

    def sign_in(self, provider_id: str, *, cancelled: Callable[[], bool]) -> None:
        """고른 방식으로 로그인해 자격 증명 관리자에 저장한다. 실패·취소는 LoginProblem."""
        ...

    def sign_out(self) -> bool:
        """이 PC의 로그인 정보를 지우고, 서버의 토큰도 폐기를 시도한다(서버 폐기 성공 여부를 돌려준다). 지우지 못하면 LogoutProblem."""
        ...

    def delete_account(self, goals_db: Path, confirmed_email: str | None, confirmed_session: str | None) -> dict[str, Any]:
        """서버의 계정과 데이터를 지우고, 성공한 뒤에만 이 PC의 로그인·동기화 연결을 정리한다. confirmed_email·confirmed_session(확인한 로그인)이 지금
        로그인과 다르면 아무것도 하지 않고 SyncProblem. 서버에서 지우지 못했다면 이 PC는 건드리지 않는다."""
        ...


class SyncPort(Protocol):
    """목표 동기화 확인 창과 모든 기기의 합계."""

    def sync_plan(self, goals_db: Path) -> dict[str, Any]:
        """로그인 직후 확인 창의 계획(서버 목표와 이 PC 목표를 견준 것). 서버·로그인 문제는 SyncProblem."""
        ...

    def sync_apply(
        self, goals_db: Path, accepted: Collection[str], confirmed_email: str | None, confirmed_session: str | None
    ) -> dict[str, Any]:
        """사용자가 체크한 항목(key)을 적용한다. confirmed_email·confirmed_session은 확인 창을 열었을 때의 로그인이고, 지금 로그인과 다르면 적용하지
        않고 SyncProblem을 올린다. 서버·로그인 문제도 SyncProblem."""
        ...

    def goal_totals(self, goals_db: Path, start_day: str, end_day: str) -> dict[str, Any]:
        """목표별 모든 기기의 합계(분). 다른 기기의 기록을 받을 수 없는 상태(로그인 전·동기화 꺼짐)면 `state: "local"`. 서버·로그인 문제는 SyncProblem."""
        ...


class DevicePort(Protocol):
    """동기화하는 기기의 목록·이름·삭제."""

    def list_devices(self, goals_db: Path, sync_db: Path) -> dict[str, Any]:
        """동기화하는 기기들과, 목록을 본 계정(`email`). 각 기기에 이 PC의 기기인지(`is_this_device`)를 표시한다. 서버·로그인 문제는 SyncProblem."""
        ...

    def rename_device(
        self, goals_db: Path, sync_db: Path, device_id: str, name: str | None, confirmed_email: str | None, confirmed_session: str | None
    ) -> dict[str, Any]:
        """기기 이름을 서버에 저장한다(None이면 지운다). confirmed_email·confirmed_session(목록을 본 로그인)이 지금 로그인과 다르거나 저장할 때 지워져 있는
        기기면 SyncProblem(지운 뒤 같은 ID로 다시 나타난 기기면 그 기기에 붙는다). 바뀐 기기(목록의 한 줄 모양)를 돌려준다."""
        ...

    def delete_device(
        self, goals_db: Path, sync_db: Path, device_id: str, confirmed_email: str | None, confirmed_session: str | None
    ) -> None:
        """기기가 보낸 달성 기록을 서버에서 지운다. confirmed_email·confirmed_session(목록을 본 로그인)이 지금 로그인과 다르면, 이 PC의 기기이거나 이 PC의
        기기인지 확인할 수 없으면 SyncProblem — 아무것도 지우지 않는다."""
        ...


class MailPort(Protocol):
    """보고서 메일 구독(서버가 보낸다 — docs/server.md)."""

    def mail_subscription(self, goals_db: Path) -> dict[str, Any]:
        """보고서 메일 구독(없으면 null)과 매일 구독 가능 여부. 구독의 목표는 이 PC의 목표 id·이름으로 바꿔 준다. 로그인·서버 문제는 SyncProblem."""
        ...

    def put_mail_subscription(self, goals_db: Path, request: dict[str, Any]) -> dict[str, Any]:
        """신청·변경(request의 goal_id는 이 PC의 목표 id). 서버가 받지 않으면 MailProblem. 성공하면 이 PC의 옛 보고서 일정을 비운다."""
        ...

    def set_mail_status(self, goals_db: Path, request: dict[str, Any]) -> dict[str, Any]:
        """켜고 끈다(request: status, 확인한 email·session). 로그인이 바뀌었으면 SyncProblem, 서버가 받지 않으면 MailProblem."""
        ...

    def delete_mail_subscription(self, goals_db: Path, confirmed_email: str | None, confirmed_session: str | None) -> bool:
        """그만둔다. confirmed_email·confirmed_session(구독을 본 로그인)이 지금 로그인과 다르면 SyncProblem — 아무것도 지우지 않는다. 신청한 것이 없었으면 False."""
        ...

    def send_test_mail(self, goals_db: Path) -> dict[str, str]:
        """로그인한 계정의 주소로 시험 메일을 보낸다. 서버가 받지 않으면(한도 등) MailProblem."""
        ...


@dataclass(frozen=True)
class CloudPorts:
    """역할별 포트 묶음. 어댑터는 로그인 세션 하나를 함께 쓰는 네 구현을 만든다."""

    account: AccountPort
    sync: SyncPort
    devices: DevicePort
    mail: MailPort
