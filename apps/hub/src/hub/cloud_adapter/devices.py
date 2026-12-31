"""동기화하는 기기의 목록·이름·삭제(`DevicePort`). 이 PC의 기기는 지우지 않는다."""

from pathlib import Path
from typing import Any

from hub.cloud_adapter.session import CloudSession, open_goals, same_login
from hub.cloud_ports import SyncProblem

class DeviceAdapter:
    """서버의 기기 API를 hub의 DevicePort로. 이 PC의 기기인지는 goals.db와 에이전트의 sync.db로 알아본다."""

    def __init__(self, session: CloudSession) -> None:
        self._session = session

    def _this_device_ids(self, goals_db: Path, sync_db: Path) -> set[str]:
        """이 PC의 기기일 수 있는 ID들. 에이전트가 `goals.db`(hub와 이미 공유하는 DB)에 알린 값과, 에이전트의 sync.db에 있는 값(읽기 전용)을 모두 모은다.

        두 값이 다를 수 있다(에이전트의 상태 DB를 바꾼 직후 — goals.db에는 옛 ID가, sync.db에는 새 ID가 있다). 어느 쪽이 지금 쓰는 ID인지 단정하지
        않고 **둘 다 이 PC의 기기로 본다** — 지우지 못하는 쪽으로 틀리는 것이 안전하다(현재 기기를 지우면 에이전트의 "이미 보냄" 기록 때문에 값이 바뀌기
        전에는 다시 올라오지 않는다).
        """
        found: set[str] = set()
        try:
            with open_goals(goals_db) as store:
                published = store.sync.get_meta("device_id")
            if published:
                found.add(published)
        except Exception:
            pass
        peeked = self._session.goalsync.peek_device_id(sync_db)
        if peeked:
            found.add(peeked)
        return found

    def list_devices(self, goals_db: Path, sync_db: Path) -> dict[str, Any]:
        """서버에 동기화하는 기기들과 목록을 본 로그인. 이 PC의 기기는 표시한다(`is_this_device`).

        email·session은 "이 목록은 이 로그인의 것"이라는 표시다 — 지우기·이름 바꾸기 요청에 되돌려 보내, 그 사이 로그인이 바뀌면 거절하게 한다.
        """

        def run():
            api, email, key = self._session.server()
            mine = self._this_device_ids(goals_db, sync_db)
            return {"email": email, "session": key, "devices": [_device_json(device, mine) for device in api.list_devices()]}

        return self._session.guard(run, goals_db)

    def rename_device(
        self,
        goals_db: Path,
        sync_db: Path,
        device_id: str,
        name: str | None,
        confirmed_email: str | None,
        confirmed_session: str | None,
    ) -> dict[str, Any]:
        """기기 이름을 서버에 저장한다(None이면 지운다 — 화면이 종류로 이름을 만든다). 이 PC의 기기도 바꿀 수 있다.

        목록을 본 로그인과 지금 로그인이 다르면 거절한다(삭제와 같은 규칙). 그 사이 지운 기기면 SyncProblem.
        """
        cloud = self._session.cloud

        def run():
            api, email, key = self._session.server()
            if not same_login(email, key, confirmed_email, confirmed_session):
                raise SyncProblem("로그인한 계정이 바뀌었어요. 기기 관리를 다시 열어 확인해 주세요.")
            try:
                device = api.rename_device(device_id, name)
            except cloud.ServerError as error:
                if error.status == 404:
                    raise SyncProblem("그 기기가 그새 지워졌어요. 기기 관리를 다시 열어 확인해 주세요.") from None
                raise
            return _device_json(device, self._this_device_ids(goals_db, sync_db))

        return self._session.guard(run, goals_db)

    def delete_device(
        self, goals_db: Path, sync_db: Path, device_id: str, confirmed_email: str | None, confirmed_session: str | None
    ) -> None:
        """기기가 보낸 달성 기록을 서버에서 지운다.

        - 목록을 본 로그인(confirmed_email·confirmed_session)과 지금 로그인이 다르면 거절한다(계정 A의 목록에서 누른 삭제가 B의 기록을 지우지 않게).
        - 이 PC의 기기는 지우지 않는다(에이전트가 다음 주기에 다시 보낸다).
        - 이 PC의 기기를 확인할 수 없으면(에이전트가 아직 기기 ID를 알리지 않았다) 동기화를 켠 상태에서는 거절한다 — 모르는 채로 지우면
          이 PC의 기기를 지울 수 있고, 지운 줄은 에이전트의 "이미 보냄" 기록 때문에 변하지 않는 한 다시 올라오지 않는다.
        """

        def run():
            api, email, key = self._session.server()
            if not same_login(email, key, confirmed_email, confirmed_session):
                raise SyncProblem("로그인한 계정이 바뀌었어요. 기기 관리를 다시 열어 확인해 주세요.")
            mine = self._this_device_ids(goals_db, sync_db)
            if device_id in mine:
                raise SyncProblem("이 기기의 기록은 지울 수 없어요. 동기화 에이전트가 다음 주기에 다시 보내요. 동기화를 끄려면 로그아웃해 주세요.")
            if not mine and self._sync_enabled(goals_db):
                raise SyncProblem(
                    "이 기기가 어느 것인지 아직 확인하지 못했어요. 동기화 에이전트를 한 번 실행한 뒤 다시 시도해 주세요."
                )
            api.delete_device(device_id)

        self._session.guard(run, goals_db)

    @staticmethod
    def _sync_enabled(goals_db: Path) -> bool:
        """동기화를 켰는지(이 PC의 설정). 읽지 못하면 켠 것으로 본다 — 확인할 수 없을 때는 지우지 않는 쪽이 안전하다."""
        try:
            with open_goals(goals_db) as store:
                return store.sync.get_meta("sync_enabled") == "1"
        except Exception:
            return True


def _device_json(device, mine: set[str]) -> dict[str, Any]:
    """서버의 기기 하나를 화면에 줄 모양으로(이 PC의 기기인지 더한다)."""
    return {
        "device_id": device.device_id,
        "kind": device.kind,
        "name": device.name,
        "first_seen_at": device.first_seen_at,
        "last_seen_at": device.last_seen_at,
        "reappeared_at": device.reappeared_at,
        "last_sent_at": device.last_sent_at,
        "rows": device.rows,
        "is_this_device": device.device_id in mine,
    }
