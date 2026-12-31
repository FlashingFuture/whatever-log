"""한 프로세스의 사용 시간을 호출부가 정한 칸(시간별·날짜별)으로 나눠 집계한다. 달력은 모른다 — 칸 경계는 호출부가 넘긴다."""

import sqlite3
from bisect import bisect_right
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TypedDict

from aggregation.ticks import IDLE_THRESHOLD_SECONDS, intervals


class BucketUsage(TypedDict):
    """process_usage_by_bucket()의 한 칸. 경계는 [start, end)이고, 세 값의 의미는
    ProcessUsage와 같다."""

    start: str
    end: str
    active_seconds: float
    idle_seconds: float
    background_seconds: float
    total_seconds: float


class ProcessSeries(TypedDict):
    """process_usage_by_bucket()의 반환 모양."""

    process: str
    buckets: list[BucketUsage]


def process_usage_by_bucket(
    conn: sqlite3.Connection,
    process: str,
    edges: Sequence[datetime],
    *,
    idle_threshold_seconds: float = IDLE_THRESHOLD_SECONDS,
) -> ProcessSeries:
    """한 프로세스의 사용 시간을 edges가 나누는 칸([e0,e1), [e1,e2), ...)별로 집계한다.

    칸 경계(예: 하루의 시간별, 한 주의 날짜별)는 로컬 타임존·일광절약시간을
    아는 호출부가 정해서 넘긴다 — 여기서 달력을 계산하지 않는다. 각 틱이 대표하는
    구간은 그 틱의 시각이 속한 칸에 통째로 넣는다(칸 경계에 걸친 한 틱의 구간까지
    쪼개지는 않는다. 틱 간격은 최대 2분이라 오차가 그 이내다).

    edges는 오름차순이어야 하고 2개 이상이어야 한다. 데이터가 없는 칸도 0으로
    채워서, 칸 수는 항상 len(edges) - 1이다.
    """
    if len(edges) < 2:
        raise ValueError("edges는 2개 이상이어야 합니다.")
    utc_edges = [edge.astimezone(UTC) for edge in edges]
    if any(later <= earlier for earlier, later in zip(utc_edges, utc_edges[1:])):
        raise ValueError("edges는 오름차순이어야 합니다.")

    sums = [{"active": 0.0, "idle": 0.0, "background": 0.0} for _ in range(len(edges) - 1)]
    for started, _, kind, gap in intervals(
        conn,
        utc_edges[0].isoformat(),
        utc_edges[-1].isoformat(),
        idle_threshold_seconds,
        only_process=process,
    ):
        index = bisect_right(utc_edges, started) - 1
        sums[index][kind] += gap

    buckets: list[BucketUsage] = [
        {
            "start": utc_edges[i].isoformat(),
            "end": utc_edges[i + 1].isoformat(),
            "active_seconds": part["active"],
            "idle_seconds": part["idle"],
            "background_seconds": part["background"],
            "total_seconds": part["active"] + part["idle"] + part["background"],
        }
        for i, part in enumerate(sums)
    ]
    return {"process": process, "buckets": buckets}
