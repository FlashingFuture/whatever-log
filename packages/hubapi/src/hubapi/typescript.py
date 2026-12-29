"""모양(`shapes.py`)에서 화면의 TS 선언(`apps/ui/src/api/types.ts`)을 만든다 — 화면과 hub가 응답 모양을 두 벌로 적지 않게.

설명은 클래스·별칭의 docstring과 칸 아래의 문자열에서 가져와 JSDoc으로 옮긴다(실행 중에는 칸 아래 문자열이 남지 않아 소스를 읽는다).
물려받은 칸은 TS의 `extends` 없이 펼쳐 적는다 — 생성한 선언을 사람이 고치지 않으니 짧은 것보다 한눈에 다 보이는 것이 낫다.
"""

import ast
import inspect
import json
from types import ModuleType

from hubapi import shapes
from hubapi.shape_types import fields_of, is_alias, is_list, is_literal, is_shape, is_union, members

HEADER = (
    "// 자동으로 만든 파일이다 — 고치지 말 것. 원본은 packages/hubapi/src/hubapi/shapes.py이고,\n"
    "// 고친 뒤 `uv run python -m hubapi --write`로 다시 만든다(시험이 둘이 같은지 본다).\n"
    "// hub 응답의 모양(apps/hub의 JSON). 값은 모두 초 단위, 시각은 ISO 8601 문자열이다."
)


def render(module: ModuleType = shapes, source: str | None = None) -> str:
    """모듈에 적힌 차례대로 TypedDict는 `export interface`로, 타입 별칭은 `export type`으로 옮긴 TS 소스(source는 그 모듈의 소스 — 시험용)."""
    tree = ast.parse(inspect.getsource(module) if source is None else source)
    docs = _field_docs(tree)
    parts = [HEADER]
    for index, node in enumerate(tree.body):
        if isinstance(node, ast.ClassDef) and is_shape(getattr(module, node.name, None)):
            parts.append(_interface(getattr(module, node.name), ast.get_docstring(node), docs))
        elif isinstance(node, ast.TypeAlias):
            alias = getattr(module, node.name.id)
            parts.append(_doc(_following_string(tree.body, index), "") + f"export type {node.name.id} = {_ts(alias.__value__)};")
    return "\n\n".join(parts) + "\n"


def _interface(shape: type, doc: str | None, docs: dict[str, dict[str, str]]) -> str:
    lines = [f"export interface {shape.__name__} {{"]
    for field in fields_of(shape):
        lines.append(_doc(_field_doc(shape, field.name, docs), "  ") + f"  {field.name}{'' if field.required else '?'}: {_ts(field.annotation)};")
    lines.append("}")
    return _doc(doc, "") + "\n".join(lines)


def _field_doc(shape: type, name: str, docs: dict[str, dict[str, str]]) -> str | None:
    """칸의 설명: 그 클래스에 없으면 물려준 클래스에서 찾는다."""
    if name in docs.get(shape.__name__, {}):
        return docs[shape.__name__][name]
    for base in getattr(shape, "__orig_bases__", ()):
        if is_shape(base):
            found = _field_doc(base, name, docs)
            if found:
                return found
    return None


def _field_docs(tree: ast.Module) -> dict[str, dict[str, str]]:
    """{클래스 이름: {칸 이름: 칸 아래 문자열}}."""
    found: dict[str, dict[str, str]] = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for index, item in enumerate(node.body):
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    text = _following_string(node.body, index)
                    if text:
                        found.setdefault(node.name, {})[item.target.id] = text
    return found


def _following_string(body: list[ast.stmt], index: int) -> str | None:
    if index + 1 < len(body):
        after = body[index + 1]
        if isinstance(after, ast.Expr) and isinstance(after.value, ast.Constant) and isinstance(after.value.value, str):
            return inspect.cleandoc(after.value.value)
    return None


def _doc(text: str | None, indent: str) -> str:
    if not text:
        return ""
    lines = text.splitlines()
    if len(lines) == 1:
        return f"{indent}/** {lines[0]} */\n"
    body = "\n".join(f"{indent} * {line}".rstrip() for line in lines)
    return f"{indent}/**\n{body}\n{indent} */\n"


def _ts(annotation: object) -> str:
    """타입 표기 하나를 TS 타입으로."""
    if is_alias(annotation) or is_shape(annotation):
        return annotation.__name__
    if is_union(annotation):
        rendered: list[str] = []
        for member in members(annotation):
            text = _ts(member)
            if text not in rendered:  # int | float는 둘 다 number다
                rendered.append(text)
        return " | ".join(rendered)
    if is_literal(annotation):
        return " | ".join(json.dumps(value, ensure_ascii=False) for value in members(annotation))
    if is_list(annotation):
        (item,) = members(annotation)
        text = _ts(item)
        return f"({text})[]" if " | " in text else f"{text}[]"
    scalars = {str: "string", int: "number", float: "number", bool: "boolean", type(None): "null"}
    if annotation in scalars:
        return scalars[annotation]
    raise TypeError(f"TS로 옮길 수 없는 타입: {annotation!r}")
