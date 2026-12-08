"""문장 은행: 하루 보고서의 문장과 틀을 담은 파일(`templates/<locale>.json`)을 읽고, 쓰기 전에 규칙을 지키는지 검사한다.

파일은 패키지 소스 안에 있어 릴리스 번들에 함께 들어간다(번들은 `packages/<패키지>/src`만 담는다). 서버에서 내려받지 않는다.
규칙(요소마다 쓸 수 있는 슬롯, 기본 문장, 느낌표, 길이)은 이 모듈이 원본이고, 파일이 어기면 불러오지 않는다 — 잘못된 문장이 사용자 알림에
나가기 전에 시험에서 멈추게 하려는 것이다. 규칙의 이유는 docs/versions/1.0.0-beta.4.md "문장 은행".
"""

import json
import re
import string
from dataclasses import dataclass
from functools import cache
from importlib import resources
from types import MappingProxyType
from typing import Any, Mapping

# 메인 문장의 단계(tier)와 보조 문장의 종류. 단계를 정하는 규칙은 summary.tiers.
MAIN_ELEMENTS = ("off_day", "none", "low", "partial", "close", "achieved", "exceeded")
SUB_ELEMENTS = ("streak", "top_target")

# 요소마다 쓸 수 있는 슬롯: 그 요소가 쓰일 때 값이 늘 뜻이 있는 것만.
ALLOWED_SLOTS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "off_day": frozenset(),  # 목표량이 0이고 수행 시간도 0일 수 있다(숫자는 틀이 보인다)
        "none": frozenset({"target"}),  # 수행 시간이 0이다
        "low": frozenset({"minutes", "target", "remain"}),  # 내림한 %가 0%일 수 있다
        "partial": frozenset({"minutes", "target", "rate", "remain"}),
        "close": frozenset({"minutes", "target", "rate", "remain"}),
        "achieved": frozenset({"minutes", "target", "rate"}),  # 딱 100%면 넘친 시간이 0분이다
        "exceeded": frozenset({"minutes", "target", "rate", "over"}),
        "streak": frozenset({"streak"}),
        "top_target": frozenset({"top_target", "top_minutes"}),
    }
)
REQUIRED_SLOTS: Mapping[str, frozenset[str]] = MappingProxyType(
    {"streak": frozenset({"streak"}), "top_target": frozenset({"top_target", "top_minutes"})}
)
# 느낌표는 축하하는 자리에만(연속 문장은 달성한 날에만 붙는다)
EXCLAMATION_ELEMENTS = frozenset({"achieved", "exceeded", "streak"})
# 연속 문장은 이 PC 값으로 세므로 문장에 그 기준을 밝힌다
STREAK_MARK = "이 PC"

# 틀(layouts)마다 쓸 수 있는 슬롯
LAYOUT_SLOTS: Mapping[str, Mapping[str, frozenset[str]]] = MappingProxyType(
    {
        "notice": MappingProxyType(
            {
                "title": frozenset({"goal", "rate"}),
                "title_off_day": frozenset({"goal", "minutes"}),
                "numbers": frozenset({"minutes", "target"}),
                "numbers_off_day": frozenset({"minutes"}),
            }
        ),
        "app": MappingProxyType(
            {
                "heading": frozenset(),
                "numbers": frozenset({"minutes", "device", "target", "rate"}),
                "numbers_off_day": frozenset({"minutes", "device"}),
                "note_local": frozenset(),
                "note_incomplete": frozenset(),
            }
        ),
    }
)

# 길이 검사에 쓰는 가장 긴 값: 시간은 하루 안의 가장 긴 표기, 이름은 흔한 긴 실행 파일 이름 길이
LONGEST_VALUES: Mapping[str, str] = MappingProxyType(
    {
        "minutes": "10시간 59분",
        "target": "10시간 59분",
        "remain": "10시간 59분",
        "over": "10시간 59분",
        "rate": "999",
        "streak": "100",
        "top_target": "steamwebhelper.exe",
        "top_minutes": "10시간 59분",
    }
)

_ID = re.compile(r"(main|sub)\.([a-z_]+)\.(\d{2})")
_THRESHOLD_NAMES = ("partial", "close", "achieved", "exceeded")


class BankError(ValueError):
    """문장 은행 파일이 규칙을 어겼다. 메시지에 어느 문장인지(id)를 담는다."""


