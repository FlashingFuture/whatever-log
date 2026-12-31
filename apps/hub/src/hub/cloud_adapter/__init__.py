"""hub에서 `cloud` 패키지를 아는 유일한 곳(이 폴더). 역할마다 파일 하나: account·sync·devices·mail, 함께 쓰는 세션은 session.

`cloud` import는 반드시 함수 안에 둔다(`create_cloud_ports`). 파일 맨 위에서 import하면 `cloud`(또는 그 의존성인
keyring)가 깨진 환경에서 hub 전체가 뜨지 않아, 기록·집계·목표까지 로그인 기능 때문에 멈추게 된다. 이 규칙은
packages/cloud/tests/test_isolation.py가 검사한다.
"""

from hub.cloud_adapter.account import AccountAdapter
from hub.cloud_adapter.devices import DeviceAdapter
from hub.cloud_adapter.mail import MailAdapter
from hub.cloud_adapter.session import CloudSession
from hub.cloud_adapter.sync import SyncAdapter
from hub.cloud_ports import AccountUnavailable, CloudPorts


def create_cloud_ports() -> CloudPorts:
    """`cloud`로 만든 역할별 포트. `cloud`를 불러오지 못하면 AccountUnavailable."""
    try:
        import cloud  # 함수 안에서만 — 위 설명 참고
        import goalsync
    except ImportError as error:
        raise AccountUnavailable from error
    session = CloudSession(cloud, goalsync)
    return CloudPorts(
        account=AccountAdapter(session),
        sync=SyncAdapter(session),
        devices=DeviceAdapter(session),
        mail=MailAdapter(session),
    )
