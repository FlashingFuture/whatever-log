"""목표 입력 검증. 일부러 엄격하다 — 입력의 목적이 분명하다(목표 이름 + 하루 목표 시간 + 요일 +
연결할 프로세스 이름, 브라우저의 사이트)는 점을 이용해, 모양이 조금이라도 다르면 조용히 고쳐 받지 않고 거부한다.

- 형식(type)을 맞춘다: 숫자 칸에 문자열·불리언을 받지 않고, 목록 칸에 문자열을 받지 않는다.
- 값을 몰래 고치지 않는다: 앞뒤 공백, 중복, 범위 밖 값은 정리해 주지 않고 오류로 알린다.
  (유일한 예외: 목표 이름은 유니코드 NFC로 정규화한다 — 같은 글자의 서로 다른 표현을 같은 것으로 보기 위해서다.)
- 한 번에 모든 칸의 오류를 모아서 알린다.

이 모듈이 규칙의 원본이다. 화면의 즉시 안내는 편의일 뿐이고, 저장 전에는 항상 여기를 거친다.
"""

import re
import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from goals.errors import FieldError, GoalValidationError
from goals.models import SiteTarget

NAME_MAX_CHARS = 50
MIN_TARGET_MINUTES = 1
MAX_TARGET_MINUTES = 24 * 60
# 월(0) … 일(6) — 파이썬 date.weekday()와 같다.
WEEKDAYS = frozenset(range(7))
MAX_GOALS = 20
MAX_PROCESSES_PER_GOAL = 20
MAX_SITES_PER_GOAL = 20
DOMAIN_MAX_CHARS = 253
# 도메인에 있으면 안 되는 글자. `/`는 저장 이름(브라우저/도메인)의 구분자라 들어가면 모호해진다.
_FORBIDDEN_IN_DOMAIN = frozenset(" /\\?#@%[]")
_SITE_FIELDS = frozenset({"browser", "domain"})

# Windows 파일 이름에 쓸 수 없는 글자. 프로세스 이름은 exe 파일 이름이라 이것들이 들어갈 수 없다.
_FORBIDDEN_IN_PROCESS_NAME = frozenset('\\/:*?"<>|')
# NTFS의 파일 이름 한 칸 제한은 255 "UTF-16 코드 단위"다. 파이썬의 글자 수(코드 포인트)와 달리 이모지 같은
# 기본 다국어 평면(BMP) 밖 글자는 두 단위를 차지해서, 글자 수로 재면 제한을 넘는 이름이 통과한다.
PROCESS_NAME_MAX_UTF16_UNITS = 255
_PROCESS_SUFFIX = ".exe"
# 확장자가 있어도(`CON.exe`) 파일 이름으로 쓸 수 없는 Windows 예약 장치 이름.
_RESERVED_DEVICE_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{n}" for n in range(1, 10)}
    | {f"lpt{n}" for n in range(1, 10)}
)


@dataclass(frozen=True)
class GoalSpec:
    """검증을 통과한 입력. 저장소는 이 값만 받는다(검증되지 않은 값이 저장되지 않게 타입으로 막는다)."""

    name: str
    name_key: str
    daily_target_minutes: int
    weekdays: frozenset[int]
    # (이름, 비교 키) — 대소문자를 구분하지 않는 키 순서로 정렬돼 같은 입력은 항상 같은 순서다.
    processes: tuple[tuple[str, str], ...]
    # (사이트, 비교 키) — 비교 키(site_key) 순서.
    sites: tuple[tuple[SiteTarget, str], ...] = ()
    # 기간(없으면 둘 다 None). 정하면 둘 다 있고 시작 ≤ 종료다.
    start_date: date | None = None
    end_date: date | None = None
    # 연결의 하루 분: (종류, 비교 키, 분) — 정한 연결만. 비교 키는 processes·sites의 키와 같다.
    link_minutes: tuple[tuple[str, str, int], ...] = ()


def _utf16_units(text: str) -> int:
    """글자열이 차지하는 UTF-16 코드 단위 수(NTFS 파일 이름 길이 제한의 단위)."""
    return len(text.encode("utf-16-le")) // 2