@dataclass(frozen=True)
class Template:
    """문장 하나. `slots`는 문장에 쓰인 `{이름}`들이다."""

    id: str
    text: str
    slots: frozenset[str]


@dataclass(frozen=True)
class Thresholds:
    """단계 경계(%). 비율이 이 값 **이상**이면 그 단계다."""

    partial: int
    close: int
    achieved: int
    exceeded: int


@dataclass(frozen=True)
class Bank:
    """검사를 통과한 문장 은행. `main`·`sub`는 요소 이름 → 문장들(첫째가 슬롯 없는 기본 문장)."""

    version: int
    locale: str
    thresholds: Thresholds
    streaks: tuple[int, ...]
    max_len: Mapping[str, int]
    layouts: Mapping[str, Mapping[str, str]]
    main: Mapping[str, tuple[Template, ...]]
    sub: Mapping[str, tuple[Template, ...]]


def slots_of(text: str) -> frozenset[str]:
    """문장에 쓰인 슬롯 이름들. `{`·`}`의 짝이 안 맞거나 `{0}`·`{a.b}`처럼 이름이 아닌 자리는 BankError."""
    names: set[str] = set()
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError as error:
        raise BankError(f"중괄호가 맞지 않다: {text!r}") from error
    for _, name, spec, conversion in parsed:
        if name is None:
            continue
        if not name.isidentifier() or spec or conversion:
            raise BankError(f"슬롯은 {{이름}} 꼴만 쓴다: {text!r}")
        names.add(name)
    return frozenset(names)


@cache
def load_bank(locale: str = "ko") -> Bank:
    """패키지에 들어 있는 문장 은행을 읽어 검사한다(한 번 읽으면 기억한다). 파일이 없거나 규칙을 어기면 예외."""
    if not re.fullmatch(r"[a-z]{2}", locale):
        raise BankError(f"모르는 locale: {locale!r}")
    raw = resources.files("summary").joinpath("templates", f"{locale}.json").read_text(encoding="utf-8")
    return parse_bank(json.loads(raw))


def parse_bank(data: Any) -> Bank:
    """읽은 JSON을 검사해 Bank로 만든다. 규칙을 어긴 곳이 하나라도 있으면 BankError(시험이 파일을 고치기 전에 멈추게)."""
    if not isinstance(data, dict):
        raise BankError("최상위는 객체여야 한다")
    if data.get("version") != 1:
        raise BankError(f"모르는 version: {data.get('version')!r}")
    locale = data.get("locale")
    if not isinstance(locale, str) or not locale:
        raise BankError("locale이 없다")
    thresholds = _parse_thresholds(data.get("thresholds"))
    streaks = _parse_streaks(data.get("streaks"))
    max_len = _parse_max_len(data.get("maxLen"))
    layouts = _parse_layouts(data.get("layouts"))
    seen_ids: set[str] = set()
    main = _parse_group(data.get("main"), "main", MAIN_ELEMENTS, max_len["main"], seen_ids)
    sub = _parse_group(data.get("sub"), "sub", SUB_ELEMENTS, max_len["sub"], seen_ids)
    return Bank(
        version=1,
        locale=locale,
        thresholds=thresholds,
        streaks=streaks,
        max_len=MappingProxyType(max_len),
        layouts=MappingProxyType(layouts),
        main=MappingProxyType(main),
        sub=MappingProxyType(sub),
    )


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_thresholds(value: Any) -> Thresholds:
    if not isinstance(value, dict) or set(value) != set(_THRESHOLD_NAMES):
        raise BankError(f"thresholds는 {', '.join(_THRESHOLD_NAMES)}만 담는다")
    numbers = [value[name] for name in _THRESHOLD_NAMES]
    if not all(_is_int(n) for n in numbers) or not 0 < numbers[0] < numbers[1] < numbers[2] < numbers[3]:
        raise BankError(f"thresholds는 0보다 크고 차례로 커지는 정수여야 한다: {numbers}")
    return Thresholds(*numbers)


def _parse_streaks(value: Any) -> tuple[int, ...]:
    if not isinstance(value, list) or not value or not all(_is_int(n) and n > 1 for n in value):
        raise BankError("streaks는 2 이상의 정수 목록이어야 한다")
    if value != sorted(set(value)):
        raise BankError(f"streaks는 겹치지 않고 커지는 순서여야 한다: {value}")
    return tuple(value)


