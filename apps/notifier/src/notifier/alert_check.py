"""알림 규칙 확인 — 마감 시각까지 하지 않은 규칙을 이 PC 안에서 가려 알린다(docs/goals.md "알림").

판단은 `goals.due_alerts`가 하고, 여기서는 오늘의 시간을 재고(recorder.db 읽기 전용) "오늘 알렸다"를 **먼저** 적은 뒤 띄운다 —
적은 뒤 알림이 실패하면 그날은 놓치지만, 알린 뒤 적으면 적기 전에 죽었을 때 같은 알림이 반복된다. 알림은 부가 기능이라 놓치는 쪽이 덜 해롭다.
"""

import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, date, datetime, tzinfo
from pathlib import Path

from aggregation.range import active_seconds_by_target
from common.app_links import goal_url
from goals import DueAlert, GoalStore, compute_progress, due_alerts, local_midnight

from notifier.toast import show_toast

logger = logging.getLogger("notifier")

# (제목, 본문, 누르면 열 주소) → 띄웠는지. 시험은 가짜로 바꾼다.
Notify = Callable[[str, str, str | None], bool]


def describe(due: DueAlert) -> tuple[str, str]:
    """알림의 제목과 본문. 목표 이름·프로세스 이름은 이 PC 안에서만 쓰인다(서버로 가지 않는다)."""
    alert = due.alert
    subject = f"'{due.goal_name}'" if alert.target_process is None else alert.target_process
    return (
        "whatever.log",
        f"{subject}: 오늘 {alert.deadline}까지 {alert.min_minutes}분을 채우지 못했어요 (지금 {due.active_minutes}분).",
    )


def measure_today(
    recorder_db: Path, goals: list, *, now: datetime, tz: tzinfo | None = None
) -> tuple[dict[str, float], dict[int, float]]:
    """오늘(그날 0시부터 지금까지)의 프로세스별 활성 시간(초)과 목표별 수행 시간(초). 수행 시간의 정의는 `goals.compute_progress`다.

    now는 tz로 나타낸 지금이고, tz가 None이면 이 PC의 시간대다 — 그때는 그날 자정의 오프셋을 다시 구해(local_midnight) 서머타임이 바뀌는 날에도 0시가 맞다.
    """
    start, end = local_midnight(now.date(), tz).astimezone(UTC), now.astimezone(UTC)
    conn = sqlite3.connect(f"{recorder_db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        by_process, by_site = active_seconds_by_target(
            conn, start, end, (site.browser for goal in goals for site in goal.sites)
        )
    finally:
        conn.close()
    progress, _ = compute_progress(goals, by_process, by_site)
    return by_process, {item.goal_id: item.active_seconds for item in progress}


def check_once(
    goals_db: Path, recorder_db: Path, *, now: datetime, notify: Notify = show_toast, tz: tzinfo | None = None
) -> int:
    """알림 규칙을 한 번 확인하고 알린 개수를 돌려준다. 켜진 규칙이 없으면 기록 DB를 열지 않는다.

    now는 이 PC의 시간대가 붙은 지금이다(시험이 시계를 고정할 수 있게 주입한다). 시험이 다른 시간대의 시각을 주면 그 시간대를 tz로 함께 준다
    (None = 이 PC의 시간대 — "오늘 0시"를 그 시간대로 정한다).
    """
    with GoalStore(goals_db) as store:
        alerts = [alert for alert in store.alerts.list() if alert.enabled]
        if not alerts:
            return 0
        day: date = now.date()
        fired = store.alerts.fired_ids(day)
        if all(alert.id in fired for alert in alerts):
            return 0
        goals = store.list_goals()
        try:
            by_process, goal_seconds = measure_today(recorder_db, goals, now=now, tz=tz)
        except sqlite3.Error:
            logger.warning("기록 DB를 읽지 못해 이번 확인은 건너뜁니다.", exc_info=True)
            return 0
        sent = 0
        for due in due_alerts(
            alerts,
            goals,
            now=now,
            seconds_by_process=by_process,
            goal_seconds=goal_seconds,
            already_fired=fired,
        ):
            if not store.alerts.mark_fired(due.alert.id, day, due.alert):
                continue  # 다른 곳에서 먼저 알렸거나, 그새 규칙이 지워지거나 바뀌었다(다음 확인에서 바뀐 규칙으로 다시 평가한다)
            title, body = describe(due)
            if notify(title, body, goal_url(due.alert.goal_id)):
                sent += 1
                logger.info("알림을 띄웠습니다(규칙 %d).", due.alert.id)
            else:
                logger.warning("알림을 띄우지 못했습니다(규칙 %d). 오늘은 다시 알리지 않습니다.", due.alert.id)
        return sent