def process_key(name: str) -> str:
    """프로세스 이름의 비교 키. Windows 파일 이름은 대소문자를 구분하지 않으므로 casefold로 같게 본다.

    목표에 연결된 프로세스와 기록된 프로세스를 맞춰 볼 때, 그리고 한 프로세스가 두 목표에 연결되는
    것을 막을 때 모두 이 키를 쓴다.
    """
    return name.casefold()


def site_key(browser: str, domain: str) -> str:
    """사이트 연결의 비교 키: `브라우저 키/도메인`. 브라우저 이름과 도메인 모두 `/`를 가질 수 없어 모호하지 않다."""
    return f"{process_key(browser)}/{domain.casefold()}"


def name_key(name: str) -> str:
    """목표 이름의 비교 키(대소문자·유니코드 표현 차이를 무시). 같은 이름의 목표를 두 개 못 만들게 한다."""
    return unicodedata.normalize("NFC", name).casefold()


def _is_plain_int(value: object) -> bool:
    """값이 진짜 정수인지(True/False 같은 bool은 제외)."""
    # bool은 int의 하위 타입이라 isinstance만으로는 True/False가 숫자로 통과한다.
    return isinstance(value, int) and not isinstance(value, bool)


def _has_control_character(text: str) -> bool:
    """제어·서식 문자가 하나라도 있는지."""
    # 제어 문자와 서식 문자(줄바꿈, 탭, 폭 없는 공백 등)는 눈에 안 보여 구분이 안 되므로 받지 않는다.
    return any(unicodedata.category(char).startswith("C") for char in text)


def check_text(value: Any, errors: list[FieldError], *, field: str, label: str, max_chars: int) -> str | None:
    """사람이 적는 한 줄 글(목표 이름·할 일 제목)을 검사해 통과하면 NFC로 정규화한 글, 아니면 errors에 한 건을 더하고 None.

    목표 이름과 할 일 제목이 같은 규칙(제어 문자·앞뒤 공백 금지, 1~max_chars자)을 쓰도록 한곳에 둔다.
    """
    if not isinstance(value, str):
        errors.append(FieldError(field, "type", f"{label}은 문자열이어야 해요."))
        return None
    text = unicodedata.normalize("NFC", value)
    if _has_control_character(text):
        errors.append(FieldError(field, "invalid_characters", f"{label}에 줄바꿈·탭 같은 제어 문자를 쓸 수 없어요."))
    elif text != text.strip():
        errors.append(FieldError(field, "whitespace_edges", f"{label}의 앞뒤에 공백이 있으면 안 돼요."))
    elif not 1 <= len(text) <= max_chars:
        errors.append(FieldError(field, "length", f"{label}은 1~{max_chars}자여야 해요."))
    else:
        return text
    return None


def _check_name(value: Any, errors: list[FieldError]) -> str | None:
    """이름 칸을 검사해 통과하면 정규화된 이름, 아니면 errors에 한 건을 더하고 None."""
    return check_text(value, errors, field="name", label="이름", max_chars=NAME_MAX_CHARS)


def _check_target_minutes(value: Any, errors: list[FieldError]) -> int | None:
    """목표 시간 칸을 검사해 통과하면 정수, 아니면 errors에 한 건을 더하고 None."""
    if not _is_plain_int(value):
        errors.append(FieldError("daily_target_minutes", "type", "목표 시간은 정수(분)여야 해요."))
        return None
    if not MIN_TARGET_MINUTES <= value <= MAX_TARGET_MINUTES:
        errors.append(
            FieldError(
                "daily_target_minutes",
                "range",
                f"목표 시간은 {MIN_TARGET_MINUTES}~{MAX_TARGET_MINUTES}분이어야 해요.",
            )
        )
        return None
    return value