def _parse_max_len(value: Any) -> dict[str, int]:
    if not isinstance(value, dict) or set(value) != {"main", "sub"} or not all(_is_int(n) and n > 0 for n in value.values()):
        raise BankError("maxLen은 main·sub의 양의 정수다")
    return dict(value)


def _parse_layouts(value: Any) -> dict[str, Mapping[str, str]]:
    if not isinstance(value, dict) or set(value) != set(LAYOUT_SLOTS):
        raise BankError(f"layouts는 {', '.join(LAYOUT_SLOTS)}를 담는다")
    layouts: dict[str, Mapping[str, str]] = {}
    for channel, allowed in LAYOUT_SLOTS.items():
        entries = value[channel]
        if not isinstance(entries, dict) or set(entries) != set(allowed):
            raise BankError(f"layouts.{channel}는 {', '.join(allowed)}를 담는다")
        for key, text in entries.items():
            if not isinstance(text, str) or not text.strip():
                raise BankError(f"layouts.{channel}.{key}가 비었다")
            extra = slots_of(text) - allowed[key]
            if extra:
                raise BankError(f"layouts.{channel}.{key}에 쓸 수 없는 슬롯 {sorted(extra)}")
        layouts[channel] = MappingProxyType(dict(entries))
    return layouts


def _parse_group(
    value: Any, group: str, names: tuple[str, ...], max_len: int, seen_ids: set[str]
) -> dict[str, tuple[Template, ...]]:
    if not isinstance(value, dict) or set(value) != set(names):
        raise BankError(f"{group}는 {', '.join(names)}를 담는다")
    parsed: dict[str, tuple[Template, ...]] = {}
    for name in names:
        entries = value[name]
        if not isinstance(entries, list) or not entries:
            raise BankError(f"{group}.{name}에 문장이 없다")
        templates = tuple(_parse_template(entry, group, name, index, max_len) for index, entry in enumerate(entries))
        for template in templates:
            if template.id in seen_ids:
                raise BankError(f"id가 겹친다: {template.id}")
            seen_ids.add(template.id)
        texts = [template.text for template in templates]
        if len(set(texts)) != len(texts):
            raise BankError(f"{group}.{name}에 같은 문장이 있다")
        parsed[name] = templates
    return parsed


def _parse_template(entry: Any, group: str, name: str, index: int, max_len: int) -> Template:
    if not isinstance(entry, dict) or set(entry) != {"id", "text"}:
        raise BankError(f"{group}.{name}[{index}]는 id·text만 담는다")
    template_id, text = entry["id"], entry["text"]
    match = _ID.fullmatch(template_id) if isinstance(template_id, str) else None
    if match is None or match.group(1) != group or match.group(2) != name:
        raise BankError(f"id는 {group}.{name}.<두 자리>여야 한다: {template_id!r}")
    if not isinstance(text, str) or not text.strip() or text != text.strip():
        raise BankError(f"{template_id}: 문장이 비었거나 앞뒤에 공백이 있다")
    slots = slots_of(text)
    if index == 0 and (match.group(3) != "00" or (group == "main" and slots)):
        raise BankError(f"{group}.{name}의 첫 문장은 .00 기본 문장이다(메인은 슬롯 없이): {template_id}")
    extra = slots - ALLOWED_SLOTS[name]
    if extra:
        raise BankError(f"{template_id}: {name}에 쓸 수 없는 슬롯 {sorted(extra)}")
    missing = REQUIRED_SLOTS.get(name, frozenset()) - slots
    if missing:
        raise BankError(f"{template_id}: 반드시 쓸 슬롯이 빠졌다 {sorted(missing)}")
    if "!" in text and name not in EXCLAMATION_ELEMENTS:
        raise BankError(f"{template_id}: 느낌표는 {', '.join(sorted(EXCLAMATION_ELEMENTS))}에만 쓴다")
    if name == "streak" and STREAK_MARK not in text:
        raise BankError(f"{template_id}: 연속 문장은 '{STREAK_MARK}' 기준을 밝힌다")
    longest = len(text.format_map(LONGEST_VALUES))
    if longest > max_len:
        raise BankError(f"{template_id}: 가장 긴 값으로 채우면 {longest}자(최대 {max_len})")
    return Template(id=template_id, text=text, slots=slots)
