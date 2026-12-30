"""하루 보고서·보고서 알림 설정·(옛) 목표별 보고서 메일 일정(docs/goals.md "하루 보고서"). 모두 이 PC에만 저장된다.

작성한 보고서는 바꾸지 않는다 — 바꿀 수 있는 것은 회고와 알린 시각(처음 한 번)뿐이고, 스키마의 트리거가 마지막 방어선이다.
목표별 메일 일정은 서버 구독 전의 옛 값이라 신청 폼의 처음 값으로만 쓰고 신청하면 지운다(docs/server.md).
"""

import json
from collections.abc import Sequence
from datetime import date
from typing import Any

from goals.alerts import ReportSchedule, ScheduleSpec, validate_schedule
from goals.daily_report import DEFAULT_SETTINGS, DailyReport, ReportGoal, ReportSettings, validate_reflection, validate_settings
from goals.errors import GoalNotFoundError
from goals.store.db import GoalsDb

_SCHEDULE_COLUMNS = "goal_id, enabled, frequency, weekday, day_of_month, send_time, created_at, updated_at"


class ReportStore:
    def __init__(self, db: GoalsDb) -> None:
        self._db = db

    # --- 하루 보고서 ---

    def settings(self) -> ReportSettings:
        """한 번도 정하지 않았으면 기본값(켜짐, 09:00, updated_at None)."""
        row = self._db.conn.execute("SELECT enabled, send_time, updated_at FROM daily_report_settings WHERE id = 1").fetchone()
        if row is None:
            return DEFAULT_SETTINGS
        enabled, send_time, updated_at = row
        return ReportSettings(bool(enabled), send_time, updated_at)

    def set_settings(self, *, enabled: Any, send_time: Any) -> ReportSettings:
        spec = validate_settings(enabled=enabled, send_time=send_time)
        with self._db.write():
            # 같은 값이면 적지 않는다 — updated_at이 바뀌면 받을 시각이 지난 날의 알림이 건너뛰어진다.
            current = self.settings()
            if (current.enabled, current.send_time) != (spec.enabled, spec.send_time):
                self._db.conn.execute(
                    "INSERT INTO daily_report_settings (id, enabled, send_time, updated_at) VALUES (1, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET enabled = excluded.enabled, send_time = excluded.send_time, updated_at = excluded.updated_at",
                    (int(spec.enabled), spec.send_time, self._db.timestamp()),
                )
        return self.settings()

    def get(self, day: date) -> DailyReport | None:
        conn = self._db.conn
        row = conn.execute(
            "SELECT written_at, notified_at, reflection, reflection_updated_at FROM daily_reports WHERE day = ?", (day.isoformat(),)
        ).fetchone()
        if row is None:
            return None
        written_at, notified_at, reflection, reflection_updated_at = row
        goal_rows = conn.execute(
            "SELECT goal_id, goal_name, minutes, target_minutes, streak, links FROM daily_report_goals WHERE day = ? ORDER BY position",
            (day.isoformat(),),
        ).fetchall()
        goals = tuple(
            ReportGoal(goal_id, name, minutes, target, streak, tuple((link_name, link_minutes) for link_name, link_minutes in json.loads(links)))
            for goal_id, name, minutes, target, streak, links in goal_rows
        )
        return DailyReport(day, written_at, notified_at, reflection, reflection_updated_at, goals)

    def write(self, day: date, goals: Sequence[ReportGoal]) -> DailyReport:
        """**한 번만** 작성한다 — 이미 있으면 바꾸지 않고 있는 것을 돌려준다. notifier와 hub가 같은 날을 동시에 작성해도
        한 트랜잭션 안에서 보고 쓰므로 하나만 남는다. goals는 보고서에 실을 순서대로다."""
        ids = [goal.goal_id for goal in goals]
        if len(set(ids)) != len(ids):
            raise ValueError("한 보고서에 같은 목표가 두 번 있다")
        with self._db.write():
            conn = self._db.conn
            if conn.execute("SELECT 1 FROM daily_reports WHERE day = ?", (day.isoformat(),)).fetchone() is None:
                conn.execute("INSERT INTO daily_reports (day, written_at) VALUES (?, ?)", (day.isoformat(), self._db.timestamp()))
                conn.executemany(
                    "INSERT INTO daily_report_goals (day, goal_id, position, goal_name, minutes, target_minutes, streak, links) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            day.isoformat(), goal.goal_id, position, goal.goal_name, goal.minutes, goal.target_minutes, goal.streak,
                            json.dumps([[name, minutes] for name, minutes in goal.links], ensure_ascii=False),
                        )
                        for position, goal in enumerate(goals)
                    ],
                )
        written = self.get(day)
        assert written is not None
        return written

    def mark_notified(self, day: date, settings: ReportSettings) -> bool:
        """알렸다고 **먼저** 적는다 — 처음 적으면 True이고 호출부는 그때만 띄운다(실패해도 그날은 다시 알리지 않는다).
        settings는 호출부가 알릴지 판단한 설정이다. 그사이 사용자가 끄거나 시각을 바꿨으면 적지 않는다(옛 설정으로 띄우지 않게)."""
        with self._db.write():
            if self.settings() != settings:
                return False
            changed = self._db.conn.execute(
                "UPDATE daily_reports SET notified_at = ? WHERE day = ? AND notified_at IS NULL", (self._db.timestamp(), day.isoformat())
            ).rowcount
        return changed == 1

    def set_reflection(self, day: date, reflection: Any) -> DailyReport:
        """빈 글이면 지운다. 보고서가 없으면 LookupError."""
        text = validate_reflection(reflection)
        with self._db.write():
            changed = self._db.conn.execute(
                "UPDATE daily_reports SET reflection = ?, reflection_updated_at = ? WHERE day = ?",
                (text, self._db.timestamp(), day.isoformat()),
            ).rowcount
            if changed == 0:
                raise LookupError(f"{day.isoformat()}의 보고서가 없어요.")
        saved = self.get(day)
        assert saved is not None
        return saved

    # --- 목표별 보고서 메일 일정(옛 값) ---

    def schedule(self, goal_id: int) -> ReportSchedule | None:
        row = self._db.conn.execute(f"SELECT {_SCHEDULE_COLUMNS} FROM goal_report_schedules WHERE goal_id = ?", (goal_id,)).fetchone()
        if row is None:
            return None
        goal_id, enabled, frequency, weekday, day_of_month, send_time, created, updated = row
        return ReportSchedule(goal_id, bool(enabled), frequency, weekday, day_of_month, send_time, created, updated)

    def set_schedule(self, goal_id: int, *, enabled: Any, frequency: Any, weekday: Any, day_of_month: Any, send_time: Any) -> ReportSchedule:
        spec: ScheduleSpec = validate_schedule(enabled=enabled, frequency=frequency, weekday=weekday, day_of_month=day_of_month, send_time=send_time)
        with self._db.write():
            self._db.require_goal(goal_id)
            now = self._db.timestamp()
            self._db.conn.execute(
                "INSERT INTO goal_report_schedules (goal_id, enabled, frequency, weekday, day_of_month, send_time, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(goal_id) DO UPDATE SET enabled = excluded.enabled, frequency = excluded.frequency, "
                "weekday = excluded.weekday, day_of_month = excluded.day_of_month, send_time = excluded.send_time, "
                "updated_at = excluded.updated_at",
                (goal_id, int(spec.enabled), spec.frequency, spec.weekday, spec.day_of_month, spec.send_time, now, now),
            )
            saved = self.schedule(goal_id)
        assert saved is not None
        return saved

    def delete_schedule(self, goal_id: int) -> None:
        """일정이 없으면 GoalNotFoundError."""
        with self._db.write():
            if self._db.conn.execute("DELETE FROM goal_report_schedules WHERE goal_id = ?", (goal_id,)).rowcount == 0:
                raise GoalNotFoundError(goal_id)

    def clear_schedules(self) -> int:
        with self._db.write():
            return self._db.conn.execute("DELETE FROM goal_report_schedules").rowcount