def _check_weekdays(value: Any, errors: list[FieldError]) -> frozenset[int] | None:
    """요일 칸을 검사해 통과하면 요일 집합, 아니면 errors에 한 건을 더하고 None."""
    if not isinstance(value, (list, tuple)):
        errors.append(FieldError("weekdays", "type", "요일은 목록(월=0 … 일=6)이어야 해요."))
        return None
    if not value:
        errors.append(FieldError("weekdays", "empty", "적용할 요일을 하나 이상 골라야 해요."))
        return None
    if not all(_is_plain_int(day) for day in value):
        errors.append(FieldError("weekdays", "type", "요일은 정수(월=0 … 일=6)여야 해요."))
        return None
    if not all(day in WEEKDAYS for day in value):
        errors.append(FieldError("weekdays", "range", "요일은 0(월)~6(일)이어야 해요."))
        return None
    if len(set(value)) != len(value):
        errors.append(FieldError("weekdays", "duplicate", "같은 요일이 두 번 들어 있어요."))
        return None
    return frozenset(value)


# 날짜 칸의 모양: ASCII 숫자만(`\d`는 다른 문자의 숫자도 받는다). `date.fromisoformat`은 `20261105`·`2026-W45-3` 같은 다른 표기도 받아 주므로 쓰지 않는다.
_DATE_TEXT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# 기간으로 받는 해의 범위(상식적인 값만 — 잘못 넣은 먼 날짜가 저장되지 않게).
MIN_PERIOD_YEAR = 2000
MAX_PERIOD_YEAR = 2100


def check_date(field: str, label: str, value: Any, errors: list[FieldError]) -> date | None:
    """날짜 칸(`YYYY-MM-DD`)을 검사해 통과하면 date, 아니면 errors에 한 건을 더하고 None. 목표 기간과 할 일의 날짜가 같은 모양을 받는다."""
    if not isinstance(value, str):
        errors.append(FieldError(field, "type", f"{label}은 `YYYY-MM-DD` 문자열이어야 해요."))
        return None
    if _DATE_TEXT.fullmatch(value) is None:
        errors.append(FieldError(field, "format", f"{label}은 `2026-11-05` 같은 `YYYY-MM-DD` 형식이어야 해요."))
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        errors.append(FieldError(field, "format", f"{label}이 달력에 없는 날짜예요."))
        return None
    if not MIN_PERIOD_YEAR <= parsed.year <= MAX_PERIOD_YEAR:
        errors.append(FieldError(field, "range", f"{label}은 {MIN_PERIOD_YEAR}~{MAX_PERIOD_YEAR}년 사이여야 해요."))
        return None
    return parsed


def check_period(
    start_date: Any,
    end_date: Any,
    errors: list[FieldError],
    *,
    today: date | None = None,
    current: tuple[date | None, date | None] = (None, None),
) -> tuple[date | None, date | None]:
    """목표 기간 두 칸을 검사한다. 통과하면 (시작, 종료) — 기간이 없으면 (None, None).

    - 둘 다 비워 두면 기간 없음(무기한). **하나만 정하면 거부한다**(기간은 시작일과 종료일을 함께 정한다).
    - 시작 ≤ 종료.
    - **지난 날은 확정**이라 과거로는 정할 수 없다: 시작일은 오늘 이후여야 하고(오늘 포함), 종료일도 오늘 이후여야 한다. 단, 이미 저장돼 있는 값을 그대로 두는 것은 괜찮다
      (current — 지금 저장된 기간. 이미 시작한 목표를 다른 칸만 고칠 때 막히지 않게). today를 모르는 호출(서버에서 받은 값 등)은 이 규칙을 건너뛴다.
    """
    if start_date is None and end_date is None:
        return None, None
    if start_date is None or end_date is None:
        missing, label = ("start_date", "시작일") if start_date is None else ("end_date", "종료일")
        errors.append(FieldError(missing, "incomplete", f"기간을 정하려면 시작일과 종료일을 모두 정해야 해요({label}이 비어 있어요)."))
        return None, None
    start = check_date("start_date", "시작일", start_date, errors)
    end = check_date("end_date", "종료일", end_date, errors)
    if start is None or end is None:
        return None, None
    if start > end:
        errors.append(FieldError("end_date", "order", "종료일은 시작일보다 빠를 수 없어요."))
        return None, None
    ok = True
    if today is not None:
        if start != current[0] and start < today:
            errors.append(FieldError("start_date", "past", "시작일은 오늘 이후로만 정할 수 있어요."))
            ok = False
        if end != current[1] and end < today:
            errors.append(FieldError("end_date", "past", "종료일은 오늘 이후로만 정할 수 있어요."))
            ok = False
    return (start, end) if ok else (None, None)


