"""`whatever-log://` 주소와 화면 주소(해시)의 약속. 알림이 주소를 만들고(notifier), 주소로 열린 launcher가 화면 주소로 바꾸고, 창(desktop)이 받은 화면
주소를 검사한다 — 세 곳이 같은 규칙을 쓰게 여기 한 곳에 둔다.

주소에는 **목표 id나 날짜만** 싣는다(이름·프로세스는 싣지 않는다). 다른 프로그램도 이 주소를 열 수 있으므로, 받을 수 있는 화면은 홈·목표 개요·
그날의 보고서뿐이다.
"""

import re
from datetime import date

SCHEME = "whatever-log"
HOME_ROUTE = "#/"
#: 홈을 여는 주소(시험 알림 등).
HOME_URL = f"{SCHEME}://home"

_GOAL_URL = re.compile(rf"{SCHEME}://goal/(\d{{1,9}})/?")
_REPORT_URL = re.compile(rf"{SCHEME}://report/(\d{{4}}-\d{{2}}-\d{{2}})/?")
_GOAL_ROUTE = re.compile(r"#/goal/\d{1,9}")
_REPORT_ROUTE = re.compile(r"#/report/(\d{4}-\d{2}-\d{2})")


def goal_url(goal_id: int) -> str:
    """그 목표의 개요를 여는 주소(알림을 누르면 열린다)."""
    return f"{SCHEME}://goal/{goal_id}"


def report_url(day: date) -> str:
    """그날의 하루 보고서를 여는 주소("보고서가 준비됐다" 알림을 누르면 열린다)."""
    return f"{SCHEME}://report/{day.isoformat()}"


def route_from_url(url: str) -> str:
    """`whatever-log://` 주소를 화면 주소로. 목표·보고서 주소가 아니면(모르는 모양, 없는 날짜 포함) 홈."""
    text = url.strip()
    if match := _GOAL_URL.fullmatch(text):
        return f"#/goal/{int(match[1])}"
    if (match := _REPORT_URL.fullmatch(text)) and _is_date(match[1]):
        return f"#/report/{match[1]}"
    return HOME_ROUTE


def is_valid_route(route: str) -> bool:
    """창이 받아도 되는 화면 주소인지: 홈(`#/`), 목표 개요(`#/goal/<id>`), 그날의 보고서(`#/report/YYYY-MM-DD`)."""
    if route == HOME_ROUTE or _GOAL_ROUTE.fullmatch(route):
        return True
    match = _REPORT_ROUTE.fullmatch(route)
    return match is not None and _is_date(match[1])


def _is_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True
