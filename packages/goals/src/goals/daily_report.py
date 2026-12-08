"""하루 보고서 알림 — 설정 값 객체와 입력 검증, 보고서에 쓰는 "그날이 어떤 날인가"와 연속 달성 세기 (docs/goals.md "하루 보고서 알림").

사용자가 정하는 것은 목표마다 **받을 시각 하나**다. 정한 시각이 지나면 알림 에이전트가 **어제 하루**를 정리한 알림을 보낸다(발송은 apps/notifier).
여기는 기록 DB도 goals.db도 모른다 — 그날이 어떤 날인지는 `goals.targets.report_day`가 하루 스냅샷으로 정하고, 날마다 달성했는지는 부르는 쪽이 재서 넘긴다.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from goals.alerts import _check_time
from goals.errors import FieldError, GoalValidationError
from goals.models import Goal

# 자정 직후에는 recorder가 전날 마지막 기록을 아직 쓰지 않았을 수 있어 그보다 이른 시각은 받지 않는다(DB의 CHECK도 같은 값).
EARLIEST_SEND_TIME = "00:05"
# 보낸 기록을 남기는 기간. 문장 돌리기(가장 오래 안 쓴 문장부터)에는 요소의 문장 수만큼의 최근 기록이면 충분하다.
SENT_KEEP_DAYS = 60
# 연속 달성은 달성한 날을 이만큼 세면 멈춘다 — 가장 큰 기준(100일)을 넘었는지 가를 만큼(101일째부터는 "100일" 문장을 다시 붙이지 않는다).
STREAK_COUNT_LIMIT = 101

# 보고서에서 그날이 어떤 날인가
DAY_TARGET = "target"  # 목표량이 있는 날
DAY_OFF = "off_day"  # 기간 안이지만 목표 없는 요일
DAY_OUTSIDE = "outside"  # 기간 밖, 목표를 만들기 전, 또는 연결이 하나도 없던 날(잴 것이 없다) — 보고서를 보내지 않고 연속 달성도 멈춘다

# 연속 달성을 셀 때 날마다의 결과
STREAK_MET = "met"
STREAK_MISSED = "missed"
STREAK_SKIP = "skip"  # 목표 없는 요일: 끊지도, 세지도 않는다
STREAK_STOP = "stop"  # 기간 밖·연결 없던 날·목표를 만들기 전: 거기서 멈춘다


@dataclass(frozen=True)
class DailyReportNotice:
    """목표 하나의 하루 보고서 알림 설정. 끄는 것은 지우는 것이다(켜짐 칸이 없다)."""

    goal_id: int
    send_time: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ReportDay:
    """보고서에서 본 하루. goal은 그날의 연결로 센 목표(DAY_OUTSIDE면 None), target_minutes는 그날의 목표량(목표 없는 요일은 0)."""

    kind: str
    goal: Goal | None
    target_minutes: int


def validate_send_time(value: Any) -> str:
    """받을 시각을 검사한다: `HH:MM`이고 00:05 이후. 아니면 GoalValidationError(칸 `send_time`)."""
    errors: list[FieldError] = []
    send_time = _check_time("send_time", "받을 시각", value, errors)
    if send_time is not None and send_time < EARLIEST_SEND_TIME:
        errors.append(
            FieldError("send_time", "too_early", f"받을 시각은 {EARLIEST_SEND_TIME}부터 정할 수 있습니다(어제 기록이 다 쓰인 뒤에 보냅니다).")
        )
    if errors:
        raise GoalValidationError(errors)
    assert send_time is not None
    return send_time


def count_streak(results: Iterable[str]) -> int:
    """연속 달성 일수. results는 보고서 날부터 하루씩 거슬러 올라간 날마다의 결과(STREAK_*)다 — 필요한 만큼만 꺼내므로 날마다 재는 일을 미뤄 둘 수 있다.

    목표 없는 요일은 건너뛰고, 놓친 날이나 멈출 날에서 끝난다. 달성한 날을 STREAK_COUNT_LIMIT만큼 세면 거기서 멈춘다.
    """
    count = 0
    for result in results:
        if result == STREAK_SKIP:
            continue
        if result != STREAK_MET:
            if result not in (STREAK_MISSED, STREAK_STOP):
                raise ValueError(f"모르는 결과: {result!r}")
            break
        count += 1
        if count >= STREAK_COUNT_LIMIT:
            break
    return count