def _process_name_problem(name: str) -> tuple[str, str] | None:
    """프로세스 이름이 올바른 exe 파일 이름이 아니면 (code, 설명), 맞으면 None."""
    if _has_control_character(name):
        return "invalid_characters", "제어 문자가 들어 있어요."
    if any(char in _FORBIDDEN_IN_PROCESS_NAME for char in name):
        return "invalid_characters", '파일 이름에 쓸 수 없는 글자(\\ / : * ? " < > |)가 있어요.'
    if name != name.strip():
        return "whitespace_edges", "앞뒤에 공백이 있으면 안 돼요."
    if not 1 <= _utf16_units(name) <= PROCESS_NAME_MAX_UTF16_UNITS:
        return "length", f"{PROCESS_NAME_MAX_UTF16_UNITS}자(UTF-16 기준) 이하여야 해요."
    if not name.casefold().endswith(_PROCESS_SUFFIX) or not name[: -len(_PROCESS_SUFFIX)].strip(" ."):
        return "not_exe", "프로세스 이름은 `이름.exe` 꼴이어야 해요."
    # Windows는 첫 점 앞의 이름이 예약어면 확장자와 상관없이 파일 이름으로 쓰지 못한다.
    if name.split(".", 1)[0].rstrip(" ").casefold() in _RESERVED_DEVICE_NAMES:
        return "reserved_name", "Windows 예약 이름(CON, PRN, AUX, NUL, COM1~9, LPT1~9)은 쓸 수 없어요."
    return None


def is_valid_process_name(name: object) -> bool:
    """연결할 수 있는 프로세스 이름인지(올바른 `*.exe` 파일 이름). 화면이 고를 수 있는 목록을 거를 때 쓴다 —
    검증과 같은 규칙이라 "목록에는 있는데 연결하면 거부되는" 일이 없다."""
    return isinstance(name, str) and _process_name_problem(name) is None


def _check_processes(
    value: Any, known_processes: Collection[str] | None, errors: list[FieldError]
) -> tuple[tuple[str, str], ...] | None:
    """연결 프로세스 칸(0~20개)을 검사해 통과하면 (이름, 키) 쌍을 키 순으로, 아니면 errors를 더하고 None."""
    if not isinstance(value, (list, tuple)):
        errors.append(FieldError("processes", "type", "연결할 프로세스는 목록이어야 해요."))
        return None
    # 비어 있어도 된다: 목표를 먼저 만들고 프로세스를 나중에 연결하는 흐름(연결한 프로세스가 없는 목표는
    # 수행 시간이 0일 뿐이다)과, 연결을 하나씩 자유롭게 풀 수 있는 화면을 위해서다.
    if len(value) > MAX_PROCESSES_PER_GOAL:
        errors.append(
            FieldError("processes", "too_many", f"한 목표에는 프로세스를 {MAX_PROCESSES_PER_GOAL}개까지 연결할 수 있어요.")
        )
        return None

    problems_before = len(errors)
    seen: set[str] = set()
    for index, item in enumerate(value):
        field = f"processes[{index}]"
        if not isinstance(item, str):
            errors.append(FieldError(field, "type", "프로세스 이름은 문자열이어야 해요."))
            continue
        problem = _process_name_problem(item)
        if problem is not None:
            errors.append(FieldError(field, problem[0], f"`{item}`: {problem[1]}"))
            continue
        if process_key(item) in seen:
            errors.append(FieldError(field, "duplicate", f"`{item}`가 두 번 들어 있어요."))
            continue
        seen.add(process_key(item))
        if known_processes is not None and item not in known_processes:
            errors.append(
                FieldError(field, "unknown_process", f"`{item}`는 기록된 적이 없는 프로세스예요.")
            )
    if len(errors) > problems_before:
        return None
    return tuple(sorted(((item, process_key(item)) for item in value), key=lambda pair: pair[1]))


