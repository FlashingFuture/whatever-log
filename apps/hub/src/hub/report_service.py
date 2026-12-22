"""하루·구간 보고서 API(/api/daily-reports, /api/period-reports, /api/daily-report/settings)의 HTTP와 무관한 부분 — 날짜 읽기, 열 수 있는 날의 범위, 본문 해석, 응답 만들기.

보고서가 무엇이고 언제 쓰는지는 packages/goals(저장·회고 검증)와 packages/reports(작성)가 정한다. 여기는 그것을 화면이 그릴 모양으로 옮긴다
(docs/goals.md "하루 보고서"). 응답은 지표(분·%·연속 달성)만이고 글로 옮기는 것은 화면이 한다.
"""

import re
from datetime import date, timedelta
from typing import Any

from goals import REPORT_LOOKBACK_DAYS, DailyReport, ReportGoal, ReportSettings
from reports import MAX_PERIOD_DAYS, PeriodGoal, PeriodReport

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


def parse_period(query: dict[str, list[str]]) -> tuple[date, date]:
    """구간 보고서의 `start`·`end`(둘 다 `YYYY-MM-DD`, 양끝 포함)를 읽는다. 빠졌거나, 거꾸로이거나, MAX_PERIOD_DAYS보다 길면 BadRequest."""
    try:
        (start_text,), (end_text,) = query["start"], query["end"]
    except (KeyError, ValueError):
        raise BadRequest(400, api_error.INVALID_REQUEST, "start와 end를 하나씩 보내야 합니다.") from None
    start, end = parse_report_day(start_text), parse_report_day(end_text)
    if end < start or (end - start).days + 1 > MAX_PERIOD_DAYS:
        raise BadRequest(400, api_error.INVALID_REQUEST, f"구간은 1~{MAX_PERIOD_DAYS}일이어야 합니다.")
    return start, end


def period_response(report: PeriodReport) -> dict[str, Any]:
    """GET /api/period-reports의 응답: 구간, 날 수(어제까지)와 그중 센 날 수, 어제를 아직 쓸 수 없어 뺐는지, 목표별 합친 지표."""
    return {
        "start": report.start.isoformat(),
        "end": report.end.isoformat(),
        "days": report.days,
        "counted_days": report.counted_days,
        "waiting": report.waiting,
        "goals": [_period_goal_json(goal) for goal in report.goals],
    }


def _period_goal_json(goal: PeriodGoal) -> dict[str, Any]:
    return {
        "goal_id": goal.goal_id,
        "goal_name": goal.goal_name,
        "minutes": goal.minutes,
        "target_minutes": goal.target_minutes,
        "rate": floor_rate(goal.target_day_minutes, goal.target_minutes),
        "met_days": goal.met_days,
        "target_days": goal.target_days,
        "streak": goal.streak,
        "links": [{"name": name, "minutes": minutes} for name, minutes in goal.links],
    }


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


def report_response(day: date, status: str, report: DailyReport | None, *, today: date) -> dict[str, Any]:
    """GET /api/daily-reports/<날짜>의 응답: 그날의 상태, 보고서(있으면), 날짜 이동의 범위. 값은 지표(분·%)만이고, 글로 옮기는 것은 화면이 한다."""
    first, last = writable_window(today)
    return {
        "day": day.isoformat(),
        "status": status,
        "first_day": first.isoformat(),
        "last_day": last.isoformat(),
        "report": None if report is None else _report_json(report),
    }


def floor_rate(minutes: int, target_minutes: int) -> int | None:
    """목표 대비 %(내림 — "100%인데 달성 아님"이 생기지 않게). 목표량이 0(목표 없는 요일)이면 None."""
    return None if target_minutes <= 0 else minutes * 100 // target_minutes


def _report_json(report: DailyReport) -> dict[str, Any]:
    return {
        "written_at": report.written_at,
        "notified_at": report.notified_at,
        "reflection": report.reflection,
        "reflection_updated_at": report.reflection_updated_at,
        "goals": [_goal_json(goal) for goal in report.goals],
    }


def _goal_json(goal: ReportGoal) -> dict[str, Any]:
    return {
        "goal_id": goal.goal_id,
        "goal_name": goal.goal_name,
        "minutes": goal.minutes,
        "target_minutes": goal.target_minutes,
        "rate": floor_rate(goal.minutes, goal.target_minutes),
        "streak": goal.streak,
        "links": [{"name": name, "minutes": minutes} for name, minutes in goal.links],
    }
