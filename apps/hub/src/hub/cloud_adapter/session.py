"""로그인한 세션 하나를 여러 역할(계정·동기화·기기·메일)이 함께 쓰는 자리: 서버 클라이언트 만들기, 실패를 사용자 문장으로 바꾸기,
서버가 거부한 세션 지우기. `cloud`·`goalsync` 모듈은 받아서 쓴다(import는 `cloud_adapter/__init__.py`의 함수 안에서만).
"""

import hashlib
import threading
from pathlib import Path

from goals.errors import StaleSyncError
from hub.cloud_ports import SyncProblem

# 이 PC에서 계정 삭제를 보냈지만 결과를 알 수 없을 때 goals.db의 sync_meta에 남기는 표시(값은 그때의 세션 키). 그 세션이 나중에 서버에서
# 거부되면(401) 계정이 지워졌을 수 있으므로 동기화 연결을 정리하고, 화면은 "결과를 확인하지 못했다"를 계속 알린다.
META_DELETION_UNCERTAIN = "deletion_uncertain"


def session_key(token: str) -> str:
    """로그인(토큰)을 가리키는 불투명한 키. 토큰에 서비스 고유 문자열을 섞어 SHA-256으로 해시한 앞부분이라 토큰을 알아낼 수 없고(서버에 저장된 토큰
    해시와도 다르다), 같은 이메일로 다시 로그인하거나 이메일을 알 수 없는 다른 계정으로 바뀌어도 값이 달라진다."""
    return hashlib.sha256(b"whatever-log/session-key/" + token.encode("utf-8")).hexdigest()[:24]


def same_login(email: str | None, key: str, confirmed_email: str | None, confirmed_session: str | None) -> bool:
    """확인한 로그인(이메일·세션 키)이 지금 로그인과 같은가. 이메일만 비교하면 이메일을 알 수 없는 두 계정(None == None)이나 같은 이메일로 다시
    로그인한 경우를 구분하지 못한다."""
    return email == confirmed_email and key == confirmed_session


def open_goals(path: Path):
    """goals.db를 연다(함수 안에서 import — 맨 위에서 하면 이 파일이 goals까지 끌어온다는 오해를 부르지만, goals는 로컬 기능이라 무방하다)."""
    from goals import GoalStore

    return GoalStore(path)


class CloudSession:
    """로그인 정보(자격 증명 관리자)와 서버 호출의 공통 규칙. 토큰은 밖으로 내보내지 않는다."""

    def __init__(self, cloud_module, goalsync_module=None) -> None:
        self.cloud = cloud_module
        self.goalsync = goalsync_module
        self.account = cloud_module.Account(cloud_module.KeyringTokenStore())
        # 로그인 스레드가 세션을 저장하는 일과 로그아웃·만료 처리가 세션을 지우는 일을 한 번에 하나만 하게 한다.
        # 로그아웃이 지운 직후에 취소된 로그인이 뒤늦게 저장하는 일(로그아웃했는데 로그인 정보가 되살아남)을 막는다.
        self.lock = threading.Lock()
        # 요청 처리 스레드마다 "이 요청이 쓴 토큰"을 기억한다. 401을 받았을 때 그 토큰의 세션만 지우기 위해서다(그 사이 로그아웃하고 다른
        # 계정으로 로그인했다면 새 계정의 자격 증명을 지우지 않는다).
        self._request = threading.local()

    def server(self):
        """로그인한 세션의 토큰으로 서버 API 클라이언트를 만든다. (api, 이메일, 세션 키)를 돌려준다. 로그인 전이면 SyncProblem."""
        cloud = self.cloud
        session = self.account.session()
        if session is None:
            raise SyncProblem("로그인이 필요해요.", signed_out=True)
        try:
            server_url = cloud.load_config().server_url
        except ValueError:
            raise SyncProblem("서버 주소 설정이 올바르지 않아요.") from None
        self._request.token = session.token  # 이 요청이 쓰는 토큰 — 401이 오면 이 토큰의 세션만 지운다
        return cloud.ServerApi(server_url, session.token), session.email, session_key(session.token)

    def revoke_quietly(self, server_url: str, token: str) -> bool:
        """서버의 토큰 폐기를 시도한다. 어떤 실패도 예외로 내보내지 않고 False를 돌려준다."""
        try:
            return bool(self.cloud.revoke_session(server_url, token))
        except Exception:
            return False

    def _forget_rejected_session(self, goals_db: Path | None) -> bool:
        """서버가 거부한 세션을 이 PC에서 지운다. **이 요청이 쓴 토큰의 세션일 때만** 지운다 — 그 사이 로그아웃하고 다른 계정으로 로그인했다면
        새 로그인은 건드리지 않는다(잠금 안에서 현재 토큰과 비교한다).

        이 세션에서 계정 삭제의 결과를 알 수 없었다면(deletion_uncertain), 서버가 토큰을 거부하는 것은 계정이 지워졌다는 신호일 수 있으므로
        목표의 서버 연결도 함께 정리한다(같은 이메일로 다시 가입해도 옛 연결이 남아 확인 창에서 빠지지 않게). 정리했으면 True.
        """
        token = getattr(self._request, "token", None)
        if token is None:
            return False
        with self.lock:
            current = self.account.session()
            if current is None or current.token != token:
                return False  # 이미 다른 세션이거나 로그아웃됐다
            # 동기화 초기화를 세션 정리보다 먼저, 같은 잠금 안에서 한다: 세션을 지운 뒤에 초기화하면 그 사이 같은 이메일로 다시 로그인해
            # 동기화를 켠 새 연결을 이 늦은 초기화가 지울 수 있다. 이 시점에는 아직 거부된 세션이 현재 세션이다.
            reset = False
            if goals_db is not None:
                try:
                    with open_goals(goals_db) as store:
                        if store.sync.get_meta(META_DELETION_UNCERTAIN) == session_key(token):
                            store.sync.reset()  # 표시도 함께 지워진다(세대가 올라가 에이전트의 낡은 쓰기도 거절된다)
                            reset = True
                except Exception:
                    pass
            try:
                self.account.sign_out()
            except self.cloud.StorageError:
                pass
        return reset

    def guard(self, action, goals_db: Path | None = None):
        """서버 호출의 실패를 사용자용 SyncProblem으로 바꾼다(토큰·응답 내용은 담지 않는다)."""
        cloud = self.cloud
        try:
            return action()
        except StaleSyncError:
            raise SyncProblem("그 사이 계정이 바뀌어서 적용하지 않았어요. 목표 동기화를 다시 열어 확인해 주세요.") from None
        except cloud.NotAuthorized:
            # 서버가 이 토큰을 받지 않는다(만료 전에 폐기됐거나 서버에서 계정이 지워짐). 이 PC에 남겨 두면 로그인 상태로
            # 보이는데 아무것도 되지 않으므로 지워서 로그인 버튼이 보이게 한다.
            if self._forget_rejected_session(goals_db):
                raise SyncProblem(
                    "로그인이 만료되었어요. 앞서 계정 삭제의 결과를 확인하지 못한 상태였어요. 다시 로그인한 뒤 서버의 목표 목록이 비어 있는지 "
                    "확인하거나, 계정 삭제를 다시 시도해 주세요.",
                    signed_out=True,
                ) from None
            raise SyncProblem("로그인이 만료되었어요. 다시 로그인해 주세요.", signed_out=True) from None
        except cloud.ServerUnreachable:
            raise SyncProblem("서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.") from None
        except cloud.ServerError as error:
            raise SyncProblem(error.message) from None