def _domain_problem(domain: str) -> tuple[str, str] | None:
    """도메인이 recorder가 기록하는 모양이 아니면 (code, 설명), 맞으면 None.

    recorder는 URL의 호스트를 소문자로 두고 앞의 `www.`를 뗀 채 기록한다(chromium.urls.domain_of).
    같은 모양만 받아 기록된 도메인과 정확히 맞는다.
    """
    if _has_control_character(domain):
        return "invalid_characters", "제어 문자가 들어 있어요."
    if any(char in _FORBIDDEN_IN_DOMAIN for char in domain):
        return "invalid_characters", "도메인에 쓸 수 없는 글자(공백 / \\ ? # @ % [ ])가 있어요."
    if not 1 <= len(domain) <= DOMAIN_MAX_CHARS:
        return "length", f"도메인은 1~{DOMAIN_MAX_CHARS}자여야 해요."
    if domain != domain.casefold():
        return "not_lowercase", "도메인은 소문자여야 해요."
    if domain.startswith(("www.", ".")) or domain.endswith("."):
        return "invalid_domain", "앞의 `www.`나 앞뒤의 점 없이 기록된 도메인이어야 해요."
    return None


def is_valid_domain(domain: object) -> bool:
    """연결할 수 있는 사이트 도메인인지. 화면이 고를 수 있는 목록을 거를 때 쓴다(검증과 같은 규칙)."""
    return isinstance(domain, str) and _domain_problem(domain) is None


def _check_sites(
    value: Any,
    process_keys: set[str],
    known_sites: Collection[tuple[str, str]] | None,
    known_browsers: Collection[str] | None,
    errors: list[FieldError],
) -> tuple[tuple[SiteTarget, str], ...] | None:
    """연결 사이트 칸(0~20개)을 검사해 통과하면 (사이트, 키) 쌍을 키 순으로, 아니면 errors를 더하고 None."""
    if not isinstance(value, (list, tuple)):
        errors.append(FieldError("sites", "type", "연결할 사이트는 목록이어야 해요."))
        return None
    if len(value) > MAX_SITES_PER_GOAL:
        errors.append(
            FieldError("sites", "too_many", f"한 목표에는 사이트를 {MAX_SITES_PER_GOAL}개까지 연결할 수 있어요.")
        )
        return None

    problems_before = len(errors)
    seen: set[str] = set()
    parsed: list[tuple[SiteTarget, str]] = []
    for index, item in enumerate(value):
        field = f"sites[{index}]"
        if not isinstance(item, dict) or set(item) != _SITE_FIELDS:
            errors.append(FieldError(field, "type", "사이트는 `browser`와 `domain` 두 칸을 가진 객체여야 해요."))
            continue
        browser, domain = item["browser"], item["domain"]
        if not isinstance(browser, str) or not isinstance(domain, str):
            errors.append(FieldError(field, "type", "`browser`와 `domain`은 문자열이어야 해요."))
            continue
        problem = _process_name_problem(browser) or _domain_problem(domain)
        if problem is not None:
            errors.append(FieldError(field, problem[0], f"`{browser}`/`{domain}`: {problem[1]}"))
            continue
        if known_browsers is not None and browser not in known_browsers:
            errors.append(FieldError(field, "unknown_browser", f"`{browser}`는 사이트를 기록하는 브라우저가 아니에요."))
            continue
        key = site_key(browser, domain)
        if key in seen:
            errors.append(FieldError(field, "duplicate", f"`{browser}`의 `{domain}`이 두 번 들어 있어요."))
            continue
        seen.add(key)
        if process_key(browser) in process_keys:
            errors.append(
                FieldError(
                    field,
                    "overlaps_process",
                    f"`{browser}` 전체가 이미 연결돼 있어 그 안의 `{domain}`은 따로 연결할 수 없어요(시간이 겹쳐 세어져요).",
                )
            )
            continue
        if known_sites is not None and (browser, domain) not in known_sites:
            errors.append(FieldError(field, "unknown_site", f"`{browser}`에서 `{domain}`은 기록된 적이 없어요."))
            continue
        parsed.append((SiteTarget(browser, domain), key))
    if len(errors) > problems_before:
        return None
    return tuple(sorted(parsed, key=lambda pair: pair[1]))


