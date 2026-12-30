"""하루 스냅샷 — 어떤 날에 적용된 목표 설정의 기록(지난 날은 바뀌지 않는다, docs/goals.md).

목표 설정(이름·목표 시간·요일·기간·연결)을 바꾸는 쓰기는 모두 같은 트랜잭션 안에서 두 가지를 한다: 바꾸기 **직전**에 지난 날 중 기록이 없는 날을
그때의 설정으로 메우고(freeze_past_days), 바꾼 **뒤**에 오늘을 새 설정으로 다시 쓴다(after_change). 마지막으로 바꾼 뒤의 날은 기록이 없어도
지금 설정이 곧 그날의 설정이라(goals.targets가 그렇게 읽는다) 하루마다 따로 기록할 필요가 없다 — 앱이 꺼져 있던 날도 다음에 바꿀 때 정확히 메워진다.
"""

from datetime import UTC, date, datetime, timedelta

from goals.links import KIND_PROCESS, KIND_SITE
from goals.models import GoalSnapshot, LinkMinutes, SiteTarget
from goals.store.db import GoalsDb
from goals.store.rows import read_goals, sites_from_names, sorted_link_minutes, sorted_processes


class SnapshotStore:
    def __init__(self, db: GoalsDb) -> None:
        self._db = db

    # --- 쓰기(목표를 바꾸는 쓰기 트랜잭션 안에서) ---

    def freeze_past_days(self, until: date | None = None) -> None:
        """마지막 스냅샷 다음 날부터 어제까지를 **지금(바꾸기 전) 설정**으로 기록한다 — 그 사이에는 바꾼 적이 없으니 정확하다.
        스냅샷이 하나도 없으면(이 기능 전의 데이터) 가장 먼저 만든 목표의 날부터 메운다(그 전의 이력은 알 수 없어 지금 설정이 가장 나은 추정이다)."""
        today = self._db.local_today() if until is None else until
        latest = self._latest_day()
        if latest is not None:
            day = latest + timedelta(days=1)
        else:
            (earliest,) = self._db.conn.execute("SELECT MIN(created_at) FROM goals").fetchone()
            if earliest is None:
                return
            day = datetime.fromisoformat(earliest).astimezone().date()
        while day < today:
            self._write(day)
            day += timedelta(days=1)

    def after_change(self) -> None:
        """시계가 뒤로 가서 오늘보다 늦은 날의 기록이 이미 있으면 쓰지 않는다(확정된 날을 덮지 않는다) — 목표 저장 자체는 그대로 성공한다."""
        today = self._db.local_today()
        latest = self._latest_day()
        if latest is None or latest <= today:
            self._write(today)

    def record_today(self, today: date) -> list[GoalSnapshot]:
        """오늘의 스냅샷을 지금 설정으로 기록한다. 목표를 바꾸는 쓰기는 이것을 스스로 하므로 보통은 부를 일이 없다. today는 **로컬** 날짜다.

        확정된 기록을 덮지 못하게 이미 기록된 가장 늦은 날보다 이른 날과, 시계의 UTC 날짜와 하루를 넘게 차이 나는 날은 ValueError다
        (어느 시간대의 "오늘"이어도 UTC 날짜와 하루 안쪽이다).
        """
        if not isinstance(today, date) or isinstance(today, datetime):
            raise ValueError("today는 날짜(date)여야 해요.")
        if abs((today - self._db.now().astimezone(UTC).date()).days) > 1:
            raise ValueError("today가 시계의 날짜와 하루를 넘게 차이 나요. 로컬 날짜를 넘겨 주세요.")
        with self._db.write():
            latest = self._latest_day()
            if latest is not None and today < latest:
                raise ValueError(f"{latest.isoformat()}까지 기록된 스냅샷이 있어 더 이른 날({today.isoformat()})은 바꿀 수 없어요(지난 날은 확정).")
            # 빈 날을 먼저 메운다 — 오늘을 먼저 쓰면 그 날들은 영영 "기록 없음"으로 남아 나중 설정으로 다시 계산된다.
            self.freeze_past_days(until=today)
            self._write(today)
        return self.snapshots(today)

    def _write(self, day: date) -> None:
        """그날 적용되지 않는 목표(요일·기간 밖)는 스냅샷에 넣지 않는다. 연결(goal_day_links)은 기간 안이면 요일과 무관하게 남긴다
        (수행 시간은 쉬는 날의 시간도 센다)."""
        conn, key, recorded_at = self._db.conn, day.isoformat(), self._db.timestamp()
        conn.execute("INSERT OR IGNORE INTO goal_snapshot_days (day) VALUES (?)", (key,))
        conn.execute("DELETE FROM goal_snapshots WHERE day = ?", (key,))
        conn.execute("DELETE FROM goal_day_links WHERE day = ?", (key,))
        for goal in read_goals(conn):
            if goal.covers(day):
                conn.executemany(
                    "INSERT INTO goal_day_links (day, goal_id, kind, name, daily_minutes) VALUES (?, ?, ?, ?, ?)",
                    [(key, goal.id, kind, name, goal.minutes_for(kind, name)) for kind, name in goal.links()],
                )
            if not goal.applies_on(day):
                continue
            conn.execute(
                "INSERT INTO goal_snapshots (day, goal_id, name, daily_target_minutes, recorded_at) VALUES (?, ?, ?, ?, ?)",
                (key, goal.id, goal.name, goal.daily_target_minutes, recorded_at),
            )
            conn.executemany(
                "INSERT INTO goal_snapshot_targets (day, goal_id, kind, name) VALUES (?, ?, ?, ?)",
                [(key, goal.id, kind, name) for kind, name in goal.links()],
            )

    def _latest_day(self) -> date | None:
        (latest,) = self._db.conn.execute(
            "SELECT MAX(day) FROM (SELECT day FROM goal_snapshot_days UNION ALL SELECT day FROM goal_snapshots)"
        ).fetchone()
        return None if latest is None else date.fromisoformat(latest)

    # --- 읽기(goals.targets.DayRecords) ---

    def recorded(self, day: date) -> bool:
        """기록했는데 목록이 비었으면 "그날 적용된 목표가 없었다"는 뜻이다(지금 설정으로 다시 계산하지 않는다)."""
        key = day.isoformat()
        row = self._db.conn.execute(
            "SELECT EXISTS(SELECT 1 FROM goal_snapshot_days WHERE day = ?) OR EXISTS(SELECT 1 FROM goal_snapshots WHERE day = ?)",
            (key, key),
        ).fetchone()
        return bool(row[0])

    def day_links(self, day: date) -> dict[int, tuple[tuple[str, ...], tuple[SiteTarget, ...]]] | None:
        """그날을 기록하지 않았으면 None — 마지막으로 바꾼 뒤의 날이라 지금 연결이 곧 그날의 연결이다.
        기록한 날에 없는 목표(그날 기간 밖이었거나 아직 없던 목표)는 그날 센 것이 없다."""
        if not self.recorded(day):
            return None
        grouped: dict[int, tuple[list[str], list[str]]] = {}
        for goal_id, kind, name in self._db.conn.execute("SELECT goal_id, kind, name FROM goal_day_links WHERE day = ?", (day.isoformat(),)):
            processes, sites = grouped.setdefault(goal_id, ([], []))
            (processes if kind == KIND_PROCESS else sites).append(name)
        return {goal_id: (sorted_processes(processes), sites_from_names(sites)) for goal_id, (processes, sites) in grouped.items()}

    def snapshots(self, day: date) -> list[GoalSnapshot]:
        """목표 id 순. 기록이 없을 때와 그날 적용된 목표가 없었을 때 모두 빈 목록이다(둘은 recorded로 가린다).
        하루 분도 같은 문장으로 읽는다 — 오늘의 기록을 다시 쓰는 중에 읽어도 연결과 하루 분이 다른 설정에서 오지 않는다."""
        rows = self._db.conn.execute(
            "SELECT s.goal_id, s.name, s.daily_target_minutes, t.kind, t.name, l.daily_minutes "
            "FROM goal_snapshots s "
            "LEFT JOIN goal_snapshot_targets t ON t.day = s.day AND t.goal_id = s.goal_id "
            "LEFT JOIN goal_day_links l ON l.day = t.day AND l.goal_id = t.goal_id AND l.kind = t.kind AND l.name = t.name "
            "WHERE s.day = ? ORDER BY s.goal_id",
            (day.isoformat(),),
        ).fetchall()
        grouped: dict[int, tuple[str, int, list[str], list[str], list[LinkMinutes]]] = {}
        for goal_id, name, minutes, kind, target, link_minutes in rows:
            _, _, processes, sites, per_link = grouped.setdefault(goal_id, (name, minutes, [], [], []))
            if kind == KIND_PROCESS:
                processes.append(target)
            elif kind == KIND_SITE:
                sites.append(target)
            if kind is not None and link_minutes is not None:
                per_link.append(LinkMinutes(kind, target, link_minutes))
        return [
            GoalSnapshot(
                day=day,
                goal_id=goal_id,
                name=name,
                daily_target_minutes=minutes,
                processes=sorted_processes(processes),
                sites=sites_from_names(sites),
                link_minutes=sorted_link_minutes(per_link),
            )
            for goal_id, (name, minutes, processes, sites, per_link) in grouped.items()
        ]
