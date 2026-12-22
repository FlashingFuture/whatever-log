"""recorder.db를 읽어 집계 결과를 로컬 HTTP API로 제공하는 중앙 관리소.

apps/desktop(네이티브 창 셸)이 창을 띄울 때 이 프로세스를 자식으로 띄우고,
apps/ui(화면)는 이 서버의 /api/* 엔드포인트를 fetch로 호출한다. recorder의
수집 루프와는 완전히 분리된 별도 프로세스다 — 조회 쿼리가 느려지거나
죽어도 수집에는 영향이 없다(docs/hub.md 참고).

recorder와 같은 방식으로 lock을 쓴다 — apps/desktop이 hub를 재시작하다가
두 인스턴스가 겹치면, 포트 바인딩 실패라는 알기 어려운 에러 대신 "이미
실행 중"을 명확하게 감지해서 바로 멈춘다. 로그도 recorder와 같은 방식(파일
로테이션)으로 남긴다 — 콘솔 없이(apps/desktop의 자식 프로세스로) 뜨므로
print()로는 아무것도 안 남는다.

사용법: python -m hub --port 8787 --db-path path/to/recorder.db
"""

import argparse
import json
import logging
import re
import socket
import sqlite3
import sys
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse, urlsplit

from aggregation.range import (
    active_seconds_by_target,
    is_missing_site_schema,
    process_usage_by_bucket,
    site_usage_by_range,
    usage_by_range,
)
from common import api_error
from chromium.browsers import BROWSERS
from chromium.snapshot import remove_stale_work_dirs
from common.exit_codes import EXIT_ALREADY_RUNNING, EXIT_ARGUMENT_ERROR
from common.memory import keep_trimmed
from common.paths import data_path, goals_db_path, notifier_heartbeat_path, recorder_db_path, sync_db_path
from common.ports import HUB_PORT
from common.updates import UpdateChecker, UpdateSettingsFailed, default_checker
from goals import sync_status
from goals import (
    META_SYNC_ENABLED,
    GoalNotFoundError,
    GoalStore,
    GoalValidationError,
    SchemaVersionError,
    alert_states,
    compute_progress,
    counting_segments,
    days_between,
    is_valid_domain,
    is_valid_process_name,
    local_midnight,
    period_target_minutes,
    site_key,
)
from hub.account_service import (
    AccountService,
    AccountUnavailable,
    LoginInProgress,
    LogoutProblem,
    MailProblem,
    SyncBusy,
    SyncProblem,
    UnknownProvider,
)
from hub.mail_service import status_request, subscription_request
from hub.cloud_adapter import create_cloud_port
from hub.external_links import LINK_FAILED, LINK_OPENED, LINKS, open_link
from hub.goals_service import (
    BadRequest,
    alert_fields,
    alert_json,
    browsers_with_sites,
    check_write_origin,
    goal_fields,
    goal_json,
    is_local_host,
    progress_payload,
    read_json_object,
    reject_body,
    schedule_fields,
    schedule_json,
    today_alerts_payload,
    validation_error_body,
)
from hub.icons import IconStore
from hub.report_service import (
    REPORT_NONE,
    REPORT_NOT_READY,
    REPORT_OUT_OF_RANGE,
    REPORT_READY,
    parse_period,
    parse_report_day,
    period_response,
    reflection_value,
    report_response,
    settings_fields,
    settings_json,
    writable_window,
)
from hub.process_launch import (
    HiddenLaunchStore,
    ProgramStarter,
    SiteStarter,
    is_launchable,
    launchable_names,
    recorded_exe_paths,
    site_url,
    split_by_hidden,
    start_program,
    start_site,
)
from hub.site_icons import SITE_ICON_TTL_SECONDS, WORK_DIR_PREFIX, SiteIconStore
from reports import ReportNotReadyError, period_report, write_report
from supervision import heartbeat
from supervision.lock import AlreadyRunningError, acquire_lock
from supervision.log_setup import configure_logging

DEFAULT_PORT = HUB_PORT

_APP_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = recorder_db_path()
DEFAULT_LOG_PATH = data_path(_APP_DIR, "hub.log", subdir="logs")
DEFAULT_ICON_CACHE_DIR = data_path(_APP_DIR, "icon-cache")
# 사용자의 목표 설정. recorder.db와 파일을 나눈다(쓰기 주체가 섞이지 않게 — docs/goals.md).
DEFAULT_GOALS_DB_PATH = goals_db_path()
# 동기화 에이전트(apps/sync)의 자기 상태. 이 PC의 기기 ID를 알아보려고 읽기 전용으로만 연다.
DEFAULT_SYNC_DB_PATH = sync_db_path()

logger = logging.getLogger("hub")

# apps/ui는 apps/desktop이 서빙하는 다른 포트(또는 다른 오리진)에서 뜨기
# 때문에, 이 API를 fetch하는 건 브라우저 기준 cross-origin 요청이다. 응답에는
# 프로세스별 사용 시간(개인 활동 정보)이 들어 있어서, Access-Control-Allow-Origin을
# 와일드카드(*)로 열면 사용자가 띄워둔 아무 웹사이트나 이 API를 fetch해서 읽어갈
# 수 있다 — 127.0.0.1에만 바인딩한 것만으로는 그걸 막지 못한다(브라우저의 로컬
# 네트워크 접근 제한에 기대지 않는다). 요청의 Origin이 허용 목록에 **정확히** 있을
# 때만 그 origin을 그대로 돌려줘서 허용한다. 목록은 이 hub를 띄운 쪽이 `--allowed-origin`으로
# 알려 준다: desktop은 자기가 서빙하는 UI의 실제 origin(임의 포트)을, 따로 띄울 때는 기본값인
# Vite dev server(5173)를 쓴다. "아무 localhost 포트"를 허용하지 않으므로, 이 PC에서 도는 다른
# 로컬 웹 서버의 페이지는 읽지도 쓰지도 못한다.
DEFAULT_ALLOWED_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")
_ORIGIN_FORMAT = re.compile(r"http://(127\.0\.0\.1|localhost):\d{1,5}")


def parse_origin(text: str) -> str:
    """`--allowed-origin` 값 검사: 로컬 주소의 `http://호스트:포트`(경로 없음)만 받는다. 아니면 argparse 오류."""
    if _ORIGIN_FORMAT.fullmatch(text) is None:
        raise argparse.ArgumentTypeError(
            f"`{text}`는 http://127.0.0.1:<포트> 또는 http://localhost:<포트> 모양이어야 합니다."
        )
    return text


def is_trusted_page(referer: str, allowed_origins: Collection[str] = DEFAULT_ALLOWED_ORIGINS) -> bool:
    """아이콘 요청을 보낸 페이지(Referer)가 우리 UI인지.

    아이콘은 <img>로 불려서 CORS 검사를 받지 않는다. 방문 중인 아무 웹페이지가 이 주소들을
    <img>로 불러 보고 onload/onerror로 "기록된 프로세스·사이트인지"를 알아낼 수 있다. 그래서
    UI(허용된 origin)가 보낸 요청에만 응답하고, 그 밖에는 기록 여부와 무관하게 똑같은 답(404)을
    준다. Referer는 다른 사이트가 꾸며 낼 수 없고, 빼 버리면 거부될 뿐이라 정보가 새지 않는다.
    """
    parts = urlsplit(referer)
    return f"{parts.scheme}://{parts.netloc}" in allowed_origins


def _lock_path_for_port(port: int) -> Path:
    """포트별로 고유한 lock 경로를 쓴다.

    hub 두 인스턴스가 같은 포트를 두고 경쟁하면, 나중 것은 포트 바인딩
    실패(OSError)로 죽는데 그 메시지만 보고는 "이미 떠 있어서"인지 다른
    문제인지 구분하기 어렵다. lock으로 먼저 "이미 실행 중"을 명확하게
    감지한다.
    """
    return data_path(_APP_DIR, f"hub-{port}.lock")


# 월 단위(최대 31일) 조회까지 허용한다. 2시간은 전환이 낀 달의 여유분이다 —
# 시계가 1시간 되돌아가는 보통의 일광절약시간뿐 아니라 2시간 되돌아가는 곳
# (예: Antarctica/Troll)의 10월(31일 2시간)도 통과해야 한다. 이보다 긴 구간은
# 틱 수가 많아 쿼리가 무거워지므로 막는다.
_MAX_USAGE_SPAN = timedelta(days=31, hours=2)


def _usage_bounds(query: dict[str, list[str]]) -> tuple[datetime, datetime]:
    """start/end 쿼리 파라미터(타임존이 붙은 ISO 8601)를 검증해 UTC 경계로 돌려준다.

    "오늘/이번 주/이번 달" 경계는 로컬 타임존을 아는 apps/ui가 계산해서 넘긴다
    — hub에서 타임존/일광절약시간을 다시 계산하지 않기 위해서다. 잘못된 값이면
    ValueError를 던지고, 호출부가 그 메시지로 400을 응답한다.

    오프셋의 "+"는 쿼리 문자열에서 공백으로 디코딩되므로, 호출부는 "Z" 표기를
    쓰거나 퍼센트 인코딩해야 한다.
    """
    start_raw = query.get("start", [""])[0]
    end_raw = query.get("end", [""])[0]
    if not start_raw or not end_raw:
        raise ValueError("start와 end가 모두 필요합니다.")

    try:
        start = datetime.fromisoformat(start_raw)
        end = datetime.fromisoformat(end_raw)
    except ValueError as exc:
        raise ValueError("start/end는 ISO 8601 형식이어야 합니다.") from exc

    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start/end에는 타임존(예: Z, +09:00)이 있어야 합니다.")
    if start >= end:
        raise ValueError("start는 end보다 앞이어야 합니다.")
    if end - start > _MAX_USAGE_SPAN:
        raise ValueError("조회 구간은 최대 31일입니다.")

    try:
        return start.astimezone(UTC), end.astimezone(UTC)
    except OverflowError as exc:
        # 0001-01-01T00:00:00+01:00처럼 UTC로 바꾸면 표현 범위를 벗어나는 값.
        raise ValueError("start/end가 표현할 수 있는 날짜 범위를 벗어났습니다.") from exc


# 칸 수 상한. 하루의 시간별(DST 25시간)과 한 달의 날짜별(31일)이 들어가야 한다.
_MAX_BUCKETS = 32