def usable_sites(sites: Any, errors: Sequence[FieldError]) -> list[tuple[SiteTarget, str]]:
    """검증에 실패한 입력에서도 다른 목표와 겹치는지 확인할 수 있는 사이트((사이트, 키) 쌍)를 꺼낸다.

    usable_keys와 같은 이유다. 오류가 난 칸(전체, 개별 항목)은 믿을 수 없어 뺀다.
    """
    failed = {error.field for error in errors}
    if not isinstance(sites, (list, tuple)) or "sites" in failed:
        return []
    pairs: list[tuple[SiteTarget, str]] = []
    for index, item in enumerate(sites):
        if f"sites[{index}]" in failed or not isinstance(item, dict) or set(item) != _SITE_FIELDS:
            continue
        browser, domain = item["browser"], item["domain"]
        if isinstance(browser, str) and isinstance(domain, str):
            pairs.append((SiteTarget(browser, domain), site_key(browser, domain)))
    return pairs


def usable_keys(
    name: Any, processes: Any, errors: Sequence[FieldError]
) -> tuple[str | None, list[tuple[str, str]]]:
    """검증에 실패한 입력에서도 다른 목표와 겹치는지 확인할 수 있는 부분(이름 키, (프로세스 이름, 키) 쌍)을 꺼낸다.

    저장소가 "형식 오류"와 "다른 목표와의 충돌"을 한 번에 알리려고 쓴다 — 이름이 형식은 맞는데 이미
    있는 이름이면, 다른 칸이 틀렸어도 그 충돌까지 같이 알려 사용자가 한 번에 고칠 수 있다. errors에
    오류가 난 칸(이름 전체, 프로세스 개별 항목)은 믿을 수 없어 뺀다.
    """
    failed = {error.field for error in errors}
    key = name_key(name) if isinstance(name, str) and "name" not in failed else None
    pairs: list[tuple[str, str]] = []
    if isinstance(processes, (list, tuple)) and "processes" not in failed:
        for index, item in enumerate(processes):
            if isinstance(item, str) and f"processes[{index}]" not in failed:
                pairs.append((item, process_key(item)))
    return key, pairs


LINK_KINDS = ("process", "site")
_LINK_MINUTES_FIELDS = frozenset({"kind", "name", "minutes"})


def link_name_key(kind: str, name: str) -> str:
    """연결 하나(종류, 이름)의 비교 키. 사이트의 이름은 저장 모양 `브라우저/도메인`이다 — 연결 줄의 체크와 하루 분이 같은 키로 연결을 찾는다."""
    if kind == "site":
        browser, _, domain = name.partition("/")
        return site_key(browser, domain)
    return process_key(name)


