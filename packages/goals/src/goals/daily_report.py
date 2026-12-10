"""하루 보고서 — 알림 설정·작성한 보고서의 값 객체와 입력 검증, 연속 달성 세기 (docs/goals.md "하루 보고서").

매일 어제 하루를 정리한 보고서를 앱에 남기고, 정한 시각에 "준비됐다" 알림 하나를 보낸다. **보고서는 작성한 뒤 바꾸지 않는다** — 사용자가 고칠 수 있는
것은 회고 하나다. 알림 설정은 앱 전체에 하나(켜짐·받을 시각)이고, 한 번도 정하지 않았으면 기본값(켜짐, 09:00)이다.

여기는 기록 DB도 goals.db도 모른다 — 그날이 어떤 날인지는 `goals.targets.report_day`가 하루 스냅샷으로 정하고, 날마다 달성했는지는 부르는 쪽이 재서
넘긴다. 저장은 `GoalStore`가, 작성(시간 재기·연속 달성)은 `packages/reports`가 한다.
보고서는 지표만 담는다(시간·목표량·연속 달성·연결별 시간) — 단계 이름이나 문장은 없다.
"""

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from goals.alerts import _check_time
from goals.errors import FieldError, GoalValidationError
from goals.models import Goal

DEFAULT_ENABLED = True
DEFAULT_SEND_TIME = "09:00"
# 그날 다음 날 이 시각 전에는 보고서를 작성하지 않는다 — 자정 직후에는 recorder가 그날 마지막 기록을 아직 쓰지 않았을 수 있다.
EARLIEST_WRITE_TIME = "00:05"
# 앱에서 열 수 있는(열 때 작성하는) 지난 날의 범위
REPORT_LOOKBACK_DAYS = 60
MAX_REFLECTION_LENGTH = 2000

# 보고서에서 그날이 어떤 날인가
DAY_TARGET = "target"  # 목표량이 있는 날
DAY_OFF = "off_day"  # 기간 안이지만 목표 없는 요일
DAY_OUTSIDE = "outside"  # 기간 밖, 목표를 만들기 전, 또는 연결이 하나도 없던 날(잴 것이 없다) — 보고서에 넣지 않고 연속 달성도 멈춘다

# 연속 달성을 셀 때 날마다의 결과
STREAK_MET = "met"
STREAK_MISSED = "missed"
STREAK_SKIP = "skip"  # 목표 없는 요일: 끊지도, 세지도 않는다
STREAK_STOP = "stop"  # 기간 밖·연결 없던 날·목표를 만들기 전: 거기서 멈춘다

@dataclass(frozen=True)
class ReportSettings:
    """앱 전체의 보고서 알림 설정. updated_at이 None이면 한 번도 정하지 않은 기본값이다."""

    enabled: bool
    send_time: str
    updated_at: str | None


DEFAULT_SETTINGS = ReportSettings(DEFAULT_ENABLED, DEFAULT_SEND_TIME, None)


@dataclass(frozen=True)
class ReportDay:
    """보고서에서 본 하루. goal은 그날의 연결로 센 목표(DAY_OUTSIDE면 None), target_minutes는 그날의 목표량(목표 없는 요일은 0)."""

    kind: str
    goal: Goal | None
    target_minutes: int


@dataclass(frozen=True)
class ReportGoal:
    """보고서의 목표 한 칸(작성한 그대로). 시간은 이 PC의 분, target_minutes는 그날의 목표량(목표 없는 요일은 0), links는 이 PC의 연결별 (이름, 분)이다."""

    goal_id: int
    goal_name: str
    minutes: int
    target_minutes: int
    streak: int
    links: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class DailyReport:
    """하루의 보고서. goals는 작성한 칸들(순서대로), reflection은 사용자의 회고(없으면 None) — 바꿀 수 있는 것은 회고뿐이다."""

    day: date
    written_at: str
    notified_at: str | None
    reflection: str | None
    reflection_updated_at: str | None
    goals: tuple[ReportGoal, ...]


def validate_settings(*, enabled: Any, send_time: Any) -> ReportSettings:
    """알림 설정 입력을 검사한다: 켜짐은 true/false, 받을 시각은 `HH:MM`(아무 시각이나). 아니면 GoalValidationError. updated_at은 저장할 때 붙는다."""
    errors: list[FieldError] = []
    if not isinstance(enabled, bool):
        errors.append(FieldError("enabled", "type", "켜짐 여부는 true/false여야 합니다."))
    checked = _check_time("send_time", "받을 시각", send_time, errors)
    if errors:
        raise GoalValidationError(errors)
    assert checked is not None
    return ReportSettings(enabled, checked, None)


def validate_reflection(value: Any) -> str | None:
    """회고 입력을 검사한다. None이나 빈 글은 "회고 없음"(None). 글이면 2000자까지, 줄바꿈·탭 말고는 제어 문자를 받지 않는다(고쳐 받지 않는다)."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise GoalValidationError([FieldError("reflection", "type", "회고는 글이어야 합니다.")])
    if value.strip() == "":
        return None
    if len(value) > MAX_REFLECTION_LENGTH:
        raise GoalValidationError([FieldError("reflection", "too_long", f"회고는 {MAX_REFLECTION_LENGTH}자까지 쓸 수 있습니다.")])
    if any(unicodedata.category(char) == "Cc" and char not in "\n\r\t" for char in value):
        raise GoalValidationError([FieldError("reflection", "control", "회고에 보이지 않는 제어 문자가 있습니다.")])
    return value


def count_streak(results: Iterable[str]) -> int:
    """연속 달성 일수. results는 보고서 날부터 하루씩 거슬러 올라간 날마다의 결과(STREAK_*)다 — 필요한 만큼만 꺼내므로 날마다 재는 일을 미뤄 둘 수 있다.

    목표 없는 요일은 건너뛰고, 놓친 날이나 멈출 날에서 끝난다.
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
    return count
