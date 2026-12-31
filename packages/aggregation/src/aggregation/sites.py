"""구간의 브라우저 하나에 대한 사이트(도메인)별 사용 시간. 사이트는 foreground일 때만 알 수 있어 background가 없다."""

import sqlite3
from datetime import datetime
from typing import TypedDict

from aggregation.ticks import IDLE_THRESHOLD_SECONDS, foreground_kind, gap_seconds, utc_iso


class SiteUsage(TypedDict):
    """사이트(도메인) 하나의 구간 내 사용 시간. 사이트는 foreground일 때만 알 수 있어서
    background가 없고, active_seconds + idle_seconds == total_seconds다."""

    domain: str
    active_seconds: float
    idle_seconds: float
    total_seconds: float


class SiteRangeUsage(TypedDict):
    """site_usage_by_range()의 반환 모양."""

    start: str
    end: str
    by_site: list[SiteUsage]


def site_usage_by_range(
    conn: sqlite3.Connection,
    process: str,
    start: datetime,
    end: datetime,
    *,
    idle_threshold_seconds: float = IDLE_THRESHOLD_SECONDS,
) -> SiteRangeUsage:
    """[start, end) 구간에서 process(브라우저)가 foreground였던 시간을 사이트(도메인)별
    active/idle로 집계한다.

    recorder가 틱에 사이트를 적어 둔 경우(브라우저가 foreground일 때)만 센다. 같은 사이트라도
    브라우저가 다르면 따로 집계한다 — 호출부가 어느 브라우저인지 고른다. 간격 상한과
    active/idle 판정은 usage_by_range와 같은 규칙이다(`aggregation.ticks`의 gap_seconds, foreground_kind).
    사이트를 알아내지 못한 틱의 시간은 어느 사이트에도 들어가지 않으므로 사이트 합은 그
    브라우저의 foreground 시간보다 작거나 같다. 집중 시간 내림차순, 같으면 전체 시간,
    그래도 같으면 이름순이다.
    """
    start_iso = utc_iso(start)
    end_iso = utc_iso(end)
    # 틱이 한 달에 수백만 개일 수 있어 파이썬 리스트에 올리지 않는다. 다음 틱 시각은 LEAD로
    # 구하고(간격 계산에는 구간 안의 모든 틱이 필요하다), 이 브라우저의 사이트 있는 틱만 바깥
    # 쿼리에서 걸러 한 줄씩 흘려 읽는다. 구간 안의 마지막 틱은 다음 틱이 없어 빠진다.
    rows = conn.execute(
        "SELECT sampled_at, next_sampled_at, domain, since_last_input FROM ("
        "  SELECT ticks.sampled_at AS sampled_at, "
        "         LEAD(ticks.sampled_at) OVER (ORDER BY ticks.sampled_at) AS next_sampled_at, "
        "         sites.domain AS domain, "
        "         ticks.seconds_since_last_input AS since_last_input, "
        "         processes.name AS process_name "
        "  FROM ticks "
        "  LEFT JOIN sites ON sites.id = ticks.foreground_site_id "
        "  LEFT JOIN processes ON processes.id = ticks.foreground_process_id "
        "  WHERE ticks.sampled_at >= ? AND ticks.sampled_at < ?"
        ") WHERE process_name = ? AND domain IS NOT NULL AND next_sampled_at IS NOT NULL",
        (start_iso, end_iso, process),
    )

    totals: dict[str, dict[str, float]] = {}
    for sampled_at, next_sampled_at, domain, since_last_input in rows:
        gap = gap_seconds(sampled_at, next_sampled_at)
        if gap is None:
            continue
        kind = foreground_kind(since_last_input, idle_threshold_seconds)
        parts = totals.setdefault(domain, {"active": 0.0, "idle": 0.0})
        parts[kind] += gap

    by_site: list[SiteUsage] = [
        {
            "domain": domain,
            "active_seconds": parts["active"],
            "idle_seconds": parts["idle"],
            "total_seconds": parts["active"] + parts["idle"],
        }
        for domain, parts in totals.items()
    ]
    # 밀리초로 반올림해 비교한다(float 합 오차로 동률 판정이 깨지지 않게 — usage_by_range와 같다).
    by_site.sort(
        key=lambda row: (
            -round(row["active_seconds"], 3),
            -round(row["total_seconds"], 3),
            row["domain"],
        )
    )
    return {"start": start_iso, "end": end_iso, "by_site": by_site}



def is_missing_site_schema(error: sqlite3.OperationalError) -> bool:
    """사이트 테이블/컬럼이 생기기 전의 옛 DB에서 난 오류인지(다른 DB 오류와 구분). 읽는 쪽은 이 DB를 고치지 않고 사이트 시간을 없는 것으로 본다."""
    message = str(error)
    return "no such table: sites" in message or "foreground_site_id" in message
