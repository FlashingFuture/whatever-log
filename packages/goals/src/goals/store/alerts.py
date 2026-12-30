"""알림 규칙과 알린 기록(docs/goals.md "알림"). 이 PC에만 저장되고 목표를 지우면 함께 지워진다(ON DELETE CASCADE).

규칙의 원본(입력 검사·평가)은 goals.alerts다.
"""

from datetime import date, timedelta
from typing import Any

from goals.alerts import MAX_ALERTS_PER_GOAL, AlertSpec, GoalAlert, validate_alert
from goals.errors import FieldError, GoalNotFoundError, GoalValidationError, StaleRevisionError
from goals.store.db import GoalsDb
from goals.store.rows import read_goal, weekday_mask, weekdays_from_mask

_COLUMNS = "id, goal_id, target_name, deadline, min_minutes, weekdays, enabled, created_at, updated_at, revision"


def _alert_from_row(row: tuple[Any, ...]) -> GoalAlert:
    alert_id, goal_id, target, deadline, minutes, mask, enabled, created, updated, revision = row
    return GoalAlert(alert_id, goal_id, target, deadline, minutes, weekdays_from_mask(mask), bool(enabled), created, updated, revision)


class AlertStore:
    def __init__(self, db: GoalsDb) -> None:
        self._db = db

    def list(self, goal_id: int | None = None) -> list[GoalAlert]:
        """만든 순서. goal_id를 주면 그 목표의 것만."""
        if goal_id is None:
            rows = self._db.conn.execute(f"SELECT {_COLUMNS} FROM goal_alerts ORDER BY id").fetchall()
        else:
            rows = self._db.conn.execute(f"SELECT {_COLUMNS} FROM goal_alerts WHERE goal_id = ? ORDER BY id", (goal_id,)).fetchall()
        return [_alert_from_row(row) for row in rows]

    def get(self, alert_id: int) -> GoalAlert | None:
        row = self._db.conn.execute(f"SELECT {_COLUMNS} FROM goal_alerts WHERE id = ?", (alert_id,)).fetchone()
        return None if row is None else _alert_from_row(row)

    def create(self, goal_id: int, *, target_process: Any, deadline: Any, min_minutes: Any, weekdays: Any, enabled: Any) -> GoalAlert:
        """입력 오류와 개수 상한(목표당 MAX_ALERTS_PER_GOAL개)은 GoalValidationError, 없는 목표는 GoalNotFoundError."""
        fields = {"target_process": target_process, "deadline": deadline, "min_minutes": min_minutes, "weekdays": weekdays, "enabled": enabled}
        with self._db.write():
            goal = read_goal(self._db.conn, goal_id)
            if goal is None:
                raise GoalNotFoundError(goal_id)
            spec: AlertSpec = validate_alert(linked_processes=goal.processes, **fields)
            (count,) = self._db.conn.execute("SELECT COUNT(*) FROM goal_alerts WHERE goal_id = ?", (goal_id,)).fetchone()
            if count >= MAX_ALERTS_PER_GOAL:
                raise GoalValidationError([FieldError("alerts", "too_many", f"알림은 목표마다 {MAX_ALERTS_PER_GOAL}개까지 만들 수 있어요.")])
            now = self._db.timestamp()
            alert_id = self._db.next_id("goal_alerts")
            self._db.conn.execute(
                "INSERT INTO goal_alerts (id, goal_id, target_name, target_key, deadline, min_minutes, weekdays, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    alert_id,
                    goal_id,
                    spec.target_process,
                    spec.target_key,
                    spec.deadline,
                    spec.min_minutes,
                    weekday_mask(spec.weekdays),
                    int(spec.enabled),
                    now,
                    now,
                ),
            )
            created = self.get(alert_id)
        assert created is not None
        return created

    def update(
        self,
        alert_id: int,
        *,
        target_process: Any,
        deadline: Any,
        min_minutes: Any,
        weekdays: Any,
        enabled: Any,
        base_revision: int | None = None,
    ) -> GoalAlert:
        """통째로 바꾸고 판 번호가 1 오른다. 없는 id는 GoalNotFoundError, base_revision이 지금 판과 다르면 StaleRevisionError.
        마감 시각이나 조건이 바뀌면 오늘 이미 알린 기록을 지운다 — 고친 규칙이 오늘 다시 평가받는다(켜짐만 바뀌면 그대로)."""
        fields = {"target_process": target_process, "deadline": deadline, "min_minutes": min_minutes, "weekdays": weekdays, "enabled": enabled}
        with self._db.write():
            current = self.get(alert_id)
            goal = None if current is None else read_goal(self._db.conn, current.goal_id)
            if current is None or goal is None:
                raise GoalNotFoundError(alert_id)
            if base_revision is not None and base_revision != current.revision:
                raise StaleRevisionError(f"알림 규칙 {alert_id}의 판이 {base_revision}에서 {current.revision}로 바뀌었어요.")
            spec = validate_alert(linked_processes=goal.processes, **fields)
            self._db.conn.execute(
                "UPDATE goal_alerts SET target_name = ?, target_key = ?, deadline = ?, min_minutes = ?, weekdays = ?, "
                "enabled = ?, updated_at = ?, revision = revision + 1 WHERE id = ?",
                (
                    spec.target_process,
                    spec.target_key,
                    spec.deadline,
                    spec.min_minutes,
                    weekday_mask(spec.weekdays),
                    int(spec.enabled),
                    self._db.timestamp(),
                    alert_id,
                ),
            )
            if (current.target_process, current.deadline, current.min_minutes) != (spec.target_process, spec.deadline, spec.min_minutes):
                self._db.conn.execute("DELETE FROM goal_alert_log WHERE alert_id = ?", (alert_id,))
            updated = self.get(alert_id)
        assert updated is not None
        return updated

    def delete(self, alert_id: int) -> None:
        with self._db.write():
            if self._db.conn.execute("DELETE FROM goal_alerts WHERE id = ?", (alert_id,)).rowcount == 0:
                raise GoalNotFoundError(alert_id)

    def fired_ids(self, day: date) -> set[int]:
        rows = self._db.conn.execute("SELECT alert_id FROM goal_alert_log WHERE day = ?", (day.isoformat(),)).fetchall()
        return {alert_id for (alert_id,) in rows}

    def mark_fired(self, alert_id: int, day: date, evaluated: GoalAlert | None = None) -> bool:
        """처음 적으면 True — 호출부는 True일 때만 알린다. 이미 적혀 있거나(다른 프로세스가 먼저), 규칙이 지워졌거나,
        **평가한 뒤에 규칙이 바뀌었으면**(evaluated와 대상·마감·최소 시간·요일·켜짐이 다르면) False이고 아무것도 적지 않는다 —
        낡은 조건의 판단으로 오늘 기록을 남겨 새 조건의 알림을 막지 않게. 30일이 지난 기록은 함께 지운다."""
        with self._db.write():
            current = self.get(alert_id)
            if current is None:
                return False
            if evaluated is not None and (
                (current.target_process, current.deadline, current.min_minutes, current.weekdays, current.enabled)
                != (evaluated.target_process, evaluated.deadline, evaluated.min_minutes, evaluated.weekdays, evaluated.enabled)
            ):
                return False
            inserted = self._db.conn.execute(
                "INSERT OR IGNORE INTO goal_alert_log (alert_id, day, fired_at) VALUES (?, ?, ?)",
                (alert_id, day.isoformat(), self._db.timestamp()),
            ).rowcount
            self._db.conn.execute("DELETE FROM goal_alert_log WHERE day < ?", ((day - timedelta(days=30)).isoformat(),))
        return inserted == 1
