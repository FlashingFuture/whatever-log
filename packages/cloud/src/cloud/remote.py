"""서버 응답의 값과 오류, 그리고 응답 JSON을 그 값으로 엄격하게 읽는 해석기 — 모양이 다르면 ServerError(서버가 바뀌었는데 조용히 틀린 값을 쓰지 않게).

서버 쪽 규칙은 `docs/server.md`의 "API"와 `apps/server/src/sync/`가 원본이다. 요청을 보내는 쪽은 cloud.api다.
"""

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

class ServerError(Exception):
    """서버가 요청을 받아들이지 않았거나 응답이 이상하다. status는 HTTP 상태(응답 자체가 이상하면 0)."""

    def __init__(self, status: int, code: str, message: str) -> None:
        """상태 코드, 서버의 오류 코드, 사용자에게 보여 줄 수 있는 메시지를 담는다."""
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class NotAuthorized(ServerError):
    """토큰이 없거나 만료됐거나 폐기됐다(401). 다시 로그인해야 한다."""

    def __init__(self) -> None:
        """고정 메시지로 만든다."""
        super().__init__(401, "invalid_token", "로그인이 필요해요. 다시 로그인해 주세요.")


class ServerUnreachable(Exception):
    """서버에 닿지 못했다(네트워크 끊김, 시간 초과). 다음 주기에 다시 시도하면 된다."""


@dataclass(frozen=True)
class RemoteGoal:
    """서버의 목표. 삭제된 목표(deleted)는 이름·목표 시간·요일 없이 id와 revision만 있다.

    start_date·end_date는 목표 기간(`YYYY-MM-DD`, 사용자의 로컬 날짜, 양끝 포함). 둘 다 None이면 기간 없음.
    """

    id: str
    deleted: bool
    revision: int
    updated_at: str
    name: str | None = None
    daily_target_minutes: int | None = None
    weekdays: frozenset[int] = frozenset()
    start_date: str | None = None
    end_date: str | None = None


@dataclass(frozen=True)
class DeviceInfo:
    """동기화하는 기기 하나(docs/server.md "기기"). 기기 ID는 무작위 UUID이고, 이름은 사용자가 붙인 것(없으면 None)이다.

    kind는 기기 종류(`windows` 등 — 옛 앱의 기기는 None)이고, 모르는 종류도 그대로 둔다(화면이 기본 표시로 보인다).
    reappeared_at은 지운 기기가 다시 동기화한 시각(아니면 None)이다.
    """

    device_id: str
    kind: str | None
    name: str | None
    first_seen_at: str
    last_seen_at: str
    reappeared_at: str | None
    last_sent_at: str
    rows: int


class GoalConflict(ServerError):
    """목표를 보냈지만 서버가 받지 않았다(409). code는 conflict·goal_deleted·duplicate_name·too_many_goals이고,
    current는 서버에 있는 현재 값(없을 수 있다)이다. raw_current는 응답의 `current` 그대로다(목표가 아닌 409 — 메일 구독 — 가 해석한다)."""

    def __init__(self, code: str, message: str, current: RemoteGoal | None, raw_current: Any = None) -> None:
        """서버가 준 오류 코드·메시지·현재 값을 담는다."""
        super().__init__(409, code, message)
        self.current = current
        self.raw_current = raw_current


@dataclass(frozen=True)
class MailSubscription:
    """서버의 보고서 메일 구독(사용자당 하나). goal_id는 서버 목표 id다."""

    goal_id: str
    frequency: str
    weekday: int | None
    day_of_month: int | None
    send_time: str
    timezone: str
    status: str
    ended_reason: str | None
    created_at: str
    updated_at: str


class MailRefused(ServerError):
    """메일 구독 요청을 서버가 받지 않았다. code는 서버의 오류 코드(subscription_exists·daily_full·mail_suppressed·goal_not_found·goal_ended·
    subscription_ended·not_found·daily_limit …), current는 그때 서버에 있는 구독(있으면)."""

    def __init__(self, status: int, code: str, message: str, current: MailSubscription | None = None) -> None:
        """상태·오류 코드·사용자용 메시지·지금 구독을 담는다."""
        super().__init__(status, code, message)
        self.current = current


@dataclass(frozen=True)
class ProgressEntry:
    """한 기기의 (목표, 날짜) 달성 분과 그날의 목표 분."""

    goal_id: str
    day: str
    minutes: int
    target_minutes: int


