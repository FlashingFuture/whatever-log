"""임의 구간(start~end)에 대해 프로세스별 사용 시간을 집계한다.

recorder.db는 특정 기간을 따로 저장하지 않고 모든 틱을 계속 쌓아두기만
한다(apps/recorder/src/recorder/storage.py) — 여기서 조회 시점에 임의의
구간으로 걸러서 집계한다. "오늘/이번 주" 같은 경계는 호출부가 정한다(지금은
apps/ui가 로컬 타임존 기준으로 계산해서 hub에 넘긴다).
"""

import sqlite3
from bisect import bisect_right
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, datetime
from typing import TypedDict

# 연속된 두 틱 사이의 시간을 그 구간의 길이로 본다. 이 값보다 긴 간격은 PC
# 절전/종료나 recorder 중단으로 보고 집계에서 뺀다 — 안 그러면 잠들기 직전
# 상태가 잠들어 있던 시간 전부를 떠안아 버린다.
_MAX_GAP_SECONDS = 120.0

# seconds_since_last_input이 이 값 이상이면 그 구간 내내 idle이었다고 본다.
# 근거와 다른 툴들과 비교한 내용은 docs/2026-10-idle-threshold.md에 정리했다
# — 정답이 있는 값이 아니라 보정이 필요한 잠정값이다.
IDLE_THRESHOLD_SECONDS = 90.0


class ProcessUsage(TypedDict):
    """프로세스 하나의 구간 내 사용 시간. 세 값은 서로 겹치지 않고
    active_seconds + idle_seconds + background_seconds == total_seconds다."""

    process: str
    active_seconds: float
    """foreground였고 동시에 idle이 아니었던 시간."""
    idle_seconds: float
    """foreground였지만 idle_threshold_seconds 이상 입력이 없었던(idle) 시간."""
    background_seconds: float
    """foreground가 아니었지만 창이 떠 있던(background) 시간."""
    total_seconds: float
    """위 세 값의 합."""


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


class TopProcess(TypedDict):
    """구간에서 가장 많이 쓴(집중 시간이 가장 긴) 프로세스."""

    process: str
    active_seconds: float


class RangeSummary(TypedDict):
    """구간 전체의 요약. 화면의 "총 사용 시간"과 "가장 많이 사용한 프로그램"이 이 값을 그대로 쓴다.

    정의를 한곳(여기)에 두는 이유: 이 숫자들은 화면뿐 아니라 목표 달성률·AI 보고서도 같은 뜻으로
    써야 한다. 클라이언트마다 다시 계산하면 정의가 갈라진다.
    """

    active_seconds: float
    """집중(active) 시간의 합. 프로세스는 겹쳐서 떠 있을 수 있어 전체(total)를 더하면 구간 길이를 넘지만,
    집중 시간은 한 순간에 하나뿐이라 합이 실제로 쓴 시간이 된다."""
    idle_seconds: float
    """유휴(idle) 시간의 합(foreground였지만 입력이 없던 시간)."""
    top: TopProcess | None
    """집중 시간이 가장 긴 프로세스. 집중 시간이 전부 0이면(또는 기록이 없으면) None."""


class RangeUsage(TypedDict):
    """usage_by_range()의 반환 모양."""

    start: str
    end: str
    by_process: list[ProcessUsage]
    summary: RangeSummary


def _gap_seconds(sampled_at: str, next_sampled_at: str) -> float | None:
    """한 틱이 대표하는 구간의 길이(다음 틱까지). 절전·중단으로 보이는 긴 간격은 None."""
    gap = (
        datetime.fromisoformat(next_sampled_at) - datetime.fromisoformat(sampled_at)
    ).total_seconds()
    return None if gap > _MAX_GAP_SECONDS else gap


def _foreground_kind(since_last_input: float, idle_threshold_seconds: float) -> str:
    """foreground였던 구간이 active인지 idle인지."""
    return "active" if since_last_input < idle_threshold_seconds else "idle"