def _check_link_minutes(
    value: Any,
    processes: tuple[tuple[str, str], ...] | None,
    sites: tuple[tuple[SiteTarget, str], ...] | None,
    errors: list[FieldError],
) -> tuple[tuple[str, str, int], ...] | None:
    """연결의 하루 분 칸을 검사한다. 항목은 `{kind, name, minutes}`이고 name은 같은 입력에서 연결하는 프로세스 이름이나 사이트의 `브라우저/도메인`이다.

    정한 연결은 그날 그 대상의 시간이 minutes분이 되면 저절로 완료된다(goals.tasks). 연결하지 않는 대상의 분을 받으면 조용히 버리지 않고 오류로 알린다.
    연결 칸이 틀려 대상을 알 수 없으면(processes·sites가 None) 대상 확인은 건너뛴다 — 그 오류가 먼저 보인다.
    """
    if not isinstance(value, (list, tuple)):
        errors.append(FieldError("link_minutes", "type", "연결의 하루 분은 목록이어야 해요."))
        return None
    linked: set[tuple[str, str]] | None = None
    if processes is not None and sites is not None:
        linked = {("process", key) for _, key in processes} | {("site", key) for _, key in sites}
    problems_before = len(errors)
    parsed: list[tuple[str, str, int]] = []
    seen: set[tuple[str, str]] = set()
    for index, item in enumerate(value):
        field = f"link_minutes[{index}]"
        if not isinstance(item, dict) or set(item) != _LINK_MINUTES_FIELDS:
            errors.append(FieldError(field, "type", "하루 분은 `kind`·`name`·`minutes` 세 칸을 가진 객체여야 해요."))
            continue
        kind, name, minutes = item["kind"], item["name"], item["minutes"]
        if kind not in LINK_KINDS or not isinstance(name, str):
            errors.append(FieldError(field, "type", "`kind`는 `process`나 `site`, `name`은 문자열이어야 해요."))
            continue
        if not _is_plain_int(minutes):
            errors.append(FieldError(field, "type", "하루 분은 정수(분)여야 해요."))
            continue
        if not MIN_TARGET_MINUTES <= minutes <= MAX_TARGET_MINUTES:
            errors.append(FieldError(field, "range", f"하루 분은 {MIN_TARGET_MINUTES}~{MAX_TARGET_MINUTES}분이어야 해요."))
            continue
        key = (kind, link_name_key(kind, name))
        if key in seen:
            errors.append(FieldError(field, "duplicate", f"`{name}`의 하루 분이 두 번 들어 있어요."))
            continue
        seen.add(key)
        if linked is not None and key not in linked:
            errors.append(FieldError(field, "not_linked", f"`{name}`는 이 목표에 연결하지 않은 대상이에요."))
            continue
        parsed.append((kind, key[1], minutes))
    if len(errors) > problems_before:
        return None
    return tuple(sorted(parsed))


def validate_goal(
    *,
    name: Any,
    daily_target_minutes: Any,
    weekdays: Any,
    processes: Any,
    sites: Any = (),
    known_processes: Collection[str] | None = None,
    known_sites: Collection[tuple[str, str]] | None = None,
    known_browsers: Collection[str] | None = None,
    start_date: Any = None,
    end_date: Any = None,
    today: date | None = None,
    current_period: tuple[date | None, date | None] = (None, None),
    link_minutes: Any = (),
) -> GoalSpec:
    """목표 입력을 엄격하게 검증해 GoalSpec으로 돌려준다. 하나라도 어긋나면 GoalValidationError.

    모든 칸을 검사해서 오류를 한꺼번에 담는다. known_processes를 주면 연결할 프로세스가 그 목록(보통
    recorder가 기록한 이름들)에 정확히 있어야 한다 — 기록된 적 없는 이름을 연결해 달성률이 영원히 0이
    되는 일을 막는다. 이 목록을 알 수 없는 곳(단위 테스트 등)에서는 생략한다. 사이트도 같다: known_sites는
    기록된 (브라우저, 도메인) 쌍들, known_browsers는 사이트를 기록하는 브라우저 프로세스 이름들이다.
    """
    errors: list[FieldError] = []
    checked_name = _check_name(name, errors)
    minutes = _check_target_minutes(daily_target_minutes, errors)
    checked_weekdays = _check_weekdays(weekdays, errors)
    checked_processes = _check_processes(processes, known_processes, errors)
    process_keys = {process_key(item) for item in processes} if checked_processes is not None else set()
    checked_sites = _check_sites(sites, process_keys, known_sites, known_browsers, errors)
    checked_start, checked_end = check_period(start_date, end_date, errors, today=today, current=current_period)
    checked_minutes = _check_link_minutes(link_minutes, checked_processes, checked_sites, errors)
    if errors:
        raise GoalValidationError(errors)
    assert checked_name is not None and minutes is not None
    assert checked_weekdays is not None and checked_processes is not None
    assert checked_sites is not None and checked_minutes is not None
    return GoalSpec(
        name=checked_name,
        name_key=name_key(checked_name),
        daily_target_minutes=minutes,
        weekdays=checked_weekdays,
        processes=checked_processes,
        sites=checked_sites,
        start_date=checked_start,
        end_date=checked_end,
        link_minutes=checked_minutes,
    )
