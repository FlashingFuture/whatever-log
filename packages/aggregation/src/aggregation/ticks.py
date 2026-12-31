"""틱을 구간으로 푸는 공통 규칙: 다음 틱까지를 그 틱의 길이로 보고(긴 간격은 뺀다), foreground/창 목록으로 active·idle·background를 가른다.

recorder.db는 특정 기간을 따로 저장하지 않고 모든 틱을 계속 쌓아두기만 한다(apps/recorder/src/recorder/storage.py) — 집계는 조회 시점에
임의의 구간으로 걸러서 한다. "오늘/이번 주" 같은 경계는 호출부가 정한다(지금은 apps/ui가 로컬 타임존 기준으로 계산해서 hub에 넘긴다).
프로세스별·사이트별·칸별 집계(processes·sites·buckets)가 모두 이 규칙을 쓴다.
"""

import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime

# 연속된 두 틱 사이의 시간을 그 구간의 길이로 본다. 이 값보다 긴 간격은 PC
# 절전/종료나 recorder 중단으로 보고 집계에서 뺀다 — 안 그러면 잠들기 직전
# 상태가 잠들어 있던 시간 전부를 떠안아 버린다.
MAX_GAP_SECONDS = 120.0

# seconds_since_last_input이 이 값 이상이면 그 구간 내내 idle이었다고 본다.
# 근거와 다른 툴들과 비교한 내용은 docs/recorder.md에 정리했다
# — 정답이 있는 값이 아니라 보정이 필요한 잠정값이다.
IDLE_THRESHOLD_SECONDS = 90.0


def utc_iso(moment: datetime) -> str:
    """sampled_at은 UTC ISO 문자열로 저장돼 있고 문자열로 비교한다 — 경계도 같은 UTC 표기로 맞춘다(+09:00이 붙은 채 비교하면 같은 시각이어도 순서가 달라진다)."""
    return moment.astimezone(UTC).isoformat()


def gap_seconds(sampled_at: str, next_sampled_at: str) -> float | None:
    """한 틱이 대표하는 구간의 길이(다음 틱까지). 절전·중단으로 보이는 긴 간격은 None."""
    gap = (
        datetime.fromisoformat(next_sampled_at) - datetime.fromisoformat(sampled_at)
    ).total_seconds()
    return None if gap > MAX_GAP_SECONDS else gap


def foreground_kind(since_last_input: float, idle_threshold_seconds: float) -> str:
    """foreground였던 구간이 active인지 idle인지."""
    return "active" if since_last_input < idle_threshold_seconds else "idle"


def intervals(
    conn: sqlite3.Connection,
    start_iso: str,
    end_iso: str,
    idle_threshold_seconds: float,
    *,
    only_process: str | None = None,
) -> Iterator[tuple[datetime, str, str, float]]:
    """[start, end)의 틱을 (구간 시작 시각, 프로세스, 분류, 길이(초))로 풀어서 내놓는다.

    분류는 "active"/"idle"/"background" 중 하나다. 전체 집계와 구간별 집계가 같은
    규칙(간격 상한, foreground 합치기, idle 판정)을 쓰도록 한곳에 둔다.
    only_process를 주면 그 프로세스의 구간만 내놓는다 — 간격 계산에는 틱이 모두
    필요하지만, 창 목록 조회는 그 프로세스 것만 읽으면 된다.
    """
    ticks = conn.execute(
        "SELECT ticks.id, ticks.sampled_at, processes.name, ticks.seconds_since_last_input "
        "FROM ticks LEFT JOIN processes ON processes.id = ticks.foreground_process_id "
        "WHERE ticks.sampled_at >= ? AND ticks.sampled_at < ? "
        "ORDER BY ticks.sampled_at",
        (start_iso, end_iso),
    ).fetchall()

    if len(ticks) < 2:
        return

    # 틱 id를 모아서 IN (...)에 바인딩하지 않는다 — recorder는 --interval 1초도
    # 허용하는데, 그 간격으로 24시간이면 틱이 8만 개를 넘어 SQLite의 파라미터
    # 개수 한도(기본 32766개)를 넘길 수 있다. 대신 틱과 같은 sampled_at 범위로
    # 직접 조인한다.
    windowed_query = (
        "SELECT tick_windowed_processes.tick_id, processes.name "
        "FROM tick_windowed_processes "
        "JOIN processes ON processes.id = tick_windowed_processes.process_id "
        "JOIN ticks ON ticks.id = tick_windowed_processes.tick_id "
        "WHERE ticks.sampled_at >= ? AND ticks.sampled_at < ?"
    )
    windowed_params: tuple[str, ...] = (start_iso, end_iso)
    if only_process is not None:
        windowed_query += " AND processes.name = ?"
        windowed_params += (only_process,)
    windowed_rows = conn.execute(windowed_query, windowed_params).fetchall()

    windowed_by_tick: dict[int, set[str]] = {}
    for tick_id, name in windowed_rows:
        windowed_by_tick.setdefault(tick_id, set()).add(name)

    for (tick_id, sampled_at, fg_name, since_last_input), (_, next_sampled_at, _, _) in zip(
        ticks, ticks[1:]
    ):
        gap = gap_seconds(sampled_at, next_sampled_at)
        if gap is None:
            continue
        started = datetime.fromisoformat(sampled_at)

        # get_foreground_process_name()과 get_windowed_process_names()는
        # 서로 독립적으로 조회된다(window_snapshot.py) — 제목 없는 foreground
        # 창은 창 목록 필터(GetWindowTextLengthW == 0 제외)에서 빠질 수 있다.
        # foreground를 열려 있던 프로세스 집합에 직접 합쳐야 누락 없이 active/idle
        # 로 분류된다.
        open_names = windowed_by_tick.get(tick_id, set())
        if fg_name is not None:
            open_names = open_names | {fg_name}

        for name in open_names:
            if only_process is not None and name != only_process:
                continue
            if name != fg_name:
                kind = "background"
            else:
                kind = foreground_kind(since_last_input, idle_threshold_seconds)
            yield started, name, kind, gap
