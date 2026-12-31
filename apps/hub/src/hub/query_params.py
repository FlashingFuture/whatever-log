"""hub API 쿼리의 구간 읽기(사용량의 start·end·edges, 서버 합계의 from·to). 틀리면 ValueError(사용자용 문장) — 호출부가 400으로 답한다."""

import re
from datetime import UTC, date, datetime, timedelta

# 월 단위(최대 31일) 조회까지 허용한다. 2시간은 전환이 낀 달의 여유분이다 —
# 시계가 1시간 되돌아가는 보통의 일광절약시간뿐 아니라 2시간 되돌아가는 곳
# (예: Antarctica/Troll)의 10월(31일 2시간)도 통과해야 한다. 이보다 긴 구간은
# 틱 수가 많아 쿼리가 무거워지므로 막는다.
_MAX_USAGE_SPAN = timedelta(days=31, hours=2)

def usage_bounds(query: dict[str, list[str]]) -> tuple[datetime, datetime]:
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
        raise ValueError("start와 end가 모두 필요해요.")

    try:
        start = datetime.fromisoformat(start_raw)
        end = datetime.fromisoformat(end_raw)
    except ValueError as exc:
        raise ValueError("start/end는 ISO 8601 형식이어야 해요.") from exc

    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start/end에는 타임존(예: Z, +09:00)이 있어야 해요.")
    if start >= end:
        raise ValueError("start는 end보다 앞이어야 해요.")
    if end - start > _MAX_USAGE_SPAN:
        raise ValueError("조회 구간은 최대 31일이에요.")

    try:
        return start.astimezone(UTC), end.astimezone(UTC)
    except OverflowError as exc:
        # 0001-01-01T00:00:00+01:00처럼 UTC로 바꾸면 표현 범위를 벗어나는 값.
        raise ValueError("start/end가 표현할 수 있는 날짜 범위를 벗어났어요.") from exc

# 칸 수 상한. 하루의 시간별(DST 25시간)과 한 달의 날짜별(31일)이 들어가야 한다.
_MAX_BUCKETS = 32

def usage_edges(query: dict[str, list[str]]) -> list[datetime]:
    """edges 쿼리 파라미터(쉼표로 구분한 ISO 8601 경계 목록)를 검증해 UTC로 돌려준다.

    칸 경계는 start/end와 같은 이유로 apps/ui가 로컬 타임존으로 계산해 넘긴다.
    잘못된 값이면 ValueError를 던진다(호출부가 400으로 응답).
    """
    raw = query.get("edges", [""])[0]
    if not raw:
        raise ValueError("edges가 필요해요.")
    parts = raw.split(",")
    if len(parts) < 2 or len(parts) > _MAX_BUCKETS + 1:
        raise ValueError(f"edges는 2개 이상 {_MAX_BUCKETS + 1}개 이하여야 해요.")

    try:
        edges = [datetime.fromisoformat(part) for part in parts]
    except ValueError as exc:
        raise ValueError("edges는 ISO 8601 형식이어야 해요.") from exc
    if any(edge.tzinfo is None for edge in edges):
        raise ValueError("edges에는 타임존(예: Z, +09:00)이 있어야 해요.")
    if any(later <= earlier for earlier, later in zip(edges, edges[1:])):
        raise ValueError("edges는 오름차순이어야 해요.")
    if edges[-1] - edges[0] > _MAX_USAGE_SPAN:
        raise ValueError("조회 구간은 최대 31일이에요.")

    try:
        return [edge.astimezone(UTC) for edge in edges]
    except OverflowError as exc:
        raise ValueError("edges가 표현할 수 있는 날짜 범위를 벗어났어요.") from exc



# 서버 GET /progress가 받는 구간의 최대 일수(apps/server의 parseRange와 같다)
MAX_TOTALS_DAYS = 400

_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")

def day_bounds(query: dict[str, list[str]]) -> tuple[str, str]:
    """`from`·`to`(YYYY-MM-DD, 끝날 포함)를 읽고 검사한다. 틀리면 ValueError(사용자용 문장)."""
    values = {name: query.get(name, []) for name in ("from", "to")}
    if set(query) - {"from", "to"} or any(len(found) != 1 for found in values.values()):
        raise ValueError("from·to(날짜) 하나씩만 보내야 해요.")
    days = []
    for name, (text,) in values.items():
        if not _DAY.fullmatch(text):
            raise ValueError(f"{name}은 YYYY-MM-DD 형식이어야 해요.")
        try:
            days.append(date.fromisoformat(text))
        except ValueError:
            raise ValueError(f"{name}이 없는 날짜예요.") from None
    start, end = days
    if end < start:
        raise ValueError("to는 from보다 앞설 수 없어요.")
    if (end - start).days + 1 > MAX_TOTALS_DAYS:
        raise ValueError(f"구간은 {MAX_TOTALS_DAYS}일까지예요.")
    return start.isoformat(), end.isoformat()


def one_day(query: dict[str, list[str]]) -> date:
    """`day`(YYYY-MM-DD) 하나를 읽는다 — 할 일 목록의 날. 틀리면 ValueError(사용자용 문장)."""
    found = query.get("day", [])
    if set(query) - {"day"} or len(found) != 1:
        raise ValueError("day(날짜) 하나만 보내야 해요.")
    (text,) = found
    if not _DAY.fullmatch(text):
        raise ValueError("day는 YYYY-MM-DD 형식이어야 해요.")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError("day가 없는 날짜예요.") from None
