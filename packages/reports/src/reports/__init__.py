"""하루 보고서 작성과 구간(주·월) 보고서 (docs/goals.md "하루 보고서", "구간 보고서").

알림 에이전트(받을 시각에)와 hub(사용자가 열 때)가 같은 함수(`write_report`)로 어제의 보고서를 한 번 남긴다. 값은 모두 이 PC의 기록이다 —
서버를 부르지 않는다(로컬 기능이라 cloud·goalsync를 import하지 않는다).
"""

from reports.period import MAX_PERIOD_DAYS, PeriodGoal, PeriodReport, period_report
from reports.writer import ReportNotReadyError, can_write, earliest_write_at, write_report

__all__ = [
    "MAX_PERIOD_DAYS",
    "PeriodGoal",
    "PeriodReport",
    "ReportNotReadyError",
    "can_write",
    "earliest_write_at",
    "period_report",
    "write_report",
]
