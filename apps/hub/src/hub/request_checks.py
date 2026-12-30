"""요청 자체의 검사 — 출처·Host·본문 형식. 모든 영역의 쓰기 요청이 같은 검사를 거친다.

hub는 상태를 바꾸는 API를 갖는다. 방문 중인 아무 웹페이지가 127.0.0.1로 요청을 보내 목표를 지우거나 바꾸지 못하게 아래를 모두 적용한다:
- Host 헤더가 로컬 주소여야 한다(DNS 리바인딩으로 다른 이름이 이 주소를 가리켜도 거부). 읽기에도 적용한다.
- Origin이 허용된 UI여야 한다(없어도 거부 — 브라우저는 교차 출처 쓰기에 항상 Origin을 보낸다).
- 본문은 `Content-Type: application/json`이어야 한다(폼 전송 같은 "단순 요청"이 통과하지 못하게).
"""

import json
import re
from collections.abc import Collection, Mapping
from typing import Any, BinaryIO

from common import api_error

MAX_BODY_BYTES = 32 * 1024

_LOCAL_HOST = re.compile(r"(127\.0\.0\.1|localhost)(:\d+)?")
_JSON_CONTENT_TYPE = re.compile(r"application/json\s*(;.*)?", re.IGNORECASE)


class BadRequest(Exception):
    """요청 자체가 잘못됐다(본문 형식, 길이 등). 응답 본문은 api_error 형식, 상태는 status."""

    def __init__(self, status: int, code: str, message: str) -> None:
        """상태 코드와 api_error 코드·메시지를 담는다."""
        self.status = status
        self.code = code
        self.message = message
        super().__init__(message)


def is_local_host(host: str) -> bool:
    """Host 헤더가 이 PC의 로컬 주소(127.0.0.1 또는 localhost, 포트는 아무거나)인지.

    DNS 리바인딩(공격자 도메인이 127.0.0.1을 가리키게 만들어 같은 출처인 척 읽기·쓰기를 시도)은 Host가
    공격자 도메인이라 여기서 걸러진다.
    """
    return _LOCAL_HOST.fullmatch(host) is not None


def check_write_origin(origin: str | None, allowed_origins: Collection[str]) -> None:
    """쓰기 요청의 Origin이 허용된 UI(정확히 그 origin)인지. 아니면(없는 경우 포함) BadRequest(403)."""
    if origin is None or origin not in allowed_origins:
        raise BadRequest(403, api_error.FORBIDDEN, "이 요청은 허용되지 않은 출처에서 왔어요.")


def read_json_object(headers: Mapping[str, str], body: BinaryIO) -> dict[str, Any]:
    """요청 본문을 JSON 객체로 읽는다. 형식·길이·종류가 맞지 않으면 BadRequest.

    Content-Length가 필요하고(본문을 얼마나 읽을지 모르는 요청은 받지 않는다) 상한(MAX_BODY_BYTES)을 넘으면
    읽지 않고 거부한다.
    """
    if _JSON_CONTENT_TYPE.fullmatch(headers.get("Content-Type", "")) is None:
        raise BadRequest(415, api_error.INVALID_REQUEST, "본문은 application/json이어야 해요.")
    try:
        length = int(headers.get("Content-Length", ""))
    except ValueError:
        raise BadRequest(411, api_error.INVALID_REQUEST, "Content-Length가 필요해요.") from None
    if not 0 < length <= MAX_BODY_BYTES:
        raise BadRequest(413, api_error.INVALID_REQUEST, f"본문은 1~{MAX_BODY_BYTES}바이트여야 해요.")
    raw = body.read(length)
    if len(raw) != length:  # 본문을 다 보내기 전에 연결을 끊었다
        raise BadRequest(400, api_error.INVALID_REQUEST, "본문이 Content-Length보다 짧아요.")
    try:
        parsed = json.loads(raw)
    except (UnicodeDecodeError, ValueError, RecursionError):  # 깊이 중첩된 JSON은 RecursionError로 온다
        raise BadRequest(400, api_error.INVALID_REQUEST, "본문이 올바른 JSON이 아니에요.") from None
    if not isinstance(parsed, dict):
        raise BadRequest(400, api_error.INVALID_REQUEST, "본문은 JSON 객체여야 해요.")
    return parsed


def reject_body(headers: Mapping[str, str]) -> None:
    """본문이 없어야 하는 요청(DELETE)에 본문이나 Content-Type이 있으면 BadRequest(400)."""
    length = headers.get("Content-Length", "0").strip()
    if length not in ("", "0") or "Content-Type" in headers or "Transfer-Encoding" in headers:
        raise BadRequest(400, api_error.INVALID_REQUEST, "이 요청에는 본문을 보낼 수 없어요.")