def _usage_edges(query: dict[str, list[str]]) -> list[datetime]:
    """edges 쿼리 파라미터(쉼표로 구분한 ISO 8601 경계 목록)를 검증해 UTC로 돌려준다.

    칸 경계는 start/end와 같은 이유로 apps/ui가 로컬 타임존으로 계산해 넘긴다.
    잘못된 값이면 ValueError를 던진다(호출부가 400으로 응답).
    """
    raw = query.get("edges", [""])[0]
    if not raw:
        raise ValueError("edges가 필요합니다.")
    parts = raw.split(",")
    if len(parts) < 2 or len(parts) > _MAX_BUCKETS + 1:
        raise ValueError(f"edges는 2개 이상 {_MAX_BUCKETS + 1}개 이하여야 합니다.")

    try:
        edges = [datetime.fromisoformat(part) for part in parts]
    except ValueError as exc:
        raise ValueError("edges는 ISO 8601 형식이어야 합니다.") from exc
    if any(edge.tzinfo is None for edge in edges):
        raise ValueError("edges에는 타임존(예: Z, +09:00)이 있어야 합니다.")
    if any(later <= earlier for earlier, later in zip(edges, edges[1:])):
        raise ValueError("edges는 오름차순이어야 합니다.")
    if edges[-1] - edges[0] > _MAX_USAGE_SPAN:
        raise ValueError("조회 구간은 최대 31일입니다.")

    try:
        return [edge.astimezone(UTC) for edge in edges]
    except OverflowError as exc:
        raise ValueError("edges가 표현할 수 있는 날짜 범위를 벗어났습니다.") from exc


# 동기화 확인 창에서 한 번에 보낼 수 있는 선택 개수와 항목 이름의 길이(목표는 최대 20개씩 두 쪽이다).
MAX_SYNC_CHOICES = 100
MAX_SYNC_KEY_LENGTH = 100
MAX_EMAIL_LENGTH = 320
MAX_SESSION_KEY_LENGTH = 64


# 로그에 남길 때 식별자(프로세스 이름·사이트 도메인·기기 ID·목표 번호)를 가리는 경로 모양. 앞쪽부터 맞는 첫 규칙을 쓴다.
_LOG_PATH_RULES = (
    (re.compile(r"^/api/processes/.+/usage$"), "/api/processes/:name/usage"),
    (re.compile(r"^/api/icons/.+$"), "/api/icons/:name"),
    (re.compile(r"^/api/site-icons/.+$"), "/api/site-icons/:domain"),
    (re.compile(r"^/api/devices/.+$"), "/api/devices/:id"),
    (re.compile(r"^/api/goals/\d+$"), "/api/goals/:id"),
)


def loggable_path(path: str) -> str:
    """접근 로그에 남길 경로. 프로세스 이름·사이트 도메인 같은 사용 식별자는 `:name` 같은 자리표시로 바꾼다.

    알 수 없는 경로는 `/api/...`가 아니면 그대로 두지 않고 `/other`로 적는다(모르는 경로에 식별자가 있어도 남기지 않는다).
    """
    for rule, shown in _LOG_PATH_RULES:
        if rule.match(path):
            return shown
    return path if path.startswith("/api/") and path.count("/") <= 3 else "/other"


# 서버 GET /progress가 받는 구간의 최대 일수(apps/server의 parseRange와 같다)
MAX_TOTALS_DAYS = 400
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _day_bounds(query: dict[str, list[str]]) -> tuple[str, str]:
    """`from`·`to`(YYYY-MM-DD, 끝날 포함)를 읽고 검사한다. 틀리면 ValueError(사용자용 문장)."""
    values = {name: query.get(name, []) for name in ("from", "to")}
    if set(query) - {"from", "to"} or any(len(found) != 1 for found in values.values()):
        raise ValueError("from·to(날짜) 하나씩만 보내야 합니다.")
    days = []
    for name, (text,) in values.items():
        if not _DAY.fullmatch(text):
            raise ValueError(f"{name}은 YYYY-MM-DD 형식이어야 합니다.")
        try:
            days.append(date.fromisoformat(text))
        except ValueError:
            raise ValueError(f"{name}이 없는 날짜입니다.") from None
    start, end = days
    if end < start:
        raise ValueError("to는 from보다 앞설 수 없습니다.")
    if (end - start).days + 1 > MAX_TOTALS_DAYS:
        raise ValueError(f"구간은 {MAX_TOTALS_DAYS}일까지입니다.")
    return start.isoformat(), end.isoformat()


def _optional_text(value: object, limit: int) -> bool:
    """None이거나 limit 이하의 문자열인지(확인한 이메일·세션 키 칸 검사)."""
    return value is None or (isinstance(value, str) and len(value) <= limit)
_DEVICE_PATH = re.compile(r"/api/devices/([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})")
# 결과를 알 수 없는 실패(요청을 보냈지만 응답을 받지 못함)에 쓰는 상태 코드. 화면은 이것을 "지워졌는지 확인하라"로 안내한다.
STATUS_OUTCOME_UNKNOWN = 504
_GOAL_PATH = re.compile(r"/api/goals/(\d{1,9})")
# 알림 규칙(목표 아래)과 보고서 일정(목표당 하나)
_ALERTS_PATH = re.compile(r"/api/goals/(\d{1,9})/alerts")
_ALERT_PATH = re.compile(r"/api/goals/(\d{1,9})/alerts/(\d{1,9})")
_SCHEDULE_PATH = re.compile(r"/api/goals/(\d{1,9})/report-schedule")
# 하루 보고서(날짜마다 하나)와 그 회고
_DAILY_REPORT_PATH = re.compile(r"/api/daily-reports/([^/]*)")
_REFLECTION_PATH = re.compile(r"/api/daily-reports/([^/]*)/reflection")
# 알림 에이전트의 박동이 이보다 오래 없으면 멈춘 것으로 본다. supervisor가 멈춤으로 판단하는 기본 허용 시간(기본 주기 60초 × 5)과 같다 —
# 그 사이 supervisor가 다시 띄우므로, 이보다 오래 끊겼다면 supervisor까지 꺼져 있다(로그인 때 자동 시작이 안 됐거나 직접 껐다).
# 주기는 기본값(60초)으로 본다: 자동 시작(launcher의 구성 요소 표)과 `whatever-log start`는 `--interval`을 넘기지 않는다. 손으로 주기를 늘려 띄운
# 개발용 실행에서는 멈춤 경고가 일찍 보일 수 있다 — 그 주기를 hub에 전하는 통로는 실제로 필요해지면 만든다.
NOTIFIER_SILENT_SECONDS = 300.0
# 아이콘은 키(경로+수정시각)가 바뀌어야 내용이 바뀐다 — 캐시 키가 ETag라 오래
# 캐시해도 안전하고, 만료돼도 If-None-Match로 304만 받으면 된다.
_ICON_MAX_AGE_SECONDS = 24 * 60 * 60
# 없음은 recorder가 나중에 경로를 채울 수도 있으니 짧게만 기억한다.
_ICON_MISSING_MAX_AGE_SECONDS = 5 * 60


@dataclass(frozen=True)
class _Route:
    """hub API의 경로 하나: 메서드, 경로(전체 일치), 처리 함수(핸들러, 경로 일치 결과, 쿼리 문자열을 받는다)."""

    method: str
    path: re.Pattern[str]
    handle: Callable[["_Handler", re.Match[str], str], None]


def _exact(path: str) -> re.Pattern[str]:
    return re.compile(re.escape(path))


def _rest_of(prefix: str) -> re.Pattern[str]:
    """`prefix` 뒤의 나머지 전부(빈 값·`/` 포함)를 첫 묶음으로 잡는다 — 아이콘 이름처럼 경로에 실린 값."""
    return re.compile(re.escape(prefix) + "(.*)", re.DOTALL)


