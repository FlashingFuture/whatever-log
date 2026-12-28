"""실제 JSON 값이 모양(`shapes.py`)과 맞는지 본다 — hub의 시험이 보낸 응답마다 불러, 모양 원본과 hub의 코드가 어긋나면 잡는다.

모양에 없는 칸도 잘못으로 본다: 화면의 TS 선언이 이 모양에서 만들어지므로, 적지 않은 칸은 화면이 모르는 칸이다.
"""

from hubapi.shape_types import fields_of, is_alias, is_list, is_literal, is_shape, is_union, members


def problems(shape: object, value: object, where: str = "$") -> list[str]:
    """`value`가 `shape`와 어긋나는 곳들("$.goals[0].name: 문자열이어야 하는데 None" 같은 문장). 맞으면 빈 목록."""
    if is_alias(shape):
        return problems(shape.__value__, value, where)
    if is_union(shape):
        for member in members(shape):
            if not problems(member, value, where):
                return []
        return [f"{where}: {_describe(shape)} 중 하나여야 하는데 {value!r}"]
    if is_literal(shape):
        return [] if value in members(shape) else [f"{where}: {_describe(shape)} 중 하나여야 하는데 {value!r}"]
    if is_list(shape):
        if not isinstance(value, list):
            return [f"{where}: 목록이어야 하는데 {value!r}"]
        (item,) = members(shape)
        return [problem for index, entry in enumerate(value) for problem in problems(item, entry, f"{where}[{index}]")]
    if is_shape(shape):
        return _shape_problems(shape, value, where)
    return _scalar_problems(shape, value, where)


def _shape_problems(shape: type, value: object, where: str) -> list[str]:
    if not isinstance(value, dict):
        return [f"{where}: {shape.__name__}(객체)이어야 하는데 {value!r}"]
    fields = {field.name: field for field in fields_of(shape)}
    found = [f"{where}.{name}: {shape.__name__}에 없는 칸" for name in value if name not in fields]
    for name, field in fields.items():
        if name in value:
            found += problems(field.annotation, value[name], f"{where}.{name}")
        elif field.required:
            found.append(f"{where}.{name}: 빠졌다({shape.__name__})")
    return found


def _scalar_problems(shape: object, value: object, where: str) -> list[str]:
    if shape is type(None):
        ok = value is None
    elif shape is bool:
        ok = isinstance(value, bool)
    elif shape is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif shape is float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif shape is str:
        ok = isinstance(value, str)
    else:
        raise TypeError(f"모양에 쓸 수 없는 타입: {shape!r}")
    return [] if ok else [f"{where}: {_describe(shape)}이어야 하는데 {value!r}"]


def _describe(shape: object) -> str:
    if is_literal(shape):
        return " | ".join(repr(value) for value in members(shape))
    if is_union(shape):
        return " | ".join(_describe(member) for member in members(shape))
    return {type(None): "null", bool: "참·거짓", int: "정수", float: "숫자", str: "문자열"}.get(shape, getattr(shape, "__name__", repr(shape)))