@dataclass(frozen=True)
class ProgressResult:
    """달성도를 보낸 결과: 저장된 줄 수와, 서버에 없어 무시된(다른 기기에서 지운) 목표 id들."""

    accepted: int
    ignored_goal_ids: tuple[str, ...]


@dataclass(frozen=True)
class DayProgress:
    """서버가 합산한 (목표, 날짜)의 달성도."""

    goal_id: str
    day: str
    minutes: int
    target_minutes: int
    percent: int
    devices: int


def as_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("정수가 아니에요.")
    return value


_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _day_or_none(value: Any) -> str | None:
    """None 또는 실제 날짜인 `YYYY-MM-DD`. 그 밖의 값은 ValueError."""
    if value is None:
        return None
    if not isinstance(value, str) or not _DAY.fullmatch(value):
        raise ValueError("날짜 모양이 달라요.")
    date.fromisoformat(value)  # 2026-02-30 같은 없는 날짜는 ValueError
    return value


def _str_or_none(value: Any) -> str | None:
    if value is not None and not isinstance(value, str):
        raise ValueError("문자열이 아니에요.")
    return value


def parse_device(item: Any) -> DeviceInfo:
    """서버의 기기 JSON을 DeviceInfo로. 모양이 다르면 ValueError/KeyError/TypeError."""
    strings = ("device_id", "first_seen_at", "last_seen_at", "last_sent_at")
    if not all(isinstance(item[key], str) for key in strings):
        raise ValueError("기기 모양이 달라요.")
    return DeviceInfo(
        device_id=item["device_id"],
        kind=_str_or_none(item["kind"]),
        name=_str_or_none(item["name"]),
        first_seen_at=item["first_seen_at"],
        last_seen_at=item["last_seen_at"],
        reappeared_at=_str_or_none(item["reappeared_at"]),
        last_sent_at=item["last_sent_at"],
        rows=as_int(item["rows"]),
    )


_FREQUENCIES = {"daily", "weekly", "monthly"}
_STATUSES = {"active", "paused", "ended"}


def _int_or_none(value: Any) -> int | None:
    return None if value is None else as_int(value)


def parse_subscription(item: Any) -> MailSubscription:
    """서버의 구독 JSON을 MailSubscription으로. 모양이 다르면 ValueError/KeyError/TypeError."""
    strings = ("goal_id", "frequency", "send_time", "timezone", "status", "created_at", "updated_at")
    if not all(isinstance(item[key], str) for key in strings):
        raise ValueError("구독 모양이 달라요.")
    if item["frequency"] not in _FREQUENCIES or item["status"] not in _STATUSES:
        raise ValueError("구독 값이 달라요.")
    reason = item["ended_reason"]
    if reason is not None and not isinstance(reason, str):
        raise ValueError("구독 모양이 달라요.")
    return MailSubscription(
        goal_id=item["goal_id"],
        frequency=item["frequency"],
        weekday=_int_or_none(item["weekday"]),
        day_of_month=_int_or_none(item["day_of_month"]),
        send_time=item["send_time"],
        timezone=item["timezone"],
        status=item["status"],
        ended_reason=reason,
        created_at=item["created_at"],
        updated_at=item["updated_at"],
    )


def parse_goal(item: Any) -> RemoteGoal:
    """서버의 목표 JSON을 RemoteGoal로. 모양이 다르면 ValueError/KeyError/TypeError."""
    if item["deleted"] is True:
        return RemoteGoal(id=str(item["id"]), deleted=True, revision=as_int(item["revision"]), updated_at=str(item["updated_at"]))
    name = item["name"]
    weekdays = item["weekdays"]
    if not isinstance(name, str) or not isinstance(weekdays, list):
        raise ValueError("목표 모양이 달라요.")
    # 기간 칸은 반드시 있어야 한다(없으면 기간을 모르는 이전 서버다 — "기간 없음"으로 짐작해 이 PC의 기간을 지우지 않게 거부한다).
    start_date = _day_or_none(item["start_date"])
    end_date = _day_or_none(item["end_date"])
    if (start_date is None) != (end_date is None) or (start_date is not None and end_date is not None and start_date > end_date):
        raise ValueError("기간 모양이 달라요.")
    return RemoteGoal(
        id=str(item["id"]),
        deleted=False,
        revision=as_int(item["revision"]),
        updated_at=str(item["updated_at"]),
        name=name,
        daily_target_minutes=as_int(item["daily_target_minutes"]),
        weekdays=frozenset(as_int(day) for day in weekdays),
        start_date=start_date,
        end_date=end_date,
    )
