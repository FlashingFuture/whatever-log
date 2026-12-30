"""계정 서비스(서버를 부르는 쪽, cloud_adapter 뒤)를 쓰는 영역들의 공통 — 계정·동기화·기기·메일 경로가 이 바탕을 함께 쓴다."""

import sqlite3
from urllib.parse import parse_qs

from common import api_error
from goals import META_SYNC_ENABLED, GoalStore, SchemaVersionError

from hub.account_service import SyncProblem
from hub.http_base import HandlerBase

# 확인한 로그인(email·session) 칸의 길이.
MAX_EMAIL_LENGTH = 320
MAX_SESSION_KEY_LENGTH = 64

# 결과를 알 수 없는 실패(요청을 보냈지만 응답을 받지 못함)에 쓰는 상태 코드. 화면은 이것을 "지워졌는지 확인하라"로 안내한다.
STATUS_OUTCOME_UNKNOWN = 504


def optional_text(value: object, limit: int) -> bool:
    return value is None or (isinstance(value, str) and len(value) <= limit)


class CloudRoutesBase(HandlerBase):
    def _sync_enabled(self) -> bool:
        """사용자가 확인 창에서 동기화를 켰는지(이 PC의 goals.db 값 — 서버와 통신하지 않는다). 읽지 못하면 꺼진 것으로 본다."""
        try:
            with GoalStore(self.goals_db_path) as store:
                return store.sync.get_meta(META_SYNC_ENABLED) == "1"
        except (sqlite3.Error, SchemaVersionError):
            return False

    def _send_sync_problem(self, problem: SyncProblem) -> None:
        """동기화 요청의 실패: 로그인이 필요하면 409, 결과를 알 수 없으면 504, 서버 문제면 503(사유는 사용자용 문장)."""
        if problem.signed_out:
            self._send_error(409, api_error.INVALID_REQUEST, problem.message)
        elif problem.uncertain:
            self._send_error(STATUS_OUTCOME_UNKNOWN, api_error.UNAVAILABLE, problem.message)
        else:
            self._send_error(503, api_error.UNAVAILABLE, problem.message)

    def _send_account_unavailable(self) -> None:
        """계정 기능을 쓸 수 없는 환경(cloud 없음)의 요청에 503."""
        self._send_error(503, api_error.UNAVAILABLE, "이 설치에서는 로그인 기능을 쓸 수 없어요.")

    def _confirmed_login(self, query: str) -> tuple[str | None, str] | None:
        """쿼리의 email·session — 목록을 받았을 때의 로그인이다(지금 로그인과 다르면 서비스가 거절한다). 틀리면 400을 보내고 None.
        빈 email은 "이메일을 알 수 없는 로그인"이다."""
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
            return None
        return emails[0] or None, sessions[0]
