"""목표·알림 규칙·옛 메일 일정 API의 HTTP와 무관한 부분 — 본문 해석과 응답 모양(소켓 없이 시험한다).

목표가 무엇이고 무엇이 올바른 입력인지는 packages/goals가 정하고, 여기는 그것을 HTTP 요청·응답 모양으로 옮길 뿐이다.
요청 자체의 검사(출처·본문 형식)는 request_checks다.
"""

from collections.abc import Collection, Mapping
from typing import Any

from goals import (
    AlertState,
    Goal,
    GoalAlert,
    GoalProgress,
    GoalValidationError,
    ProgressSummary,
    ReportSchedule,
    TopTarget,
    compute_progress_by_segments,
)
from goals.progress import Segment

from common import api_error

from hub.request_checks import BadRequest

# 목표 입력의 모든 칸은 이 일곱 개와 선택 칸 link_minutes뿐이다 — 모르는 칸이 있으면 오타나 다른 API의 본문일 수 있어 거부한다.
# start_date·end_date는 목표의 기간이다(둘 다 비우면 기간 없음).
GOAL_FIELDS = ("name", "daily_target_minutes", "weekdays", "processes", "sites", "start_date", "end_date")
# 연결마다의 하루 분(`[{kind, name, minutes}]`). 보내지 않으면 만들 때는 없음, 고칠 때는 그대로 둔다(goals.GoalStore.update).
LINK_MINUTES_FIELD = "link_minutes"
# 알림 규칙·보고서 일정 입력의 칸(docs/goals.md). 모르는 칸은 거부한다.
ALERT_FIELDS = ("target_process", "deadline", "min_minutes", "weekdays", "enabled")
SCHEDULE_FIELDS = ("enabled", "frequency", "weekday", "day_of_month", "send_time")


def goal_fields(body: dict[str, Any]) -> dict[str, Any]:
    """본문에서 목표 입력 칸(기간 두 칸 포함)을 꺼낸다. 모르는 칸이 있으면 BadRequest. 빠진 칸은 None으로 두어
    goals.validate_goal이 "형식이 틀렸다"고 칸별로 알리게 한다. 선택 칸 link_minutes는 보냈을 때만 담는다."""
    unknown = sorted(set(body) - {*GOAL_FIELDS, LINK_MINUTES_FIELD})
    if unknown:
        raise BadRequest(400, api_error.INVALID_REQUEST, f"알 수 없는 칸이 있어요: {', '.join(unknown)}")
    fields = {field: body.get(field) for field in GOAL_FIELDS}
    if LINK_MINUTES_FIELD in body:
        # 저장소는 None을 "그대로 둠"으로 읽는다 — 보낸 null이 검사 없이 통과하지 않게 여기서 막는다(그대로 두려면 칸을 빼고 보낸다)
        if body[LINK_MINUTES_FIELD] is None:
            raise BadRequest(400, api_error.INVALID_REQUEST, "link_minutes는 목록이어야 해요(그대로 두려면 칸을 빼고 보내 주세요).")
        fields[LINK_MINUTES_FIELD] = body[LINK_MINUTES_FIELD]
    return fields


def take_base_revision(body: dict[str, Any]) -> int:
    """고치기(PUT) 본문에서 `base_revision`(화면이 고치기 전에 읽은 판)을 꺼낸다. 없거나 양의 정수가 아니면 BadRequest.

    판을 맞춰 보는 것은 저장소가 한다(goals.StaleRevisionError → 409). 빠뜨려도 통과시키면 다른 창의 변경을 조용히 덮을 수 있어 꼭 받는다.
    """
    value = body.pop("base_revision", None)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise BadRequest(400, api_error.INVALID_REQUEST, "base_revision(고치기 전에 읽은 판, 양의 정수)이 필요해요.")
    return value


def _fields(body: dict[str, Any], allowed: tuple[str, ...]) -> dict[str, Any]:
    """본문에서 allowed 칸을 꺼낸다. 모르는 칸이 있으면 BadRequest, 빠진 칸은 None(검증이 칸별로 알린다)."""
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise BadRequest(400, api_error.INVALID_REQUEST, f"알 수 없는 칸이 있어요: {', '.join(unknown)}")
    return {field: body.get(field) for field in allowed}


def alert_fields(body: dict[str, Any]) -> dict[str, Any]:
    """알림 규칙 입력의 다섯 칸."""
    return _fields(body, ALERT_FIELDS)


def schedule_fields(body: dict[str, Any]) -> dict[str, Any]:
    """보고서 일정 입력의 다섯 칸."""
    return _fields(body, SCHEDULE_FIELDS)


def alert_json(alert: GoalAlert) -> dict[str, Any]:
    """알림 규칙을 API 응답 모양으로."""
    return {
        "id": alert.id,
        "goal_id": alert.goal_id,
        "target_process": alert.target_process,
        "deadline": alert.deadline,
        "min_minutes": alert.min_minutes,
        "weekdays": sorted(alert.weekdays),
        "enabled": alert.enabled,
        "created_at": alert.created_at,
        "updated_at": alert.updated_at,
        "revision": alert.revision,
    }