# 경로 → 처리 함수. 전체 일치로 비교하고 경로끼리 겹치지 않아서, 순서는 읽기 편한 묶음일 뿐이다.
# 새 API는 여기에 한 줄 더한다. 처리 함수는 자기가 아는 실패를 스스로 응답하고, 예상 못 한 예외는 _dispatch가 500으로 답한다.
_ROUTES: tuple[_Route, ...] = (
    # 사용량: 전체 집계(요약 포함), 한 프로세스의 칸별 집계, 한 브라우저의 사이트별 집계, 사이트를 기록하는 브라우저 목록
    _Route("GET", _exact("/api/usage"), lambda h, m, q: h._get_usage(q)),
    _Route("GET", re.compile(r"/api/processes/(.*)/usage", re.DOTALL), lambda h, m, q: h._get_process_usage(unquote(m[1]), q)),
    _Route("GET", _exact("/api/sites"), lambda h, m, q: h._get_site_usage(q)),
    _Route("GET", _exact("/api/browsers"), lambda h, m, q: h._get_browsers()),
    # 아이콘 PNG(프로세스·사이트)
    _Route("GET", _rest_of("/api/icons/"), lambda h, m, q: h._get_icon(unquote(m[1]))),
    _Route("GET", _rest_of("/api/site-icons/"), lambda h, m, q: h._get_site_icon(unquote(m[1]))),
    # 목표에 연결할 수 있는(기록된) 프로세스·사이트
    _Route("GET", _exact("/api/processes"), lambda h, m, q: h._get_tracked_processes()),
    # 화면에서 바로 실행하기: 실행할 수 있는 이름들, 실행(이름만 받는다 — process_launch)
    _Route("GET", _exact("/api/processes/launchable"), lambda h, m, q: h._get_launchable()),
    _Route("POST", re.compile(r"/api/processes/(.*)/launch", re.DOTALL), lambda h, m, q: h._launch_process(unquote(m[1]))),
    _Route(
        "POST",
        re.compile(r"/api/processes/(.*)/launch-visibility", re.DOTALL),
        lambda h, m, q: h._set_launch_visibility(unquote(m[1])),
    ),
    # 목표에 연결한 사이트를 그 브라우저로 열기(브라우저 이름과 도메인만 받는다 — 연결한 것만 연다)
    _Route("POST", _exact("/api/sites/open"), lambda h, m, q: h._open_site()),
    _Route("GET", _exact("/api/tracked-sites"), lambda h, m, q: h._get_tracked_sites()),
    # 목표와 달성도
    _Route("GET", _exact("/api/goals"), lambda h, m, q: h._get_goals()),
    _Route("POST", _exact("/api/goals"), lambda h, m, q: h._write_goal(None)),
    _Route("PUT", _GOAL_PATH, lambda h, m, q: h._write_goal(int(m[1]))),
    _Route("DELETE", _GOAL_PATH, lambda h, m, q: h._delete_goal(int(m[1]))),
    _Route("GET", _exact("/api/goals/progress"), lambda h, m, q: h._get_goal_progress(q)),
    _Route("GET", _exact("/api/goals/all-devices"), lambda h, m, q: h._get_goal_totals(q)),
    # 목표의 알림 규칙과 보고서 일정
    _Route("GET", _exact("/api/alerts"), lambda h, m, q: h._get_all_alerts()),
    _Route("GET", _exact("/api/alerts/today"), lambda h, m, q: h._get_today_alerts()),
    _Route("GET", _ALERTS_PATH, lambda h, m, q: h._get_alerts(int(m[1]))),
    _Route("POST", _ALERTS_PATH, lambda h, m, q: h._write_alert(int(m[1]), None)),
    _Route("PUT", _ALERT_PATH, lambda h, m, q: h._write_alert(int(m[1]), int(m[2]))),
    _Route("DELETE", _ALERT_PATH, lambda h, m, q: h._delete_alert(int(m[1]), int(m[2]))),
    _Route("GET", _SCHEDULE_PATH, lambda h, m, q: h._get_schedule(int(m[1]))),
    _Route("PUT", _SCHEDULE_PATH, lambda h, m, q: h._write_schedule(int(m[1]))),
    _Route("DELETE", _SCHEDULE_PATH, lambda h, m, q: h._delete_schedule(int(m[1]))),
    # 하루 보고서: 앱 전체의 알림 설정, 그날의 보고서(없으면 작성), 회고
    _Route("GET", _exact("/api/daily-report/settings"), lambda h, m, q: h._get_report_settings()),
    _Route("PUT", _exact("/api/daily-report/settings"), lambda h, m, q: h._write_report_settings()),
    _Route("GET", _DAILY_REPORT_PATH, lambda h, m, q: h._get_daily_report(m[1])),
    # 구간(주·월) 보고서: 구간 안의 하루 보고서를 합친다(저장하지 않는다 — packages/reports)
    _Route("GET", _exact("/api/period-reports"), lambda h, m, q: h._get_period_report(q)),
    _Route("PUT", _REFLECTION_PATH, lambda h, m, q: h._write_reflection(m[1])),
    # 계정(로그인·로그아웃·삭제)
    _Route("GET", _exact("/api/account"), lambda h, m, q: h._send_account(200)),
    _Route("POST", _exact("/api/account/login"), lambda h, m, q: h._start_login()),
    _Route("DELETE", _exact("/api/account/login"), lambda h, m, q: h._cancel_login()),
    _Route("POST", _exact("/api/account/logout"), lambda h, m, q: h._logout()),
    _Route("POST", _exact("/api/account/delete"), lambda h, m, q: h._delete_account()),
    # 목표 동기화와 기기
    _Route("GET", _exact("/api/sync/plan"), lambda h, m, q: h._get_sync_plan()),
    _Route("POST", _exact("/api/sync/apply"), lambda h, m, q: h._apply_sync()),
    _Route("GET", _exact("/api/sync/status"), lambda h, m, q: h._get_sync_status()),
    _Route("GET", _exact("/api/devices"), lambda h, m, q: h._get_devices()),
    _Route("DELETE", _DEVICE_PATH, lambda h, m, q: h._delete_device(m[1], q)),
    # 보고서 메일 구독
    _Route("GET", _exact("/api/mail/subscription"), lambda h, m, q: h._get_mail_subscription()),
    _Route("PUT", _exact("/api/mail/subscription"), lambda h, m, q: h._put_mail_subscription()),
    _Route("DELETE", _exact("/api/mail/subscription"), lambda h, m, q: h._delete_mail_subscription(q)),
    _Route("POST", _exact("/api/mail/subscription/status"), lambda h, m, q: h._set_mail_status()),
    _Route("POST", _exact("/api/mail/test"), lambda h, m, q: h._send_test_mail()),
    # 새 버전 알림과 바깥 링크 열기
    _Route("GET", _exact("/api/update"), lambda h, m, q: h._send_json(200, h.update_checker.state())),
    _Route("POST", _exact("/api/update/check"), lambda h, m, q: h._check_update()),
    _Route("POST", _exact("/api/update/settings"), lambda h, m, q: h._set_update_settings()),
    _Route("POST", _exact("/api/links/open"), lambda h, m, q: h._open_link()),
)


def _find_route(method: str, path: str) -> tuple[_Route | None, re.Match[str] | None]:
    """메서드와 경로에 맞는 경로 표의 줄. 없으면 (None, None) — 호출부가 404로 답한다."""
    for route in _ROUTES:
        if route.method == method and (match := route.path.fullmatch(path)):
            return route, match
    return None, None


