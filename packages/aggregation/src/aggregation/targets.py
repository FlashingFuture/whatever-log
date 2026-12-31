"""목표 수행 시간에 넣는 측정: 프로세스별 활성 시간과 (브라우저, 도메인)별 활성 시간. 목표의 규칙은 모른다(`goals.compute_progress`)."""

import sqlite3
from collections.abc import Iterable
from datetime import datetime

from aggregation.processes import usage_by_range
from aggregation.sites import is_missing_site_schema, site_usage_by_range


def active_seconds_by_target(
    conn: sqlite3.Connection,
    start: datetime,
    end: datetime,
    browsers: Iterable[str],
) -> tuple[dict[str, float], dict[tuple[str, str], float]]:
    """[start, end) 구간의 프로세스별 활성 시간(초)과, browsers 각각의 (브라우저, 도메인)별 활성 시간(초).

    목표 수행 시간(`goals.compute_progress`)에 넣는 모양 그대로다 — hub(목표 진행·오늘의 알림), 동기화(날짜별 달성), 알림 에이전트가 같은 측정을 쓴다.
    사이트 컬럼이 없는 옛 DB는 사이트 시간을 0으로 본다(그 밖의 DB 오류는 그대로 던진다).
    """
    usage = usage_by_range(conn, start, end)
    by_process = {row["process"]: row["active_seconds"] for row in usage["by_process"]}
    by_site: dict[tuple[str, str], float] = {}
    for browser in set(browsers):
        try:
            rows = site_usage_by_range(conn, browser, start, end)["by_site"]
        except sqlite3.OperationalError as error:
            if not is_missing_site_schema(error):
                raise
            rows = []
        for row in rows:
            by_site[(browser, row["domain"])] = row["active_seconds"]
    return by_process, by_site