def _intervals(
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
        gap = _gap_seconds(sampled_at, next_sampled_at)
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
                kind = _foreground_kind(since_last_input, idle_threshold_seconds)
            yield started, name, kind, gap


def usage_by_range(
    conn: sqlite3.Connection,
    start: datetime,
    end: datetime,
    *,
    idle_threshold_seconds: float = IDLE_THRESHOLD_SECONDS,
) -> RangeUsage:
    """[start, end) 구간의 틱을 프로세스별 active/idle/background 시간(초)으로 집계한다.

    각 틱이 대표하는 구간의 길이는 다음 틱까지의 거리로 보고(마지막 틱은
    다음 틱이 없어 집계에서 뺀다), 그 구간 동안 틱 시점에 열려 있던 각
    프로세스를 아래 셋 중 **정확히 하나**로 분류한다(겹치지 않음):

    - active_seconds: 그 틱의 foreground 프로세스였고, idle_threshold_seconds
      이상 idle 상태가 아니었다.
    - idle_seconds: 그 틱의 foreground 프로세스였지만, idle_threshold_seconds
      이상 idle 상태였다.
    - background_seconds: foreground가 아니었지만 창이 떠 있었다
      (tick_windowed_processes). 여러 프로세스가 동시에 떠 있으면 같은
      구간이 각자에게 중복으로 더해진다(서로 다른 프로세스의 "열려 있던
      시간"이라 겹치는 게 맞다).
    """
    # sampled_at은 UTC ISO 문자열로 저장돼 있고 문자열로 비교한다 — 경계도
    # 같은 UTC 표기로 맞춰야 한다. +09:00 같은 오프셋이 붙은 채로 비교하면
    # 같은 시각이어도 문자열 순서가 달라져 조용히 틀린 구간이 잡힌다.
    start_iso = start.astimezone(UTC).isoformat()
    end_iso = end.astimezone(UTC).isoformat()

    active_seconds: dict[str, float] = {}
    idle_seconds: dict[str, float] = {}
    background_seconds: dict[str, float] = {}
    totals_by_kind = {
        "active": active_seconds,
        "idle": idle_seconds,
        "background": background_seconds,
    }
    for _, name, kind, gap in _intervals(conn, start_iso, end_iso, idle_threshold_seconds):
        totals = totals_by_kind[kind]
        totals[name] = totals.get(name, 0.0) + gap

    names = set(active_seconds) | set(idle_seconds) | set(background_seconds)
    by_process: list[ProcessUsage] = []
    for name in names:
        active = active_seconds.get(name, 0.0)
        idle = idle_seconds.get(name, 0.0)
        background = background_seconds.get(name, 0.0)
        by_process.append(
            {
                "process": name,
                "active_seconds": active,
                "idle_seconds": idle,
                "background_seconds": background,
                "total_seconds": active + idle + background,
            }
        )
    # 집중(active) 시간 내림차순, 같으면 전체 시간 내림차순. 그래도 같으면 이름순으로
    # 고정해서 새로고침마다 줄이 뒤바뀌지 않게 한다.
    # float 합은 더하는 순서에 따라 1e-13 단위로 어긋난다(이론상 같은 시간인데도 달라져
    # 동률 판정이 깨진다) — 밀리초로 반올림해 비교한다.
    by_process.sort(
        key=lambda row: (
            -round(row["active_seconds"], 3),
            -round(row["total_seconds"], 3),
            row["process"],
        )
    )

    return {
        "start": start_iso,
        "end": end_iso,
        "by_process": by_process,
        "summary": _summarize(by_process),
    }


def _summarize(by_process: list[ProcessUsage]) -> RangeSummary:
    """정렬된(집중 시간 내림차순) by_process로 구간 요약을 만든다."""
    top = by_process[0] if by_process and by_process[0]["active_seconds"] > 0 else None
    return {
        "active_seconds": sum(row["active_seconds"] for row in by_process),
        "idle_seconds": sum(row["idle_seconds"] for row in by_process),
        "top": None if top is None else {"process": top["process"], "active_seconds": top["active_seconds"]},
    }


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
    active/idle 판정은 usage_by_range와 같은 규칙이다(_gap_seconds, _foreground_kind).
    사이트를 알아내지 못한 틱의 시간은 어느 사이트에도 들어가지 않으므로 사이트 합은 그
    브라우저의 foreground 시간보다 작거나 같다. 집중 시간 내림차순, 같으면 전체 시간,
    그래도 같으면 이름순이다.
    """
    start_iso = start.astimezone(UTC).isoformat()
    end_iso = end.astimezone(UTC).isoformat()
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
        gap = _gap_seconds(sampled_at, next_sampled_at)
        if gap is None:
            continue
        kind = _foreground_kind(since_last_input, idle_threshold_seconds)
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
    for started, _, kind, gap in _intervals(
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