class _Handler(BaseHTTPRequestHandler):
    """/api/* 요청을 집계 함수로 넘기고 JSON으로 응답한다."""

    # 요청을 읽는 소켓의 제한 시간. 본문을 끝까지 보내지 않고 연결만 열어 두는 클라이언트가 처리 스레드를
    # 무기한 붙잡지 못하게 한다(쓰기 응답이나 아이콘 전송에는 영향이 없다).
    timeout = 15

    db_path: Path = DEFAULT_DB_PATH
    goals_db_path: Path = DEFAULT_GOALS_DB_PATH
    sync_db_path: Path = DEFAULT_SYNC_DB_PATH
    # 읽기·쓰기를 허용하는 UI의 origin(정확히 일치). main()이 --allowed-origin으로 바꾼다.
    allowed_origins: frozenset[str] = frozenset(DEFAULT_ALLOWED_ORIGINS)
    icon_store: IconStore = IconStore(DEFAULT_ICON_CACHE_DIR)
    site_icon_store: SiteIconStore = SiteIconStore()
    # 로그인 상태·진행. `cloud`는 처음 계정 API가 불릴 때에야 불러온다(없거나 깨져도 hub의 나머지는 그대로 뜬다).
    account: AccountService = AccountService(create_cloud_port)
    # 화면이 요청한 바깥 링크를 시스템 브라우저로 여는 함수(테스트가 바꾼다).
    link_opener = staticmethod(open_link)
    # 기록된 프로그램을 띄우는 함수(테스트가 바꾼다).
    program_starter: ProgramStarter = staticmethod(start_program)
    # 브라우저로 주소를 여는 함수(테스트가 바꾼다).
    site_starter: SiteStarter = staticmethod(start_site)
    # 사용자가 실행 목록에서 숨긴 이름들(데이터 폴더의 launch-hidden.json, 테스트가 바꾼다).
    hidden_launch: HiddenLaunchStore = HiddenLaunchStore(data_path(_APP_DIR, "launch-hidden.json"))
    # 새 버전 확인(docs/install-and-run.md 1단계). main()이 이 설치본의 것으로 바꾼다. 기본값은 개발 모양이라 확인하지 않는다.
    update_checker: UpdateChecker = default_checker(_APP_DIR)
    # 알림 에이전트의 박동 파일과, "오늘"을 정하는 지금 시각. 시각은 늘 **이 PC의 시간대**로 준다(오늘 0시를 이 PC의 시간대로 구한다). 테스트가 바꾼다.
    notifier_heartbeat: Path = notifier_heartbeat_path()
    local_now = staticmethod(lambda: datetime.now().astimezone())

    # 이 요청에 응답을 보내기 시작했는가(최상위 안전망이 응답을 두 번 보내지 않게). _dispatch가 요청마다 되돌린다.
    _response_started = False

    def send_response(self, code: int, message: str | None = None) -> None:
        """응답 시작을 기록해 두고 보낸다(_dispatch의 안전망이 이미 응답한 요청에 500을 덧붙이지 않게)."""
        self._response_started = True
        super().send_response(code, message)

    def _send_allowed_origin(self) -> None:
        """요청의 Origin이 허용 목록에 **정확히** 있을 때만 그 origin을 CORS 헤더로 돌려준다(DEFAULT_ALLOWED_ORIGINS 위의 설명)."""
        origin = self.headers.get("Origin", "")
        if origin in self.allowed_origins:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

    def _send_json(self, status: int, payload: dict, extra_headers: dict[str, str] | None = None) -> None:
        """JSON 응답. 허용된 UI의 요청이면 CORS 헤더를 붙인다."""
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self._send_allowed_origin()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, status: int, code: str, message: str, extra_headers: dict[str, str] | None = None) -> None:
        """에러 응답(본문은 common.api_error 형식). 사람이 읽는 `message`에 내부 경로·스택을 싣지 않는다."""
        self._send_json(status, api_error.error_body(code, message), extra_headers)

    def _send_empty(self, status: int) -> None:
        """본문 없는 응답(삭제 성공 등). CORS 헤더는 _send_json과 같은 규칙이다."""
        self.send_response(status)
        self._send_allowed_origin()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _host_is_local(self) -> bool:
        """Host 헤더가 로컬 주소가 아니면 403으로 거부한다(모든 요청에 적용 — DNS 리바인딩 방어)."""
        if is_local_host(self.headers.get("Host", "")):
            return True
        self._send_error(403, api_error.FORBIDDEN, "허용되지 않은 호스트입니다.")
        return False

    def _send_bad_request(self, error: BadRequest) -> None:
        """BadRequest를 api_error 응답으로."""
        self._send_error(error.status, error.code, error.message)

    def _send_unavailable(self, what: str, error: Exception) -> None:
        """DB를 못 읽거나 쓸 때 503. 원인은 로그에만 남긴다."""
        logger.error("%s를 열지 못했습니다: %s", what, error)
        self._send_error(503, api_error.UNAVAILABLE, "database unavailable")

    def do_OPTIONS(self) -> None:
        """CORS 사전 요청(preflight). 허용된 UI의 Origin에만 쓰기 메서드를 허용한다고 답한다."""
        if not self._host_is_local():
            return
        if self.headers.get("Origin", "") not in self.allowed_origins:
            self._send_error(403, api_error.FORBIDDEN, "허용되지 않은 출처입니다.")
            return
        self.send_response(204)
        self._send_allowed_origin()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        """GET 요청을 경로 표(_ROUTES)에 따라 처리 함수로 넘긴다."""
        self._dispatch("GET")

    def do_POST(self) -> None:
        """POST 요청을 경로 표(_ROUTES)에 따라 처리 함수로 넘긴다."""
        self._dispatch("POST")

    def do_PUT(self) -> None:
        """PUT 요청을 경로 표(_ROUTES)에 따라 처리 함수로 넘긴다."""
        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        """DELETE 요청을 경로 표(_ROUTES)에 따라 처리 함수로 넘긴다."""
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        """모든 API 요청의 공통 입구: Host 검사 → 경로 표에서 처리 함수 찾기(없으면 404) → 처리 중 예상 못 한 예외는 500.

        처리 함수는 자기가 아는 실패(입력 오류·DB 문제·로그인 필요 등)를 스스로 응답한다. 여기서 잡는 것은 그 밖의 예외다 — 잡지 않으면
        BaseHTTPRequestHandler가 연결을 끊어 화면에는 원인 모를 연결 오류로 보이고, 콘솔 없는 hub에서는 원인도 남지 않는다.
        """
        self._response_started = False
        if not self._host_is_local():
            return
        parsed = urlparse(self.path)
        route, match = _find_route(method, parsed.path)
        if route is None:
            self._send_error(404, api_error.NOT_FOUND, "not found")
            return
        try:
            route.handle(self, match, parsed.query)
        except Exception:
            logger.exception("%s %s를 처리하다 예상하지 못한 오류가 났습니다.", method, loggable_path(parsed.path))
            if self._response_started:
                self.close_connection = True  # 응답을 이미 보내기 시작했다 — 덧붙이지 않고 연결을 닫는다
            else:
                self._send_error(500, api_error.INTERNAL, "요청을 처리하지 못했습니다.")

    def _recorded_process_names(self) -> list[str] | None:
        """recorder가 기록한 프로세스 이름들. DB를 못 읽으면 503을 보내고 None."""
        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                return [row[0] for row in conn.execute("SELECT name FROM processes")]
            finally:
                conn.close()
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return None

    def _get_tracked_processes(self) -> None:
        """추적된(기록된) 프로세스 중 목표에 연결할 수 있는 이름들 — 연결 화면의 선택 목록.

        목표 입력 검증과 같은 규칙(is_valid_process_name)으로 거르므로, 목록에 있는 이름은 연결하면 거부되지
        않는다(설치 도구의 `.tmp` 같은 것은 빠진다).
        """
        names = self._recorded_process_names()
        if names is None:
            return
        linkable = sorted((n for n in names if is_valid_process_name(n)), key=str.casefold)
        self._send_json(200, {"processes": linkable})

    def _recorded_sites(self) -> set[tuple[str, str]] | None:
        """recorder가 기록한 (브라우저 프로세스 이름, 도메인) 쌍들. DB를 못 읽으면 503을 보내고 None.

        사이트 컬럼이 생기기 전의 옛 DB는 hub가 고치지 않고(읽기 전용) 빈 집합으로 본다.
        """
        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                # 먼저 (프로세스 id, 사이트 id) 쌍만 중복 없이 뽑고(recorder가 만든 복합 인덱스로 인덱스만 읽는다),
                # 그 적은 수의 쌍에만 이름을 붙인다. 틱 전체에 조인한 뒤 중복을 제거하지 않는다.
                rows = conn.execute(
                    "SELECT p.name, s.domain FROM ("
                    "  SELECT DISTINCT foreground_process_id, foreground_site_id FROM ticks "
                    "  WHERE foreground_site_id IS NOT NULL AND foreground_process_id IS NOT NULL"
                    ") pairs "
                    "JOIN sites s ON s.id = pairs.foreground_site_id "
                    "JOIN processes p ON p.id = pairs.foreground_process_id"
                ).fetchall()
            finally:
                conn.close()
        except sqlite3.OperationalError as error:
            if is_missing_site_schema(error):
                return set()
            self._send_unavailable("집계 DB", error)
            return None
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return None
        return {(browser, domain) for browser, domain in rows}

    def _get_tracked_sites(self) -> None:
        """추적된 브라우저 사이트 중 목표에 연결할 수 있는 (브라우저, 도메인)들 — 연결 화면의 선택 목록.

        목표 입력 검증과 같은 규칙으로 거른다(지원하는 브라우저, 올바른 도메인). 브라우저 이름 순, 그 안에서 도메인 순이다.
        """
        recorded = self._recorded_sites()
        if recorded is None:
            return
        browsers = {browser.process_name for browser in BROWSERS}
        linkable = sorted(
            (
                (browser, domain)
                for browser, domain in recorded
                if browser in browsers and is_valid_domain(domain)
            ),
            key=lambda pair: (pair[0].casefold(), pair[1]),
        )
        self._send_json(
            200, {"sites": [{"browser": browser, "domain": domain} for browser, domain in linkable]}
        )

    def _check_account_write(self, *, json_body: bool) -> dict | None:
        """계정 쓰기 요청의 출처·본문 형식을 검사한다. 통과하면 본문(없는 요청이면 빈 dict), 아니면 응답을 보내고 None."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            if not json_body:
                reject_body(self.headers)
                return {}
            return read_json_object(self.headers, self.rfile)
        except BadRequest as error:
            self._send_bad_request(error)
            return None

    def _send_account(self, status: int, extra: dict | None = None) -> None:
        """현재 계정 상태를 응답한다(토큰은 어디에도 없다). 계정 기능을 못 읽으면 503."""
        try:
            payload = self.account.snapshot()
        except Exception as error:  # 자격 증명 관리자 등 환경 문제 — 다른 API에 영향 없이 이 응답만 실패한다
            logger.error("계정 상태를 읽지 못했습니다: %s", type(error).__name__)
            self._send_error(503, api_error.UNAVAILABLE, "계정 상태를 읽지 못했습니다.")
            return
        self._send_json(
            status,
            {
                **payload,
                "sync_enabled": self._sync_enabled(),
                "deletion_uncertain": self._deletion_uncertain(payload.get("session")),
                **(extra or {}),
            },
        )

    def _sync_enabled(self) -> bool:
        """사용자가 확인 창에서 동기화를 켰는지(이 PC의 goals.db 값 — 서버와 통신하지 않는다). 읽지 못하면 꺼진 것으로 본다."""
        try:
            with GoalStore(self.goals_db_path) as store:
                return store.get_meta(META_SYNC_ENABLED) == "1"
        except (sqlite3.Error, SchemaVersionError):
            return False

    def _deletion_uncertain(self, session: object) -> bool:
        """이 로그인에서 보낸 계정 삭제의 결과를 알 수 없는 채로 남아 있는가(goals.db의 표시가 지금 세션과 같을 때만).

        이전 세션의 표시는 지금 로그인과 무관하므로 세지 않는다. 읽지 못하면 아니라고 본다(화면에 근거 없는 경고를 띄우지 않는다).
        """
        if not isinstance(session, str):
            return False
        try:
            with GoalStore(self.goals_db_path) as store:
                return store.get_meta("deletion_uncertain") == session
        except (sqlite3.Error, SchemaVersionError):
            return False

    def _start_login(self) -> None:
        """POST /api/account/login {"provider"} — 로그인을 시작한다(브라우저가 열린다). 진행은 GET /api/account로 본다."""
        body = self._check_account_write(json_body=True)
        if body is None:
            return
        provider = body.get("provider")
        if set(body) != {"provider"} or not isinstance(provider, str):
            self._send_error(400, api_error.INVALID_REQUEST, "provider 칸 하나만 보내야 합니다.")
            return
        try:
            self.account.start_login(provider)
        except UnknownProvider:
            self._send_error(400, api_error.INVALID_REQUEST, "지원하지 않는 로그인 방식입니다.")
            return
        except LoginInProgress:
            self._send_error(409, api_error.INVALID_REQUEST, "이미 로그인이 진행 중입니다.")
            return
        except SyncBusy:
            self._send_error(409, api_error.INVALID_REQUEST, "계정을 지우는 중이라 지금은 로그인할 수 없습니다. 잠시 뒤 다시 시도해 주세요.")
            return
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        self._send_account(202)

    def _cancel_login(self) -> None:
        """DELETE /api/account/login — 진행 중인 로그인을 취소한다(진행 중이 아니어도 같다)."""
        if self._check_account_write(json_body=False) is None:
            return
        self.account.cancel_login()
        self._send_account(200)

    def _logout(self) -> None:
        """POST /api/account/logout — 이 PC의 로그인 정보를 지운다(서버 토큰 폐기는 가능하면)."""
        if self._check_account_write(json_body=False) is None:
            return
        try:
            revoked = self.account.sign_out()
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except LogoutProblem as error:
            self._send_error(500, api_error.INTERNAL, error.message)
            return
        self._send_account(200, {"revoked_on_server": revoked})

    def _send_sync_problem(self, problem: SyncProblem) -> None:
        """동기화 요청의 실패: 로그인이 필요하면 409, 결과를 알 수 없으면 504, 서버 문제면 503(사유는 사용자용 문장)."""
        if problem.signed_out:
            self._send_error(409, api_error.INVALID_REQUEST, problem.message)
        elif problem.uncertain:
            self._send_error(STATUS_OUTCOME_UNKNOWN, api_error.UNAVAILABLE, problem.message)
        else:
            self._send_error(503, api_error.UNAVAILABLE, problem.message)

    def _get_sync_plan(self) -> None:
        """GET /api/sync/plan — 로그인 직후 "무엇을 서버에 올릴까요?" 확인 창의 내용(서버 목록과 이 PC 목록을 견준 것)."""
        try:
            plan = self.account.sync_plan(self.goals_db_path)
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, plan)

    def _apply_sync(self) -> None:
        """POST /api/sync/apply {"accepted": [key…], "email", "session"} — 체크한 항목만 서버에 올리고·합치고·가져온다. 체크하지 않은 이 PC 목표는 올리지 않는다."""
        body = self._check_account_write(json_body=True)
        if body is None:
            return
        accepted = body.get("accepted")
        email = body.get("email")
        session = body.get("session")
        if set(body) != {"accepted", "email", "session"}:
            # 어느 칸이 어긋났는지 로그에 남긴다(값은 남기지 않는다). 화면이 낡은 빌드일 때 원인을 바로 알 수 있다.
            logger.warning("sync apply 본문 칸이 맞지 않음: 받은 칸=%s", sorted(str(key) for key in body))
        if (
            set(body) != {"accepted", "email", "session"}
            or not _optional_text(email, MAX_EMAIL_LENGTH)
            or not _optional_text(session, MAX_SESSION_KEY_LENGTH)
            or not isinstance(accepted, list)
            or len(accepted) > MAX_SYNC_CHOICES
            or not all(isinstance(key, str) and 0 < len(key) <= MAX_SYNC_KEY_LENGTH for key in accepted)
        ):
            self._send_error(
                400, api_error.INVALID_REQUEST, "accepted(항목 이름 목록), email·session(확인한 로그인) 칸만 보내야 합니다."
            )
            return
        try:
            result = self.account.sync_apply(self.goals_db_path, accepted, email, session)
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncBusy:
            self._send_error(409, api_error.INVALID_REQUEST, "이미 동기화를 처리하는 중입니다.")
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, result)

    def _get_sync_status(self) -> None:
        """GET /api/sync/status — 동기화가 잘 되고 있는지(꺼짐/기다리는 중/곧 동기화/정상/오류/에이전트 멈춤). 이 PC의 goals.db만 읽고
        서버를 부르지 않는다."""
        try:
            with GoalStore(self.goals_db_path) as store:
                enabled = store.get_meta(META_SYNC_ENABLED) == "1"
                record = sync_status.read_record(store)
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        described = sync_status.describe(
            record, enabled=enabled, now=datetime.now(UTC), signed_in_since=self.account.signed_in_since()
        )
        self._send_json(200, described)

    def _get_devices(self) -> None:
        """GET /api/devices — 달성도를 보낸 기기들(서버에서 받는다). 이 PC의 기기에는 `is_this_device`가 켜진다."""
        try:
            result = self.account.list_devices(self.goals_db_path, self.sync_db_path)
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        self._send_json(200, result)

    def _delete_device(self, device_id: str, query: str) -> None:
        """DELETE /api/devices/<id>?email=…&session=… — 그 기기가 보낸 달성 기록을 서버에서 지운다.

        email·session은 기기 목록을 받았을 때의 로그인이다. 지금 로그인과 다르면 거절한다(계정 A의 목록에서 누른 삭제가 B의 기록을 지우지 않게).
        이 PC의 기기는 거절하고, 이 PC의 기기를 확인할 수 없을 때(동기화를 켰는데 에이전트가 기기 ID를 아직 알리지 않음)도 거절한다.
        """
        if self._check_account_write(json_body=False) is None:
            return
        values = parse_qs(query, keep_blank_values=True)
        emails = values.get("email", [])
        sessions = values.get("session", [])
        if (
            set(values) - {"email", "session"}
            or len(emails) != 1
            or len(sessions) != 1
            or len(emails[0]) > MAX_EMAIL_LENGTH
            or not 0 < len(sessions[0]) <= MAX_SESSION_KEY_LENGTH
        ):
            self._send_error(400, api_error.INVALID_REQUEST, "email과 session을 하나씩만 쿼리로 보내야 합니다.")
            return
        confirmed = emails[0] or None  # 빈 값은 "이메일을 알 수 없는 로그인"이다
        try:
            self.account.delete_device(self.goals_db_path, self.sync_db_path, device_id, confirmed, sessions[0])
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        self._send_empty(204)

    def _delete_account(self) -> None:
        """POST /api/account/delete {"email", "session"} — 서버의 계정과 모든 데이터를 지운다(되돌릴 수 없다). email·session은 사용자가
        확인한 로그인이고, 지금 로그인과 다르면 거절한다. 서버 삭제에 성공한 뒤에만 이 PC의 로그인·동기화 연결을 정리한다."""
        body = self._check_account_write(json_body=True)
        if body is None:
            return
        email = body.get("email")
        session = body.get("session")
        if (
            set(body) != {"email", "session"}
            or not _optional_text(email, MAX_EMAIL_LENGTH)
            or not (isinstance(session, str) and 0 < len(session) <= MAX_SESSION_KEY_LENGTH)
        ):
            self._send_error(400, api_error.INVALID_REQUEST, "email과 session 칸만 보내야 합니다.")
            return
        try:
            result = self.account.delete_account(self.goals_db_path, email, session)
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except SyncBusy:
            self._send_error(409, api_error.INVALID_REQUEST, "다른 동기화 작업을 처리하는 중입니다.")
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        self._send_account_after_delete(result)

    def _send_account_after_delete(self, result: dict) -> None:
        """계정 삭제 뒤의 응답. 서버에서 이미 지워졌으므로, 상태를 읽지 못해도 503을 보내지 않고 삭제 결과를 200으로 알린다.

        (503을 보내면 화면은 "지우지 못했다"로 안내한다 — 이미 지워진 계정에 대해 틀린 말이다.) 다만 **읽지 못한 것은 단정하지 않는다**:
        계정 상태를 읽지 못했으면 로그인 여부를 응답에 넣지 않고(화면이 다시 읽는다), 동기화 설정은 실제로 읽은 값을 준다 — 이 PC의 정리
        (`connections_cleared`)가 실패해 설정이 켜진 채 남았다면 켜져 있다고 그대로 알린다.
        """
        payload: dict = {}
        try:
            payload = self.account.snapshot()
        except Exception as error:
            logger.error("계정 삭제 뒤 상태를 읽지 못했습니다: %s", type(error).__name__)
        self._send_json(
            200,
            {**payload, "sync_enabled": self._sync_enabled(), "deletion_uncertain": False, "state_known": bool(payload), **result},
        )

    # --- 보고서 메일 구독(서버가 보낸다 — docs/server.md) ---

    def _mail_request(self, call, *, write: bool, parse=None) -> None:
        """메일 구독 요청의 공통 처리: 쓰기는 출처 확인·본문 읽기, 실패는 종류별 응답(서버가 받지 않음 → 그 상태·코드, 로그인·연결 → 동기화와 같게)."""
        argument = None
        if write:
            try:
                check_write_origin(self.headers.get("Origin"), self.allowed_origins)
                if parse is not None:
                    argument = parse(read_json_object(self.headers, self.rfile))
            except BadRequest as error:
                self._send_bad_request(error)
                return
        try:
            result = call(argument)
        except AccountUnavailable:
            self._send_account_unavailable()
            return
        except MailProblem as problem:
            self._send_json(problem.status, {"error": {"code": problem.code, "message": problem.message}})
            return
        except SyncProblem as problem:
            self._send_sync_problem(problem)
            return
        if result is None:
            self._send_empty(204)
            return
        self._send_json(200, result)

    def _get_mail_subscription(self) -> None:
        """GET /api/mail/subscription — 보고서 메일 구독(목표는 이 PC의 id·이름)과 매일 구독 가능 여부."""
        self._mail_request(lambda _: self.account.mail_subscription(self.goals_db_path), write=False)

    def _put_mail_subscription(self) -> None:
        """PUT /api/mail/subscription — 신청·변경. 다른 목표를 구독 중이면 409 subscription_exists(replace로 옮긴다)."""
        self._mail_request(
            lambda request: self.account.put_mail_subscription(self.goals_db_path, request),
            write=True,
            parse=subscription_request,
        )

    def _set_mail_status(self) -> None:
        """POST /api/mail/subscription/status {"status": "active" | "paused"} — 켜고 끈다."""
        self._mail_request(
            lambda request: self.account.set_mail_status(self.goals_db_path, request),
            write=True,
            parse=status_request,
        )

    def _delete_mail_subscription(self, query: str) -> None:
        """DELETE /api/mail/subscription?email=…&session=… — 그만둔다(신청한 것이 없어도 204). email·session은 구독을 읽었을 때의 로그인이고,
        지금 로그인과 다르면 거절한다(기기 삭제와 같은 규칙)."""
        values = parse_qs(query, keep_blank_values=True)
        emails, sessions = values.get("email", []), values.get("session", [])
        if (
            set(values) - {"email", "session"}
            or len(emails) != 1
            or len(sessions) != 1
            or len(emails[0]) > MAX_EMAIL_LENGTH
            or not 0 < len(sessions[0]) <= MAX_SESSION_KEY_LENGTH
        ):
            self._send_error(400, api_error.INVALID_REQUEST, "email과 session을 하나씩만 쿼리로 보내야 합니다.")
            return
        confirmed = emails[0] or None

        def run(_):
            self.account.delete_mail_subscription(self.goals_db_path, confirmed, sessions[0])
            return None

        self._mail_request(run, write=True)

    def _send_test_mail(self) -> None:
        """POST /api/mail/test — 로그인한 계정의 주소로 시험 메일을 보낸다."""
        self._mail_request(lambda _: self.account.send_test_mail(self.goals_db_path), write=True)

    def _send_account_unavailable(self) -> None:
        """계정 기능을 쓸 수 없는 환경(cloud 없음)의 요청에 503."""
        self._send_error(503, api_error.UNAVAILABLE, "이 설치에서는 로그인 기능을 쓸 수 없습니다.")

    # --- 새 버전 확인(docs/install-and-run.md) ---

    def _check_update(self) -> None:
        """POST /api/update/check — 하루를 기다리지 않고 지금 GitHub에 묻는다("지금 확인")."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        self._send_json(200, self.update_checker.state(force=True))

    def _set_update_settings(self) -> None:
        """POST /api/update/settings {"enabled": bool} 또는 {"dismissed": "<버전>"} — 새 버전 확인을 켜고 끄거나, 그 버전을 "나중에"로 넘긴다.
        저장하지 못하면 503(바뀐 것처럼 답하지 않는다)."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            body = read_json_object(self.headers, self.rfile)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        enabled = set(body) == {"enabled"} and isinstance(body["enabled"], bool)
        dismissed = set(body) == {"dismissed"} and isinstance(body["dismissed"], str) and len(body["dismissed"]) <= 64
        if not (enabled or dismissed):
            self._send_error(400, api_error.INVALID_REQUEST, "enabled(true/false) 또는 dismissed(버전) 하나만 보내야 합니다.")
            return
        try:
            state = (
                self.update_checker.set_enabled(body["enabled"])
                if enabled
                else self.update_checker.dismiss(body["dismissed"])
            )
        except ValueError:
            self._send_error(400, api_error.INVALID_REQUEST, "dismissed는 버전이어야 합니다.")
            return
        except UpdateSettingsFailed as error:
            self._send_error(503, api_error.UNAVAILABLE, str(error))
            return
        self._send_json(200, state)

    def _update_download_url(self) -> str:
        """"받기"가 열 주소: 알고 있는 새 버전의 설치 프로그램(없으면 그 릴리스 페이지, 새 버전이 없으면 목록)."""
        latest = self.update_checker.state()["latest"]
        return latest["download_url"] if latest else LINKS["releases"]

    def _open_link(self) -> None:
        """POST /api/links/open {"link"} — 고정된 목록의 바깥 링크를 시스템 브라우저로 연다."""
        body = self._check_account_write(json_body=True)
        if body is None:
            return
        link = body.get("link")
        if set(body) != {"link"} or not isinstance(link, str):
            self._send_error(400, api_error.INVALID_REQUEST, "link 칸 하나만 보내야 합니다.")
            return
        outcome = self.link_opener(link, update_url=self._update_download_url)
        if outcome == LINK_OPENED:
            self._send_empty(204)
        elif outcome == LINK_FAILED:
            # 화면이 직접 열기를 시도할 수 있게 실패를 알린다(204로 답하면 열린 줄 안다).
            self._send_error(503, api_error.UNAVAILABLE, "브라우저를 열지 못했습니다.")
        else:
            self._send_error(400, api_error.INVALID_REQUEST, "열 수 없는 링크입니다.")

    def _get_launchable(self) -> None:
        """GET /api/processes/launchable — 화면에서 실행할 수 있는 프로세스 이름들(`processes`)과 그중 사용자가 숨긴 것(`hidden`).

        화면은 `processes`에 있는 항목에만 실행 단추를 그리고, 숨긴 프로세스의 상세 화면에는 "다시 보이기"를 둔다.
        """
        try:
            paths = recorded_exe_paths(self.db_path)
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return
        shown, hidden = split_by_hidden(launchable_names(paths), self.hidden_launch.names())
        self._send_json(200, {"processes": shown, "hidden": hidden})

    def _set_launch_visibility(self, name: str) -> None:
        """POST /api/processes/<이름>/launch-visibility {"hidden": bool} — 이 프로세스를 실행 목록에서 숨기거나 다시 보이게 한다(이 PC에만 저장).

        실행 단추만 숨긴다 — 기록·집계·목표 연결에는 영향이 없다. 저장하지 못하면 503(바뀐 것처럼 답하지 않는다).
        """
        body = self._check_account_write(json_body=True)
        if body is None:
            return
        if set(body) != {"hidden"} or not isinstance(body["hidden"], bool):
            self._send_error(400, api_error.INVALID_REQUEST, "hidden(true/false) 칸 하나만 보내야 합니다.")
            return
        if not is_valid_process_name(name):
            self._send_error(400, api_error.INVALID_REQUEST, "프로그램 이름이 올바르지 않습니다.")
            return
        try:
            self.hidden_launch.set_hidden(name, body["hidden"])
        except ValueError as error:
            self._send_error(400, api_error.INVALID_REQUEST, str(error))
            return
        except OSError as error:
            logger.warning("실행 목록 숨김을 저장하지 못했습니다: %s", type(error).__name__)
            self._send_error(503, api_error.UNAVAILABLE, "설정을 저장하지 못했습니다.")
            return
        self._send_empty(204)

    def _launch_process(self, name: str) -> None:
        """POST /api/processes/<이름>/launch — recorder가 기록한 그 이름의 프로그램을 띄운다(본문 없음).

        경로는 받지 않는다. 기록이 없거나 실행할 수 없는 것(process_launch.is_launchable)은 404, 띄우지 못하면 503이다. 쓰기 요청과 같은 보호(허용된 Origin,
        본문 없음)를 받는다 — 다른 웹페이지가 이 PC의 프로그램을 띄우지 못하게.
        """
        if self._check_account_write(json_body=False) is None:
            return
        try:
            paths = recorded_exe_paths(self.db_path)
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return
        exe_path = paths.get(name)
        if not is_launchable(name, exe_path):
            self._send_error(404, api_error.NOT_FOUND, "실행할 수 없는 프로그램입니다.")
            return
        try:
            self.program_starter(exe_path)
        except OSError as error:
            logger.warning("프로그램을 띄우지 못했습니다: %s", type(error).__name__)
            self._send_error(503, api_error.UNAVAILABLE, "프로그램을 실행하지 못했습니다.")
            return
        logger.info("화면의 요청으로 프로그램을 띄웠습니다.")
        self._send_empty(204)

    def _open_site(self) -> None:
        """POST /api/sites/open {"browser", "domain"} — 목표에 연결한 사이트를 그 브라우저로 연다(`https://<도메인>/`).

        주소도 경로도 받지 않는다. 어느 목표에든 연결한 (브라우저, 도메인)이고 그 브라우저가 실행할 수 있는 것(process_launch.is_launchable)일 때만 열고,
        아니면 404, 띄우지 못하면 503이다. 쓰기 요청과 같은 보호(허용된 Origin, JSON 본문)를 받는다 — 다른 웹페이지가 이 PC의 브라우저로 아무 주소나 열지 못하게.
        """
        body = self._check_account_write(json_body=True)
        if body is None:
            return
        browser, domain = body.get("browser"), body.get("domain")
        if set(body) != {"browser", "domain"} or not is_valid_process_name(browser) or not is_valid_domain(domain):
            self._send_error(400, api_error.INVALID_REQUEST, "browser(브라우저 이름)와 domain(도메인) 칸만 보내야 합니다.")
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                goals = store.list_goals()
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        wanted = site_key(browser, domain)
        if not any(site_key(site.browser, site.domain) == wanted for goal in goals for site in goal.sites):
            self._send_error(404, api_error.NOT_FOUND, "목표에 연결한 사이트가 아닙니다.")
            return
        try:
            paths = recorded_exe_paths(self.db_path)
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return
        exe_path = paths.get(browser)
        if not is_launchable(browser, exe_path):
            self._send_error(404, api_error.NOT_FOUND, "열 수 없는 브라우저입니다.")
            return
        try:
            self.site_starter(exe_path, site_url(domain))
        except OSError as error:
            logger.warning("사이트를 열지 못했습니다: %s", type(error).__name__)
            self._send_error(503, api_error.UNAVAILABLE, "사이트를 열지 못했습니다.")
            return
        logger.info("화면의 요청으로 사이트를 열었습니다.")  # 도메인은 남기지 않는다(로그에 방문 기록을 남기지 않게)
        self._send_empty(204)

    def _get_goals(self) -> None:
        """저장된 목표 목록."""
        try:
            with GoalStore(self.goals_db_path) as store:
                goals = store.list_goals()
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, {"goals": [goal_json(goal) for goal in goals]})

    def _not_found(self, what: str) -> None:
        self._send_error(404, api_error.NOT_FOUND, f"{what} not found")

    def _get_alerts(self, goal_id: int) -> None:
        """GET /api/goals/<id>/alerts — 목표의 알림 규칙들(만든 순서)."""
        try:
            with GoalStore(self.goals_db_path) as store:
                if store.get(goal_id) is None:
                    self._not_found("goal")
                    return
                alerts = store.list_alerts(goal_id)
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, {"alerts": [alert_json(alert) for alert in alerts]})

    def _notifier_running(self) -> bool:
        """알림 에이전트가 돌고 있는가(박동 파일이 NOTIFIER_SILENT_SECONDS 안에 갱신됐다). 멈췄으면 알림이 가지 않는다."""
        age = heartbeat.age_seconds(self.notifier_heartbeat)
        return age is not None and age <= NOTIFIER_SILENT_SECONDS

    def _get_all_alerts(self) -> None:
        """GET /api/alerts — 목표 설정 화면: 모든 목표의 알림 규칙(만든 순서, 꺼진 것 포함)과 알림 에이전트가 돌고 있는지.

        보여 주기만 하는 화면이라 오늘의 상태는 계산하지 않는다(그건 /api/alerts/today). 이 PC의 goals.db만 읽는다.
        """
        try:
            with GoalStore(self.goals_db_path) as store:
                alerts = store.list_alerts()
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(
            200, {"alerts": [alert_json(alert) for alert in alerts], "notifier_running": self._notifier_running()}
        )

    def _get_today_alerts(self) -> None:
        """GET /api/alerts/today — 홈 "오늘의 알림": 오늘 적용되는 알림 규칙의 상태(채움·진행 중·놓침)와 알림 에이전트가 돌고 있는지.

        알림 에이전트와 같은 규칙(`goals.alert_states`)과 같은 측정(오늘 이 PC의 자정부터 지금까지, 지금의 연결)으로 계산해서, 화면의 상태와 실제
        알림이 어긋나지 않는다. 이 PC의 DB만 읽고 서버를 부르지 않는다. 규칙이 없으면 기록 DB를 열지 않는다.
        """
        now = self.local_now()
        try:
            with GoalStore(self.goals_db_path) as store:
                alerts = store.list_alerts()
                goals = store.list_goals()
                fired = store.fired_alert_ids(now.date())
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        by_process: dict[str, float] = {}
        goal_seconds: dict[int, float] = {}
        if alerts:
            midnight = local_midnight(now.date())  # 서머타임이 바뀌는 날도 그날 자정의 오프셋으로(알림 에이전트와 같은 경계)
            try:
                conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
                try:
                    by_process, by_site = active_seconds_by_target(conn, midnight, now, browsers_with_sites(goals))
                finally:
                    conn.close()
            except sqlite3.Error as error:
                self._send_unavailable("집계 DB", error)
                return
            progress, _ = compute_progress(goals, by_process, by_site)
            goal_seconds = {item.goal_id: item.active_seconds for item in progress}
        states = alert_states(
            alerts, goals, now=now, seconds_by_process=by_process, goal_seconds=goal_seconds, already_fired=fired
        )
        payload = today_alerts_payload(
            states, goals_with_rules=[alert.goal_id for alert in alerts], notifier_running=self._notifier_running()
        )
        self._send_json(200, payload)

    def _write_alert(self, goal_id: int, alert_id: int | None) -> None:
        """알림 규칙 만들기(alert_id가 None, 201)·통째로 바꾸기(200). 출처·본문 형식을 먼저 검사하고 입력은 goals가 검증한다."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            fields = alert_fields(read_json_object(self.headers, self.rfile))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                if alert_id is not None:
                    current = store.get_alert(alert_id)
                    if current is None or current.goal_id != goal_id:
                        self._not_found("alert")
                        return
                    alert = store.update_alert(alert_id, **fields)
                else:
                    alert = store.create_alert(goal_id, **fields)
        except GoalValidationError as error:
            self._send_json(400, validation_error_body(error))
            return
        except GoalNotFoundError:
            self._not_found("goal")
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(201 if alert_id is None else 200, alert_json(alert))

    def _delete_alert(self, goal_id: int, alert_id: int) -> None:
        """DELETE /api/goals/<id>/alerts/<alert_id> — 알림 규칙을 지운다."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            reject_body(self.headers)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                current = store.get_alert(alert_id)
                if current is None or current.goal_id != goal_id:
                    self._not_found("alert")
                    return
                store.delete_alert(alert_id)
        except GoalNotFoundError:
            self._not_found("alert")
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_empty(204)

    def _get_schedule(self, goal_id: int) -> None:
        """GET /api/goals/<id>/report-schedule — 보고서 일정(없으면 schedule이 null)."""
        try:
            with GoalStore(self.goals_db_path) as store:
                if store.get(goal_id) is None:
                    self._not_found("goal")
                    return
                schedule = store.report_schedule(goal_id)
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, {"schedule": None if schedule is None else schedule_json(schedule)})

    def _write_schedule(self, goal_id: int) -> None:
        """PUT /api/goals/<id>/report-schedule — 보고서 일정을 만들거나 통째로 바꾼다."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            fields = schedule_fields(read_json_object(self.headers, self.rfile))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                schedule = store.set_report_schedule(goal_id, **fields)
        except GoalValidationError as error:
            self._send_json(400, validation_error_body(error))
            return
        except GoalNotFoundError:
            self._not_found("goal")
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, schedule_json(schedule))

    def _delete_schedule(self, goal_id: int) -> None:
        """DELETE /api/goals/<id>/report-schedule — 보고서 일정을 지운다."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            reject_body(self.headers)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                store.delete_report_schedule(goal_id)
        except GoalNotFoundError:
            self._not_found("schedule")
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_empty(204)

    def _get_report_settings(self) -> None:
        """GET /api/daily-report/settings — 하루 보고서 알림 설정(앱 전체에 하나, 정한 적이 없으면 기본 — 보고서 설정 화면)."""
        try:
            with GoalStore(self.goals_db_path) as store:
                settings = store.report_settings()
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, settings_json(settings))

    def _write_report_settings(self) -> None:
        """PUT /api/daily-report/settings — 하루 보고서 알림을 켜고 끄거나 받을 시각을 바꾼다(앱 전체에 하나, 아무 시각이나)."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            fields = settings_fields(read_json_object(self.headers, self.rfile))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                saved = store.set_report_settings(**fields)
        except GoalValidationError as error:
            self._send_json(400, validation_error_body(error))
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, settings_json(saved))

    def _get_daily_report(self, raw_day: str) -> None:
        """GET /api/daily-reports/<날짜> — 그날의 보고서. 아직 없고 쓸 수 있는 날(지난 60일 ~ 어제, 오늘 00:05 뒤)이면 **지금 작성한다**
        (알림 에이전트보다 먼저 열었을 때 — 먼저 쓴 쪽이 남는다, packages/reports). 이미 쓴 보고서는 범위와 상관없이 보인다. 서버를 부르지 않는다."""
        try:
            day = parse_report_day(unquote(raw_day))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        now = self.local_now()
        today = now.date()
        first, last = writable_window(today)
        try:
            with GoalStore(self.goals_db_path) as store:
                report = store.daily_report(day)
                status = REPORT_READY
                if report is None and not first <= day <= last:
                    status = REPORT_OUT_OF_RANGE
                elif report is None:
                    report = write_report(store, self.db_path, day, now=now)
                    status = REPORT_READY if report is not None else REPORT_NONE
        except ReportNotReadyError:
            report, status = None, REPORT_NOT_READY
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB·집계 DB", error)
            return
        self._send_json(200, report_response(day, status, report, today=today))

    def _get_period_report(self, raw_query: str) -> None:
        """GET /api/period-reports?start=YYYY-MM-DD&end=YYYY-MM-DD — 구간(양끝 포함, 31일까지) 안 하루 보고서들을 합친 지표.
        아직 없는 날은 하루 보고서 API처럼 **지금 작성한다**(지난 60일 ~ 어제). 서버를 부르지 않는다."""
        try:
            start, end = parse_period(parse_qs(raw_query))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                report = period_report(store, self.db_path, start, end, now=self.local_now())
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB·집계 DB", error)
            return
        self._send_json(200, period_response(report))

    def _write_reflection(self, raw_day: str) -> None:
        """PUT /api/daily-reports/<날짜>/reflection — 그날 보고서의 회고를 쓰거나 고치거나 지운다(`{"reflection": 글 또는 null}`).
        보고서에서 바꿀 수 있는 것은 이것뿐이다. 보고서가 없으면 404."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            day = parse_report_day(unquote(raw_day))
            value = reflection_value(read_json_object(self.headers, self.rfile))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                saved = store.set_reflection(day, value)
        except GoalValidationError as error:
            self._send_json(400, validation_error_body(error))
            return
        except LookupError:
            self._not_found("report")
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, {"reflection": saved.reflection, "reflection_updated_at": saved.reflection_updated_at})

    def _get_goal_progress(self, raw_query: str) -> None:
        """구간의 목표별 수행 시간과 요약(홈 왼쪽 요약용). 수행 시간 = 연결 프로세스의 활성 시간 합."""
        try:
            start, end = _usage_bounds(parse_qs(raw_query))
        except ValueError as exc:
            self._send_error(400, api_error.INVALID_REQUEST, str(exc))
            return
        try:
            days = days_between(start, end)
        except (OverflowError, OSError, ValueError):
            # 이 PC의 시간대로 바꿀 수 없는 먼 날짜(Windows는 1970년 이전도 OSError)다. 처리하지 않으면 응답 없이 연결이 끊긴다.
            self._send_error(400, api_error.INVALID_REQUEST, "start/end가 이 PC의 시간대로 바꿀 수 있는 날짜 범위를 벗어났습니다.")
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                goals = store.list_goals()
                # 달성률의 분모: 구간의 각 날짜(이 PC의 시간대)에 그날 적용된 목표의 하루 목표 분을 더한 것(정의는 goals.targets)
                targets = period_target_minutes(store, days)
                # 분자: 날마다 그날의 연결로 센다. 연결(과 기간 안인 목표)이 같은 연속된 날은 한 조각이라, 바꾼 적이 없으면 한 번만 잰다.
                segments = counting_segments(store, days, goals)
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                measured = []
                for segment_days, counting in segments:
                    if not counting:
                        continue  # 그 날들에 세는 목표가 없다(모두 기간 밖이거나 아직 없던 목표)
                    window_start = max(start, local_midnight(segment_days[0]))
                    window_end = min(end, local_midnight(segment_days[-1] + timedelta(days=1)))
                    if window_start >= window_end:
                        continue
                    by_process, sites = active_seconds_by_target(
                        conn, window_start, window_end, browsers_with_sites(counting)
                    )
                    measured.append((counting, by_process, sites))
            finally:
                conn.close()
        except sqlite3.Error as error:
            self._send_unavailable("집계 DB", error)
            return
        self._send_json(
            200,
            progress_payload(goals, start.astimezone(UTC).isoformat(), end.astimezone(UTC).isoformat(), measured, targets),
        )

    def _get_goal_totals(self, raw_query: str) -> None:
        """GET /api/goals/all-devices?from=YYYY-MM-DD&to=YYYY-MM-DD — 목표별 모든 기기의 수행 시간 합계(분, 끝날 포함).

        홈 요약의 "전체 xx분 | 현 기기 xx분"에서 **전체**를 채운다(현 기기는 `/api/goals/progress`). 이 요청은 **항상 200**이다 —
        다른 기기의 기록을 받을 수 없어도(로그인 전, 동기화 꺼짐, 서버에 닿지 못함) 화면은 이 PC의 값을 그대로 보여 주고, 합계 칸만 달라지면 된다.
        `state`: `local`(받을 수 없는 상태 — 이 PC의 값이 전체다) / `synced`(서버 합계) / `unavailable`(받으려 했지만 실패 — 합계 칸을 "-"로 둔다).
        입력(날짜 형식, 끝날이 시작일보다 앞, 400일 초과)이 틀린 경우만 400이다.
        """
        try:
            start_day, end_day = _day_bounds(parse_qs(raw_query))
        except ValueError as exc:
            self._send_error(400, api_error.INVALID_REQUEST, str(exc))
            return
        try:
            result = self.account.goal_totals(self.goals_db_path, start_day, end_day)
        except AccountUnavailable:
            result = {"state": "local", "goals": []}
        except SyncProblem as problem:
            logger.info("모든 기기 합계를 받지 못했습니다: %s", "로그인 필요" if problem.signed_out else "서버 문제")
            result = {"state": "unavailable", "goals": []}
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(200, result)

    def _write_goal(self, goal_id: int | None) -> None:
        """목표 생성(goal_id가 None)·교체. 출처·본문 형식을 먼저 검사하고, 입력은 goals가 엄격하게 검증한다.

        연결할 프로세스는 recorder가 기록한 이름이어야 한다(기록된 적 없는 이름을 연결해 수행 시간이
        영원히 0이 되는 일을 막는다).
        """
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            fields = goal_fields(read_json_object(self.headers, self.rfile))
        except BadRequest as error:
            self._send_bad_request(error)
            return
        # 연결할 것이 없으면 기록 DB를 읽을 이유가 없다 — DB를 못 읽는 중에도 연결 없는 목표는 저장된다.
        recorded: list[str] | None = None
        if fields["processes"]:
            recorded = self._recorded_process_names()
            if recorded is None:
                return
        recorded_sites: set[tuple[str, str]] | None = None
        if fields["sites"]:
            recorded_sites = self._recorded_sites()
            if recorded_sites is None:
                return
        known = {
            "known_processes": recorded,
            "known_sites": recorded_sites,
            "known_browsers": {browser.process_name for browser in BROWSERS},
            # 기간의 시작·종료가 오늘 이후인지 확인하는 기준: 이 PC의 로컬 날짜(구간을 정하는 화면과 같은 시계)
            "today": datetime.now().astimezone().date(),
        }
        try:
            with GoalStore(self.goals_db_path) as store:
                if goal_id is None:
                    goal = store.create(**fields, **known)
                else:
                    goal = store.update(goal_id, **fields, **known)
        except GoalValidationError as error:
            self._send_json(400, validation_error_body(error))
            return
        except GoalNotFoundError:
            self._send_error(404, api_error.NOT_FOUND, "goal not found")
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_json(201 if goal_id is None else 200, goal_json(goal))

    def _delete_goal(self, goal_id: int) -> None:
        """목표를 지운다(연결 정보도 같이). 출처를 검사하고, 지난 날의 스냅샷은 남는다."""
        try:
            check_write_origin(self.headers.get("Origin"), self.allowed_origins)
            reject_body(self.headers)
        except BadRequest as error:
            self._send_bad_request(error)
            return
        try:
            with GoalStore(self.goals_db_path) as store:
                store.delete(goal_id)
        except GoalNotFoundError:
            self._send_error(404, api_error.NOT_FOUND, "goal not found")
            return
        except (sqlite3.Error, SchemaVersionError) as error:
            self._send_unavailable("목표 DB", error)
            return
        self._send_empty(204)

    def _get_usage(self, raw_query: str) -> None:
        """읽기 전용(mode=ro)으로 연다 — hub는 조회만 하는 쪽이라 쓰기 가능한
        연결을 열어둘 이유가 없고, recorder가 쓰는 도중에도 안전하게 읽을 수
        있다(WAL 모드). DB가 아직 없거나(recorder가 한 번도 안 돈 경우) 읽는
        중 문제가 생기면, 응답 없이 연결이 끊기는 대신 503으로 알린다.
        """
        try:
            start, end = _usage_bounds(parse_qs(raw_query))
        except ValueError as exc:
            self._send_error(400, api_error.INVALID_REQUEST, str(exc))
            return

        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                payload = usage_by_range(conn, start, end)
            finally:
                conn.close()
        except sqlite3.Error:
            logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
            self._send_error(503, api_error.UNAVAILABLE, "database unavailable")
            return

        self._send_json(200, payload)

    def _get_browsers(self) -> None:
        """사이트(도메인)를 기록하는 브라우저 프로세스 이름 목록.

        화면이 어느 프로세스의 상세에 사이트 목록을 붙일지 알려고 쓴다. 목록의 원본은
        chromium.browsers(recorder가 쓰는 것과 같은 표)라서, 화면이 자기 목록을 따로 들고 있다가
        서로 어긋나는 일이 없다. 기록된 데이터가 아니라 지원 범위라 DB를 읽지 않고, 민감하지 않아
        아이콘처럼 요청한 페이지를 따지지 않는다.
        """
        self._send_json(200, {"browsers": [browser.process_name for browser in BROWSERS]})

    def _get_site_usage(self, raw_query: str) -> None:
        """구간의 사이트(도메인)별 사용 시간(브라우저 상세 화면의 사이트 목록용).

        process 쿼리 파라미터가 어느 브라우저의 사용 시간인지 정한다.

        사이트 컬럼이 생기기 전의 옛 DB는 hub가 고치지 않고(읽기 전용) 빈 목록으로 답한다.
        """
        query = parse_qs(raw_query)
        try:
            start, end = _usage_bounds(query)
            process = query.get("process", [""])[0]
            if not process:
                raise ValueError("process가 필요합니다.")
        except ValueError as exc:
            self._send_error(400, api_error.INVALID_REQUEST, str(exc))
            return

        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                payload = site_usage_by_range(conn, process, start, end)
            finally:
                conn.close()
        except sqlite3.OperationalError as exc:
            if not is_missing_site_schema(exc):
                logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
                self._send_error(503, api_error.UNAVAILABLE, "database unavailable")
                return
            payload = {
                "start": start.isoformat(),
                "end": end.isoformat(),
                "by_site": [],
            }
        except sqlite3.Error:
            logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
            self._send_error(503, api_error.UNAVAILABLE, "database unavailable")
            return

        self._send_json(200, payload)

    def _get_site_icon(self, domain: str) -> None:
        """도메인 → Chrome이 저장해 둔 아이콘 PNG.

        recorder가 기록한 도메인(sites 테이블)만 받는다 — 임의의 도메인에 대한 아이콘 조회가
        브라우저 기록을 더듬는 통로가 되지 않게 한다. UI가 아닌 페이지의 요청은 기록 여부를
        드러내지 않도록 똑같이 거부한다(is_trusted_page). 요청은 이 PC의 파일만 읽고 외부로
        나가지 않는다.
        """
        if not self._is_from_trusted_page():
            self._send_icon_denied()
            return
        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                known = conn.execute(
                    "SELECT 1 FROM sites WHERE domain = ?", (domain,)
                ).fetchone()
            finally:
                conn.close()
        except sqlite3.OperationalError as exc:
            if not is_missing_site_schema(exc):
                logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
                self._send_error(503, api_error.UNAVAILABLE, "database unavailable")
                return
            known = None
        except sqlite3.Error:
            logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
            self._send_error(503, api_error.UNAVAILABLE, "database unavailable")
            return

        self._send_icon(
            self.site_icon_store.get(domain) if known else None,
            SITE_ICON_TTL_SECONDS,
        )

    def _get_process_usage(self, process_name: str, raw_query: str) -> None:
        """한 프로세스의 사용 시간을 edges가 나누는 칸별로 돌려준다(상세 화면용)."""
        try:
            edges = _usage_edges(parse_qs(raw_query))
        except ValueError as exc:
            self._send_error(400, api_error.INVALID_REQUEST, str(exc))
            return

        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                known = conn.execute(
                    "SELECT 1 FROM processes WHERE name = ?", (process_name,)
                ).fetchone()
                payload = (
                    process_usage_by_bucket(conn, process_name, edges) if known else None
                )
            finally:
                conn.close()
        except sqlite3.Error:
            logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
            self._send_error(503, api_error.UNAVAILABLE, "database unavailable")
            return

        if payload is None:
            self._send_error(404, api_error.NOT_FOUND, "process not found")
            return
        self._send_json(200, payload)

    def _get_icon(self, process_name: str) -> None:
        """프로세스 이름 → exe 경로(DB) → 아이콘 PNG.

        클라이언트가 경로를 주지 않고 이름만 준다 — 임의 경로의 파일을 열어 보는
        요청이 되지 않도록, 경로는 recorder가 기록해 둔 것만 쓴다. 아이콘이 없는
        경우에도 잠시 캐시하게 해서(브라우저가 같은 404를 계속 다시 묻지 않게)
        차트가 15초마다 다시 그려져도 요청이 늘어나지 않는다. UI가 아닌 페이지의
        요청은 기록 여부를 드러내지 않도록 거부한다(is_trusted_page).
        """
        if not self._is_from_trusted_page():
            self._send_icon_denied()
            return
        try:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                row = conn.execute(
                    "SELECT exe_path FROM processes WHERE name = ?", (process_name,)
                ).fetchone()
            finally:
                conn.close()
        except sqlite3.OperationalError as exc:
            if "no such column: exe_path" not in str(exc):
                logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
                self._send_error(503, api_error.UNAVAILABLE, "database unavailable")
                return
            # 새 recorder가 컬럼을 추가하기 전의 옛 DB — hub는 읽기 전용이라 직접 고치지
            # 않고, 경로가 없는 것(아이콘 없음)으로 취급한다.
            row = None
        except sqlite3.Error:
            logger.exception("집계 DB를 읽지 못했습니다: %s", self.db_path)
            self._send_error(503, api_error.UNAVAILABLE, "database unavailable")
            return

        self._send_icon(
            self.icon_store.get(row[0]) if row and row[0] else None,
            _ICON_MAX_AGE_SECONDS,
        )

    def _is_from_trusted_page(self) -> bool:
        """이 요청이 우리 UI 페이지에서 온 것인지(Referer 기준 — is_trusted_page 참고)."""
        return is_trusted_page(self.headers.get("Referer", ""), self.allowed_origins)

    def _send_icon_denied(self) -> None:
        """UI가 아닌 곳의 아이콘 요청. "아이콘 없음"과 같은 모양의 404지만 캐시하지 않는다."""
        self._send_error(404, api_error.NOT_FOUND, "icon not found", {"Cache-Control": "no-store"})

    def _send_icon(self, icon: tuple[str, bytes] | None, max_age_seconds: int) -> None:
        """(키, PNG)를 캐시 헤더와 함께 보낸다. None이면 404(짧게 캐시)."""
        if icon is None:
            self._send_error(
                404, api_error.NOT_FOUND, "icon not found", {"Cache-Control": f"private, max-age={_ICON_MISSING_MAX_AGE_SECONDS}"}
            )
            return

        key, png = icon
        etag = f'"{key}"'
        headers = {
            "ETag": etag,
            "Cache-Control": f"private, max-age={max_age_seconds}",
        }
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            return

        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(png)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(png)

    def finish(self) -> None:
        """응답을 다 보낸 뒤, 연결을 닫기 전에 아직 읽지 않은 요청 본문을 받아 버린다.

        쓰기 요청을 본문을 읽기 전에 거절하면(허용되지 않은 출처 등) 본문이 소켓에 남는다. Windows는 읽지 않은 데이터가 남은 소켓을 닫을 때 연결을 강제로
        끊어(RST) 버려, 클라이언트는 이미 보낸 응답(403 등) 대신 "연결이 끊겼다"를 본다(CI에서 계정 삭제 시험이 가끔 이렇게 실패했다). 본문이 있던 요청만
        쓰기 쪽을 먼저 닫고(응답은 끝났다고 알린다) 남은 것을 잠깐 받아 버린다.
        """
        super().finish()
        if _declared_body_length(getattr(self, "headers", None)) > 0:
            _discard_unread_input(self.connection)

    def log_request(self, code: object = "-", size: object = "-") -> None:
        """요청 한 줄을 hub 로그에 남긴다: 메서드, 경로, 상태 코드만. 쿼리(이메일·세션 키)와 본문은 남기지 않는다."""
        logger.info("%s %s -> %s", self.command, loggable_path(urlsplit(self.path).path), code)

    def log_message(self, log_format: str, *args: object) -> None:
        pass  # 기본 동작(stderr에 접근 로그 출력)을 끈다.


# 응답 뒤에 남은 요청 본문을 받아 버릴 때의 한도. 이보다 크거나 늦게 오면 기다리지 않고 닫는다(그때는 클라이언트가 연결 오류를 볼 수 있다).
_DISCARD_MAX_BYTES = 1024 * 1024
_DISCARD_MAX_SECONDS = 1.0


def _declared_body_length(headers: object) -> int:
    """요청이 밝힌 본문 길이(Content-Length). 없거나 읽을 수 없으면 0."""
    try:
        return max(0, int(headers.get("Content-Length", "0")))  # type: ignore[union-attr]
    except (AttributeError, TypeError, ValueError):
        return 0


def _discard_unread_input(connection: socket.socket) -> None:
    """응답을 마친 연결에서 클라이언트가 아직 보내는 것을 한도 안에서 받아 버린다(그다음 닫아도 연결이 강제로 끊기지 않게). 실패해도 조용히 넘어간다."""
    deadline = time.monotonic() + _DISCARD_MAX_SECONDS
    received = 0
    try:
        connection.shutdown(socket.SHUT_WR)
        while received < _DISCARD_MAX_BYTES:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            connection.settimeout(remaining)
            chunk = connection.recv(65536)
            if not chunk:
                return  # 클라이언트가 다 보내고 닫았다
            received += len(chunk)
    except OSError:
        return


def main() -> None:
    """CLI 인자(`--port`, `--db-path`)를 파싱해서 lock을 잡고 API 서버를 띄운다."""
    parser = argparse.ArgumentParser(description="whatever.log 집계 API 서버")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--goals-db-path", type=Path, default=DEFAULT_GOALS_DB_PATH)
    parser.add_argument("--sync-db-path", type=Path, default=DEFAULT_SYNC_DB_PATH, help="동기화 에이전트의 sync.db(이 PC의 기기 ID를 읽기 전용으로 확인한다)")
    parser.add_argument(
        "--allowed-origin",
        action="append",
        type=parse_origin,
        help="읽기·쓰기를 허용할 UI의 origin(여러 번 줄 수 있다). 주면 기본값(Vite dev server)을 대체한다.",
    )
    args = parser.parse_args()

    configure_logging(logger, DEFAULT_LOG_PATH)
    keep_trimmed()  # 쉬는 시간이 긴 백그라운드 프로세스 — 안 쓰는 물리 메모리를 돌려준다(common.memory)

    try:
        lock = acquire_lock(_lock_path_for_port(args.port))
    except AlreadyRunningError:
        logger.exception("시작하지 못했습니다.")
        sys.exit(EXIT_ALREADY_RUNNING)

    try:
        # 이전 실행이 비정상 종료하며 남긴 즐겨찾기 아이콘 복사본(방문 주소가 들어 있다)을 지운다.
        # 중복 실행 lock을 잡은 뒤, 이 프로세스가 작업 폴더를 만들기 전에 한 번만 한다.
        remove_stale_work_dirs(WORK_DIR_PREFIX)
        _Handler.db_path = args.db_path
        _Handler.goals_db_path = args.goals_db_path
        _Handler.sync_db_path = args.sync_db_path
        _Handler.allowed_origins = frozenset(args.allowed_origin or DEFAULT_ALLOWED_ORIGINS)
        logger.info("포트 %d에서 집계 API를 시작합니다. DB: %s", args.port, args.db_path)
        server = ThreadingHTTPServer(("127.0.0.1", args.port), _Handler)
        server.serve_forever()
    finally:
        lock.release()


if __name__ == "__main__":
    main()
