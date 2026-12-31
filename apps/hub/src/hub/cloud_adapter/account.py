"""로그인·로그아웃·계정 삭제(`AccountPort`)."""

import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hub.cloud_adapter.session import META_DELETION_UNCERTAIN, CloudSession, open_goals, same_login, session_key
from hub.cloud_ports import Identity, LoginProblem, LogoutProblem, ProviderInfo, SyncProblem

class AccountAdapter:
    """`cloud`의 로그인과 계정 API를 hub의 AccountPort로."""

    def __init__(self, session: CloudSession) -> None:
        self._session = session

    def providers(self) -> tuple[ProviderInfo, ...]:
        """cloud가 지원하는 로그인 방식들."""
        return tuple(ProviderInfo(item.id, item.label) for item in self._session.cloud.PROVIDERS.values())

    def current(self) -> Identity | None:
        """유효한 세션이 있으면 그 이메일·세션 키·로그인 방식."""
        session = self._session.account.session()
        return Identity(session.email, session_key(session.token), session.provider) if session else None

    def sign_in(self, provider_id: str, *, cancelled: Callable[[], bool]) -> None:
        """시스템 브라우저로 로그인하고 세션을 저장한다."""
        cloud = self._session.cloud
        try:
            config = cloud.load_config()
            session = cloud.sign_in(provider_id, config, open_browser=webbrowser.open, cancelled=cancelled)
            with self._session.lock:
                # 서버에서 토큰을 받는 사이에 취소·로그아웃이 일어났다면 저장하지 않는다. 취소는 로그아웃보다 먼저 표시되므로
                # (AccountService.sign_out), 이 확인과 저장이 잠금 안에서 함께 일어나면 로그아웃 뒤의 저장이 없다.
                if not cancelled():
                    self._session.account.sign_in(session)
                    return
            # 발급된 토큰은 쓰지 않으니 서버에서 폐기를 시도한다(실패해도 취소로 끝난다).
            self._session.revoke_quietly(config.server_url, session.token)
            raise LoginProblem("로그인을 취소했어요.", cancelled=True)
        except cloud.LoginCancelled as error:
            raise LoginProblem(str(error), cancelled=True) from None
        except cloud.LoginFailed as error:
            raise LoginProblem(str(error)) from None
        except cloud.StorageError:
            raise LoginProblem("이 PC의 안전한 저장소(Windows 자격 증명 관리자)를 쓸 수 없어 로그인 정보를 저장하지 못했어요.") from None
        except ValueError:  # 서버 주소 설정이 잘못됐다(환경 변수)
            raise LoginProblem("서버 주소 설정이 올바르지 않아요.") from None

    def sign_out(self) -> bool:
        """서버의 토큰 폐기를 시도하고(실패해도 계속), 이 PC의 로그인 정보를 지운다."""
        cloud = self._session.cloud
        session = self._session.account.session()
        # 이 PC의 로그인 정보를 먼저 지운다(서버 설정이 잘못됐거나 서버가 죽어 있어도 로그아웃은 이 PC에서 끝나야 한다).
        # 지우지 못했다면 서버 토큰은 폐기하지 않는다 — 이 PC에는 로그인이 남아 있는데 토큰만 죽은 상태가 되지 않게.
        with self._session.lock:
            try:
                self._session.account.sign_out()
            except cloud.StorageError:
                raise LogoutProblem("이 PC의 로그인 정보를 지우지 못했어요.") from None
        if session is None:
            return False
        try:
            server_url = cloud.load_config().server_url
        except ValueError:
            return False
        return self._session.revoke_quietly(server_url, session.token)

    def delete_account(self, goals_db: Path, confirmed_email: str | None, confirmed_session: str | None) -> dict[str, Any]:
        """서버의 계정과 모든 데이터를 지운다. 순서가 규칙이다: **서버 삭제가 성공한 뒤에만** 이 PC를 정리한다.

        서버 삭제가 실패하면 이 PC의 로그인·동기화 연결은 그대로 둔다(계정은 남아 있는데 이 PC만 로그아웃되어 지울 방법을 잃지 않게).
        성공한 뒤에는 이 PC의 로그인 정보를 지우고 목표의 서버 연결을 끊는다 — 목표와 프로세스 연결 자체는 이 PC에 그대로 남는다.
        확인한 로그인(이메일·세션 키)이 지금 로그인과 다르면 아무것도 하지 않는다. 이메일을 알 수 없는 로그인끼리는 이메일이 서로 같아
        보이므로(None) 세션 키로도 확인한다.

        요청을 보냈는데 응답을 받지 못했다면(연결 끊김·시간 초과) 서버가 이미 지웠을 수 있다. 그때는 "연결하지 못했다"가 아니라 "결과를 알 수
        없다"(`uncertain`)로 알리고, 이 PC는 그대로 두되 그 사실을 goals.db에 **표시**해 둔다(`deletion_uncertain`). 이후 같은 세션이 서버에서
        거부되면(계정이 지워졌을 수 있다) 그때 동기화 연결을 정리한다. "로그아웃되어 있으면 지워진 것"이라고 말하지 않는다 — 토큰이 만료·폐기돼도
        로그아웃으로 보이기 때문이다.
        """
        cloud = self._session.cloud

        def run():
            api, email, key = self._session.server()
            if not same_login(email, key, confirmed_email, confirmed_session):
                raise SyncProblem("로그인한 계정이 바뀌었어요. 계정 삭제를 다시 열어 확인해 주세요.")
            try:
                api.delete_account()
            except cloud.ServerUnreachable:
                self._mark_deletion_uncertain(goals_db, key)
                raise SyncProblem(
                    "서버에서 계정이 지워졌는지 확인하지 못했어요. 인터넷에 연결된 뒤 계정 삭제를 다시 시도해 주세요. 이미 지워졌다면 다시 시도할 때 "
                    "로그인이 필요하다고 안내돼요. (로그아웃되어 있다는 것만으로는 지워졌다고 볼 수 없어요.)",
                    uncertain=True,
                ) from None

        self._session.guard(run, goals_db)
        # 여기부터는 서버에서 이미 지워졌다. 이 PC의 정리가 일부 실패해도 서버 삭제를 되돌릴 수 없으니, 무엇이 남았는지 알린다.
        signed_out = True
        with self._session.lock:
            try:
                self._session.account.sign_out()
            except cloud.StorageError:
                signed_out = False
        connections_cleared = True
        try:
            with open_goals(goals_db) as store:
                store.sync.reset()  # 동기화 세대가 올라가 진행 중이던 에이전트 주기의 낡은 쓰기는 거절된다(불확실 표시도 함께 지워진다)
        except Exception:
            connections_cleared = False
        return {"deleted_on_server": True, "signed_out": signed_out, "connections_cleared": connections_cleared}

    @staticmethod
    def _mark_deletion_uncertain(goals_db: Path, key: str) -> None:
        """삭제 결과를 알 수 없다는 표시를 남긴다(남기지 못해도 삭제 안내는 그대로 나간다)."""
        try:
            with open_goals(goals_db) as store:
                store.sync.set_meta(META_DELETION_UNCERTAIN, key)
        except Exception:
            pass
