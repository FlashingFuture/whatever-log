"""recorder.db의 틱을 구간·사이트·칸별 사용 시간으로 집계한다(읽기만 한다). 호출부는 이 패키지 이름으로 import한다 — 안의 파일 나눔은 바뀔 수 있다.

- `ticks`: 틱을 구간으로 푸는 공통 규칙(간격 상한, active·idle·background)
- `processes`·`sites`·`buckets`: 프로세스별, 브라우저의 사이트별, 한 프로세스의 칸별 집계
- `targets`: 목표 수행 시간에 넣는 측정(프로세스·사이트의 활성 시간)
"""

from aggregation.buckets import BucketUsage, ProcessSeries, process_usage_by_bucket
from aggregation.processes import ProcessUsage, RangeSummary, RangeUsage, TopProcess, usage_by_range
from aggregation.sites import SiteRangeUsage, SiteUsage, is_missing_site_schema, site_usage_by_range
from aggregation.targets import active_seconds_by_target
from aggregation.ticks import IDLE_THRESHOLD_SECONDS

__all__ = [
    "IDLE_THRESHOLD_SECONDS",
    "BucketUsage",
    "ProcessSeries",
    "ProcessUsage",
    "RangeSummary",
    "RangeUsage",
    "SiteRangeUsage",
    "SiteUsage",
    "TopProcess",
    "active_seconds_by_target",
    "is_missing_site_schema",
    "process_usage_by_bucket",
    "site_usage_by_range",
    "usage_by_range",
]