def today_alerts_payload(
    states: list[AlertState], *, goals_with_rules: Collection[int], notifier_running: bool
) -> dict[str, Any]:
    """홈 "오늘의 알림"의 응답: 오늘 적용되는 규칙의 상태(마감 시각 순), 규칙이 하나라도 있는 목표들(꺼졌거나 오늘이 아닌 것 포함 — 화면이 "알림이 없다"와
    "오늘 적용되는 알림이 없다"를 가른다), 알림 에이전트가 돌고 있는지(멈췄으면 알림이 가지 않는다)."""
    ordered = sorted(states, key=lambda item: (item.alert.deadline, item.goal_name.casefold(), item.alert.id))
    return {
        "alerts": [
            {
                "id": item.alert.id,
                "goal_id": item.alert.goal_id,
                "goal_name": item.goal_name,
                "target_process": item.alert.target_process,
                "deadline": item.alert.deadline,
                "min_minutes": item.alert.min_minutes,
                "active_minutes": int(item.active_seconds // 60),
                "state": item.state,
                "notified": item.notified,
            }
            for item in ordered
        ],
        "goals_with_rules": sorted(set(goals_with_rules)),
        "notifier_running": notifier_running,
    }


def schedule_json(schedule: ReportSchedule) -> dict[str, Any]:
    """이 PC에 남은 옛 보고서 일정을 API 응답 모양으로. 지금 보고서 메일은 서버 구독이 보내고, 이 값은 그 목표의 신청 폼을 처음 채우는 데만 쓴다(docs/goals.md "보고서 메일")."""
    return {
        "goal_id": schedule.goal_id,
        "enabled": schedule.enabled,
        "frequency": schedule.frequency,
        "weekday": schedule.weekday,
        "day_of_month": schedule.day_of_month,
        "send_time": schedule.send_time,
        "created_at": schedule.created_at,
        "updated_at": schedule.updated_at,
    }


def goal_json(goal: Goal) -> dict[str, Any]:
    """목표를 API 응답 모양으로."""
    return {
        "id": goal.id,
        "name": goal.name,
        "daily_target_minutes": goal.daily_target_minutes,
        "weekdays": sorted(goal.weekdays),
        "processes": list(goal.processes),
        "sites": [{"browser": site.browser, "domain": site.domain} for site in goal.sites],
        "start_date": None if goal.start_date is None else goal.start_date.isoformat(),
        "end_date": None if goal.end_date is None else goal.end_date.isoformat(),
        "link_minutes": [{"kind": item.kind, "name": item.name, "minutes": item.minutes} for item in goal.link_minutes],
        "created_at": goal.created_at,
        "updated_at": goal.updated_at,
        "revision": goal.revision,
    }


def validation_error_body(error: GoalValidationError) -> api_error.ErrorBody:
    """입력 오류를 칸별 목록과 함께 api_error 형식으로 — 화면이 칸 옆에 그대로 보여 줄 수 있다."""
    return api_error.error_body(
        api_error.INVALID_REQUEST,
        "입력을 확인해 주세요.",
        fields=[
            {"field": item.field, "code": item.code, "message": item.message} for item in error.errors
        ],
    )


def _process_time_json(time: Any) -> dict[str, Any]:
    return {"process": time.process, "active_seconds": time.active_seconds}


def _site_time_json(time: Any) -> dict[str, Any]:
    return {"browser": time.browser, "domain": time.domain, "active_seconds": time.active_seconds}


def _top_json(top: TopTarget) -> dict[str, Any]:
    """가장 길게 수행한 대상. 사이트면 site에 도메인이 있고 process는 그 사이트를 본 브라우저다."""
    return {"process": top.process, "active_seconds": top.active_seconds, "site": top.site}


def browsers_with_sites(goals: list[Goal]) -> list[str]:
    """목표들에 사이트가 연결된 브라우저 프로세스 이름들(중복 없이, 대소문자 무시) — 사이트 집계를 어느 브라우저에 돌릴지."""
    seen: dict[str, str] = {}
    for goal in goals:
        for site in goal.sites:
            seen.setdefault(site.browser.casefold(), site.browser)
    return list(seen.values())


def _date_json(day: Any) -> str | None:
    return None if day is None else day.isoformat()


def progress_payload(
    goals: list[Goal],
    start: str,
    end: str,
    segments: list[Segment],
    targets: Mapping[int, int] | None = None,
) -> dict[str, Any]:
    """구간 [start, end)의 목표별 수행 시간과 요약을 만든다. start·end는 응답에 그대로 싣는 UTC ISO 시각이다.

    segments는 구간을 나눈 조각마다 (그 조각에서 세는 목표와 그 조각의 연결, 프로세스 이름 → 활성 초, (브라우저, 도메인) → 활성 초)다
    (`goals.counting_segments`로 나누고 hub가 조각마다 잰다). 연결을 바꾼 목표는 날마다 그때 연결했던 것의 시간만 센다 — 정의는
    goals.compute_progress_by_segments가 갖고 있다. 기간이 있는 목표는 기간 밖의 날이 조각에 들지 않아 그 날의 시간을 세지 않는다.

    targets는 목표 id → 구간의 목표량(분)이다(`goals.period_target_minutes`). 달성률(수행 시간 ÷ 목표량)의 분모라서 목표마다 `target_minutes`로
    싣고, 요약에는 그 합을 싣는다. 목표량을 모르면(주지 않음) 0이고, 0이면 화면은 달성률을 보이지 않는다.
    """
    progress: list[GoalProgress]
    summary: ProgressSummary
    progress, summary = compute_progress_by_segments(goals, segments)
    by_id = {goal.id: goal for goal in goals}
    return {
        "start": start,
        "end": end,
        "goals": [
            {
                "id": item.goal_id,
                "name": item.name,
                "active_seconds": item.active_seconds,
                "processes": [_process_time_json(time) for time in item.processes],
                "sites": [_site_time_json(time) for time in item.sites],
                "target_minutes": (targets or {}).get(item.goal_id, 0),
                "start_date": _date_json(by_id[item.goal_id].start_date),
                "end_date": _date_json(by_id[item.goal_id].end_date),
            }
            for item in progress
        ],
        "summary": {
            "active_seconds": summary.active_seconds,
            "target_minutes": sum((targets or {}).get(item.goal_id, 0) for item in progress),
            "top": None if summary.top is None else _top_json(summary.top),
        },
    }
