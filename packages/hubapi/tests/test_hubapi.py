from pathlib import Path
from types import ModuleType
from typing import Literal, NotRequired, TypedDict

from hubapi import shapes
from hubapi.__main__ import TYPES_TS
from hubapi.conformance import problems
from hubapi.typescript import render

ROOT = Path(__file__).resolve().parents[3]


def test_the_ui_declarations_are_generated_from_the_shapes() -> None:
    """화면의 TS 선언은 손으로 고치지 않는다 — 모양을 고친 뒤 `uv run python -m hubapi --write`로 다시 만든다."""
    assert TYPES_TS == ROOT / "apps" / "ui" / "src" / "api" / "types.ts"
    assert TYPES_TS.read_text(encoding="utf-8") == render(), (
        "apps/ui/src/api/types.ts가 packages/hubapi의 모양과 다르다 — `uv run python -m hubapi --write`로 다시 만들어 주세요."
    )


class _Inner(TypedDict):
    name: str


class _Sample(TypedDict):
    """보기."""

    count: int
    """개수."""
    ratio: float
    kind: Literal["a", "b"]
    note: str | None
    items: list[_Inner]
    either: list[int | str]
    later: NotRequired[bool]


def test_conforming_values_have_no_problems() -> None:
    value = {"count": 1, "ratio": 1, "kind": "a", "note": None, "items": [{"name": "x"}], "either": [1, "2"]}
    assert problems(_Sample, value) == []
    assert problems(_Sample, {**value, "later": True}) == []


def test_each_kind_of_mismatch_is_reported_with_where_it_is() -> None:
    value = {"count": True, "ratio": "1", "kind": "c", "note": 3, "items": [{}], "either": [None], "extra": 1}
    found = problems(_Sample, value)
    assert "$.extra: _Sample에 없는 칸" in found
    assert "$.count: 정수이어야 하는데 True" in found  # 참·거짓은 정수가 아니다
    assert "$.ratio: 숫자이어야 하는데 '1'" in found
    assert any(line.startswith("$.kind:") for line in found)
    assert any(line.startswith("$.note:") for line in found)
    assert "$.items[0].name: 빠졌다(_Inner)" in found
    assert any(line.startswith("$.either[0]:") for line in found)
    assert problems(_Sample, []) == ["$: _Sample(객체)이어야 하는데 []"]


def test_typescript_follows_the_shape_notation() -> None:
    module = ModuleType("sample")
    module.__dict__.update({"_Inner": _Inner, "_Sample": _Sample})
    source = Path(__file__).read_text(encoding="utf-8")
    # 이 시험 파일에서 두 클래스만 담은 부분을 그 모듈의 소스로 준다
    text = render(module, source[source.index("class _Inner(TypedDict):") : source.index("def test_conforming_values")])
    assert "/** 보기. */\nexport interface _Sample {" in text
    assert "  /** 개수. */\n  count: number;" in text
    assert "  ratio: number;" in text
    assert '  kind: "a" | "b";' in text
    assert "  note: string | null;" in text
    assert "  items: _Inner[];" in text
    assert "  either: (number | string)[];" in text
    assert "  later?: boolean;" in text


def test_every_shape_can_be_written_as_typescript() -> None:
    text = render(shapes)
    for name in ("Goal", "AccountSnapshot", "DeleteAccountResult", "ApiErrorBody", "ExternalLink", "WelcomeOutcome"):
        assert f"export interface {name} " in text or f"export type {name} " in text
