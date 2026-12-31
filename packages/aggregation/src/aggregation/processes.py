"""구간(start~end)의 프로세스별 사용 시간(active·idle·background)과 구간 요약."""

import sqlite3
from datetime import datetime
from typing import TypedDict

from aggregation.ticks import IDLE_THRESHOLD_SECONDS, intervals, utc_iso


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
    start_iso = utc_iso(start)
    end_iso = utc_iso(end)

    active_seconds: dict[str, float] = {}
    idle_seconds: dict[str, float] = {}
    background_seconds: dict[str, float] = {}
    totals_by_kind = {
        "active": active_seconds,
        "idle": idle_seconds,
        "background": background_seconds,
    }
    for _, name, kind, gap in intervals(conn, start_iso, end_iso, idle_threshold_seconds):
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
