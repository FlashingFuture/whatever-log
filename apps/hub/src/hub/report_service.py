"""하루 보고서 API(/api/daily-reports, /api/daily-report/settings)의 HTTP와 무관한 부분 — 날짜 읽기, 열 수 있는 날의 범위, 본문 해석, 응답 만들기.

보고서가 무엇이고 언제 쓰는지는 packages/goals(저장·회고 검증)와 packages/reports(작성)가 정한다. 여기는 그것을 화면이 그릴 모양으로 옮긴다
(docs/goals.md "하루 보고서"). 숫자 줄·참고 줄의 글은 문장 은행(`summary`)의 틀에서 만들어, 화면이 글을 따로 갖지 않게 한다.
"""

import re
from datetime import date, timedelta
from typing import Any

from goals import REPORT_LOOKBACK_DAYS, DailyReport, ReportGoal, ReportSettings
from summary.bank import Bank
from summary.text import format_minutes
from summary.tiers import OFF_DAY, floor_rate

from common import api_error
from hub.goals_service import BadRequest

# 그날의 보고서가 어떤 상태인가
REPORT_READY = "ready"  # 있다(이번 요청에서 썼을 수도 있다)
REPORT_NONE = "none"  # 그날 들어갈 목표가 없어 보고서가 없다
REPORT_NOT_READY = "not_ready"  # 어제지만 아직 쓸 수 없다(오늘 00:05 전)
REPORT_OUT_OF_RANGE = "out_of_range"  # 오늘 이후이거나 지난 60일보다 앞이라 쓰지 않는다(이미 쓴 보고서는 언제든 보인다)

SETTINGS_FIELDS = ("enabled", "send_time")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def parse_report_day(text: str) -> date:
    """경로의 날짜(`YYYY-MM-DD`)를 읽는다. 모양이 틀리거나 없는 날이면 BadRequest."""
    if not _DAY.fullmatch(text):
        raise BadRequest(400, api_error.INVALID_REQUEST, "날짜는 YYYY-MM-DD 형식이어야 합니다.")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise BadRequest(400, api_error.INVALID_REQUEST, "없는 날짜입니다.") from None


def writable_window(today: date) -> tuple[date, date]:
    """보고서를 새로 쓸 수 있는 날의 범위(양끝 포함): 지난 60일 ~ 어제."""
    return today - timedelta(days=REPORT_LOOKBACK_DAYS), today - timedelta(days=1)


def settings_fields(body: dict[str, Any]) -> dict[str, Any]:
    """알림 설정 입력의 두 칸(켜짐·받을 시각). 모르는 칸이 있으면 BadRequest, 빠진 칸은 None(검증이 칸별로 알린다)."""
    unknown = sorted(set(body) - set(SETTINGS_FIELDS))
    if unknown:
        raise BadRequest(400, api_error.INVALID_REQUEST, f"알 수 없는 칸이 있습니다: {', '.join(unknown)}")
    return {field: body.get(field) for field in SETTINGS_FIELDS}


def reflection_value(body: dict[str, Any]) -> Any:
    """회고 입력(`{"reflection": 글 또는 null}`)의 값. 그 칸 하나만 받는다 — 값의 규칙은 goals가 검증한다."""
    if set(body) != {"reflection"}:
        raise BadRequest(400, api_error.INVALID_REQUEST, "reflection 칸 하나만 보내야 합니다.")
    return body["reflection"]


def settings_json(settings: ReportSettings) -> dict[str, Any]:
    """앱 전체의 보고서 알림 설정. is_default는 한 번도 정하지 않은 기본값(켜짐, 09:00)인지."""
    return {
        "enabled": settings.enabled,
        "send_time": settings.send_time,
        "updated_at": settings.updated_at,
        "is_default": settings.updated_at is None,
    }


def report_response(bank: Bank, day: date, status: str, report: DailyReport | None, *, today: date) -> dict[str, Any]:
    """GET /api/daily-reports/<날짜>의 응답: 그날의 상태, 보고서(있으면), 날짜 이동의 범위, 화면이 채울 참고 줄의 글."""
    first, last = writable_window(today)
    layout = bank.layouts["app"]
    return {
        "day": day.isoformat(),
        "status": status,
        "first_day": first.isoformat(),
        "last_day": last.isoformat(),
        "report": None if report is None else _report_json(bank, report),
        # 모든 기기 합계는 보고서 밖의 참고 줄이다 — 화면이 열 때 기존 all-devices API로 읽어 {total}을 채운다.
        "texts": {
            "total": layout["total"],
            "note_local": layout["note_local"],
            "note_incomplete": layout["note_incomplete"],
        },
    }


def _report_json(bank: Bank, report: DailyReport) -> dict[str, Any]:
    return {
        "written_at": report.written_at,
        "notified_at": report.notified_at,
        "reflection": report.reflection,
        "reflection_updated_at": report.reflection_updated_at,
        "goals": [_goal_json(bank, goal) for goal in report.goals],
    }


def _goal_json(bank: Bank, goal: ReportGoal) -> dict[str, Any]:
    rate = floor_rate(goal.minutes, goal.target_minutes)
    layout = bank.layouts["app"]
    values = {
        "minutes": format_minutes(goal.minutes),
        "target": format_minutes(goal.target_minutes),
        "rate": "" if rate is None else str(rate),
    }
    numbers = layout["numbers_off_day" if goal.tier == OFF_DAY else "numbers"].format_map(values)
    return {
        "goal_id": goal.goal_id,
        "goal_name": goal.goal_name,
        "minutes": goal.minutes,
        "target_minutes": goal.target_minutes,
        "tier": goal.tier,
        "rate": rate,
        "streak": goal.streak,
        "numbers": numbers,
        "sentence": goal.sentence,
        "links": [{"name": name, "minutes": minutes, "text": format_minutes(minutes)} for name, minutes in goal.links],
    }
