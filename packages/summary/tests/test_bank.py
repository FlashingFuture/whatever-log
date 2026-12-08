"""문장 은행: 실제 파일(ko.json)이 규칙을 지키는지, 그리고 규칙을 어긴 파일은 불러오지 않는지."""

import copy
import json
from importlib import resources

import pytest

from summary.bank import (
    ALLOWED_SLOTS,
    MAIN_ELEMENTS,
    SUB_ELEMENTS,
    BankError,
    load_bank,
    parse_bank,
    slots_of,
)


@pytest.fixture
def raw() -> dict:
    """패키지에 든 실제 파일(고쳐 보는 시험은 복사본을 고친다)."""
    return json.loads(resources.files("summary").joinpath("templates", "ko.json").read_text(encoding="utf-8"))


def test_the_shipped_bank_loads_and_has_a_default_and_thirty_sentences_per_element() -> None:
    bank = load_bank("ko")

    for name in MAIN_ELEMENTS:
        assert len(bank.main[name]) >= 31, name
        assert bank.main[name][0].id == f"main.{name}.00" and bank.main[name][0].slots == frozenset()
    for name in SUB_ELEMENTS:
        assert len(bank.sub[name]) >= 31, name
    assert (bank.thresholds.partial, bank.thresholds.close, bank.thresholds.achieved, bank.thresholds.exceeded) == (40, 80, 100, 120)
    assert bank.streaks == (3, 7, 14, 30, 100)


def test_every_sentence_uses_only_the_slots_its_element_allows() -> None:
    bank = load_bank("ko")
    for group in (bank.main, bank.sub):
        for name, templates in group.items():
            for template in templates:
                assert template.slots <= ALLOWED_SLOTS[name], template.id


def test_slots_are_read_from_braces() -> None:
    assert slots_of("어제는 {minutes}, 목표의 {rate}%") == {"minutes", "rate"}
    for bad in ("{", "}", "{0}", "{a.b}", "{rate!r}", "{rate:>3}"):
        with pytest.raises(BankError):
            slots_of(bad)


def test_an_unknown_locale_is_refused() -> None:
    with pytest.raises(BankError):
        load_bank("../ko")


def _set_text(raw: dict, group: str, name: str, index: int, text: str) -> dict:
    changed = copy.deepcopy(raw)
    changed[group][name][index]["text"] = text
    return changed


@pytest.mark.parametrize(
    ("group", "name", "index", "text"),
    [
        ("main", "low", 1, "어제는 {rate}%."),  # low에는 % 금지(0%가 될 수 있다)
        ("main", "none", 1, "어제는 {minutes}."),  # 기록 없는 날에 시간 금지
        ("main", "achieved", 1, "{over} 더 했어요!"),  # 딱 100%면 0분
        ("main", "off_day", 1, "어제는 {minutes}."),  # 목표 없는 날은 슬롯 없음
        ("main", "low", 1, "어제는 {goal}."),  # 목표 이름은 틀에서만
        ("main", "partial", 1, "어제는 {rate}%!"),  # 느낌표는 축하할 때만
        ("main", "close", 0, "{remain} 남았어요."),  # 기본 문장은 슬롯 없음
        ("sub", "streak", 1, "{streak}일 연속이에요."),  # 이 PC 기준을 밝힌다
        ("sub", "streak", 1, "이 PC 기록으로 연속 달성 중이에요."),  # {streak} 필수
        ("sub", "top_target", 1, "가장 오래 한 건 {top_target}이었어요."),  # {top_minutes} 필수
        ("main", "low", 1, "어제는 {minutes} 했어요. " + "가" * 40),  # 너무 길다
        ("main", "low", 1, " 앞에 공백"),
        ("main", "low", 1, ""),
    ],
)
def test_a_sentence_breaking_a_rule_is_refused(raw, group, name, index, text) -> None:
    with pytest.raises(BankError):
        parse_bank(_set_text(raw, group, name, index, text))


def test_duplicate_ids_and_texts_are_refused(raw) -> None:
    same_id = copy.deepcopy(raw)
    same_id["main"]["low"][2]["id"] = same_id["main"]["low"][1]["id"]
    with pytest.raises(BankError):
        parse_bank(same_id)
    with pytest.raises(BankError):
        parse_bank(_set_text(raw, "main", "low", 2, raw["main"]["low"][1]["text"]))


@pytest.mark.parametrize("bad_id", ["main.low.1", "main.partial.05", "sub.low.05", "x"])
def test_ids_must_name_their_own_element(raw, bad_id) -> None:
    changed = copy.deepcopy(raw)
    changed["main"]["low"][5]["id"] = bad_id
    with pytest.raises(BankError):
        parse_bank(changed)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["main"].pop("close"),
        lambda d: d["sub"].pop("streak"),
        lambda d: d["main"].__setitem__("low", []),
        lambda d: d["main"]["low"].pop(0),  # 기본 문장이 첫째가 아니다
        lambda d: d["main"]["low"][1].__setitem__("extra", 1),
        lambda d: d.__setitem__("version", 2),
        lambda d: d["thresholds"].__setitem__("close", 30),  # 차례로 커지지 않는다
        lambda d: d["thresholds"].__setitem__("close", True),
        lambda d: d.__setitem__("streaks", [7, 3]),
        lambda d: d.__setitem__("streaks", [1, 3]),
        lambda d: d["maxLen"].__setitem__("main", 0),
        lambda d: d["layouts"]["notice"].__setitem__("title", "'{goal}' {streak}"),  # 틀에 쓸 수 없는 슬롯
        lambda d: d["layouts"]["app"].pop("note_local"),
    ],
)
def test_a_malformed_file_is_refused(raw, mutate) -> None:
    changed = copy.deepcopy(raw)
    mutate(changed)
    with pytest.raises(BankError):
        parse_bank(changed)
