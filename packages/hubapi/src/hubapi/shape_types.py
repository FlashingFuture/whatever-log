"""모양(`shapes.py`의 타입 표기)을 읽는 공통 부분 — 검사기(`conformance`)와 TS 생성기(`typescript`)가 같은 규칙으로 읽게 한 곳에 둔다."""

import types
import typing
from dataclasses import dataclass
from typing import Literal, TypeAliasType, Union, get_args, get_origin, is_typeddict


@dataclass(frozen=True)
class Field:
    """TypedDict의 칸 하나: 이름, 타입, 꼭 있어야 하는지(`NotRequired`면 False)."""

    name: str
    annotation: object
    required: bool


def fields_of(shape: type) -> list[Field]:
    """TypedDict의 칸들(물려받은 칸 먼저, 적은 순서대로)."""
    hints = typing.get_type_hints(shape)
    return [Field(name, annotation, name in shape.__required_keys__) for name, annotation in hints.items()]


def is_union(annotation: object) -> bool:
    return get_origin(annotation) in (Union, types.UnionType)


def is_literal(annotation: object) -> bool:
    return get_origin(annotation) is Literal


def is_list(annotation: object) -> bool:
    return get_origin(annotation) is list


def is_alias(annotation: object) -> bool:
    return isinstance(annotation, TypeAliasType)


def is_shape(annotation: object) -> bool:
    return is_typeddict(annotation)


def members(annotation: object) -> tuple[object, ...]:
    """합집합·Literal·list의 안쪽."""
    return get_args(annotation)
