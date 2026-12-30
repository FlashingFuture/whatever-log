"""goals.db 연결 하나와 그 위의 공통 일 — 쓰기 트랜잭션, 시계, 다시 쓰지 않는 번호, 동기화 보조 값 읽기.

저장소의 각 부분(목표·알림·보고서·동기화·스냅샷·할 일)이 이것 하나를 나눠 받는다. 여러 프로세스가 같은 파일을 열 수 있게 WAL로 두고,
쓰기는 BEGIN IMMEDIATE로 직렬화한다. 읽기는 한 문장으로 끝내 다른 프로세스의 쓰기와 섞여도 일관된 결과를 본다.
"""

import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from goals.errors import GoalNotFoundError, StaleSyncError

# sync_meta의 키. 세대는 계정 정리(sync.reset)마다 올라가고 지워지지 않는다 — 에이전트가 주기 시작 때 읽어 두고 쓸 때마다 확인한다.
META_SYNC_ENABLED = "sync_enabled"
META_ACCOUNT_EMAIL = "account_email"
META_GENERATION = "sync_generation"
# 계정이 바뀌어도 같은 기기라 sync.reset이 지우지 않는다.
META_DEVICE_ID = "device_id"


class GoalsDb:
    def __init__(self, path: Path, now: Callable[[], datetime], id_sources: Mapping[str, tuple[tuple[str, str], ...]]) -> None:
        """id_sources는 번호를 받는 이름 → 카운터 줄이 없던 파일에서 이미 쓴 번호를 찾을 (표, 칸)들이다(schema.ID_SOURCES)."""
        self.now = now
        self._id_sources = id_sources
        Path(path).parent.mkdir(parents=True, exist_ok=True)  # 배포 모양의 데이터 폴더는 처음 쓸 때 만든다
        self.conn = sqlite3.connect(path, isolation_level=None, timeout=5.0)
        try:
            self.conn.execute("PRAGMA journal_mode = WAL")
            self.conn.execute("PRAGMA synchronous = NORMAL")
            self.conn.execute("PRAGMA foreign_keys = ON")
        except BaseException:
            self.conn.close()
            raise

    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def write(self, expect_generation: int | None = None) -> Iterator[None]:
        """실패하면 전부 되돌린다. COMMIT 자체가 실패해도(디스크 가득 참 등) 트랜잭션이 열린 채 남지 않게 한다.
        expect_generation이 있으면 잠근 직후 동기화 세대를 확인한다(다르면 StaleSyncError — 아무것도 쓰지 않는다)."""
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            if expect_generation is not None and self.generation() != expect_generation:
                raise StaleSyncError("동기화가 시작된 뒤 계정이 정리되었어요.")
            yield
            self.conn.execute("COMMIT")
        except BaseException:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise

    def timestamp(self) -> str:
        return self.now().astimezone(UTC).isoformat()

    def local_today(self) -> date:
        return self.now().astimezone().date()

    def next_id(self, name: str) -> int:
        """(쓰기 트랜잭션 안) 지운 번호를 다시 주지 않는다 — 지운 것을 가리키던 요청(다른 탭의 수정·삭제)이 새 줄에 닿지 않게.
        카운터 줄이 아직 없는 옛 파일에서도 지운 목표의 남은 기록(스냅샷·보고서)과 겹치지 않게 그 번호들보다 크게 준다."""
        if name not in self._id_sources:
            raise ValueError(f"번호를 받지 않는 이름이에요: {name!r}")
        counter = self.conn.execute("SELECT last_id FROM id_counters WHERE name = ?", (name,)).fetchone()
        highest = counter[0] if counter else 0
        for table, column in self._id_sources[name]:
            (used,) = self.conn.execute(f"SELECT MAX({column}) FROM {table}").fetchone()
            highest = max(highest, used or 0)
        self.conn.execute(
            "INSERT INTO id_counters (name, last_id) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET last_id = excluded.last_id",
            (name, highest + 1),
        )
        return highest + 1

    def meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM sync_meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def generation(self) -> int:
        raw = self.meta(META_GENERATION)
        try:
            return int(raw) if raw is not None else 0
        except ValueError:
            return 0

    def require_goal(self, goal_id: int) -> None:
        if self.conn.execute("SELECT 1 FROM goals WHERE id = ?", (goal_id,)).fetchone() is None:
            raise GoalNotFoundError(goal_id)

    def goal_is_local_only(self, goal_id: int) -> bool:
        row = self.conn.execute("SELECT sync_state FROM goals WHERE id = ?", (goal_id,)).fetchone()
        return row is not None and row[0] == "local_only"
