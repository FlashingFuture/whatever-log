"""사용자에게 보이는 문장의 말투를 검사한다(docs/architecture.md "API 에러 형식" — 해요체, 영어 사유를 화면에 내지 않는다).

화면(apps/ui)과, 화면이 그대로 보이는 사유를 만드는 곳(hub, 목표·동기화·보고서 패키지, cloud, 서버)의 문자열에 합니다체 끝맺음
("…습니다", "…입니까?")이 없는지 본다. 로그(`logger.info(...)` 등)·주석·docstring·console 줄은 사용자에게 보이지 않아 보지 않는다.
개발용 명령줄(cloud의 `__main__`)도 화면에 나오지 않아 뺀다.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PYTHON_SOURCES = (
    "apps/hub/src",
    "packages/goals/src",
    "packages/goalsync/src",
    "packages/reports/src",
    "packages/cloud/src",
)
PYTHON_EXCLUDED = ("packages/cloud/src/cloud/__main__.py",)
TS_SOURCES = ("apps/ui/src", "apps/server/src")

FORMAL = re.compile(r"[가-힣](니다|니까\?)")
HANGUL = re.compile(r"[가-힣]")
LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical"}
# TS 소스의 주석과 문자열 리터럴(템플릿은 여러 줄일 수 있다). 앞에서부터 차례로 찾아, 주석 안의 따옴표를 문자열로 오해하지 않는다.
TS_TOKEN = re.compile(
    r"(?P<comment>//[^\n]*|/\*.*?\*/)"
    r"|(?P<string>\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)",
    re.S,
)
CONSOLE_CALL = re.compile(r"\bconsole\.\w+\s*\(")


def _python_files():
    for folder in PYTHON_SOURCES:
        for path in sorted((ROOT / folder).rglob("*.py")):
            if path.relative_to(ROOT).as_posix() not in PYTHON_EXCLUDED:
                yield path


def _shown_strings(tree: ast.AST):
    """docstring과 로그 호출 인자를 뺀 문자열 상수들(f-string은 글자 부분을 이어 붙인다)."""
    hidden = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                hidden.add(id(first.value))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOG_METHODS:
            hidden.update(id(inner) for inner in ast.walk(node))
    for node in ast.walk(tree):
        if id(node) in hidden:
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.lineno, node.value
        elif isinstance(node, ast.JoinedStr):
            yield node.lineno, "".join(v.value for v in node.values if isinstance(v, ast.Constant))


def test_python_messages_use_the_polite_informal_style() -> None:
    found = []
    for path in _python_files():
        for line, text in _shown_strings(ast.parse(path.read_text(encoding="utf-8"))):
            if FORMAL.search(text):
                found.append(f"{path.relative_to(ROOT).as_posix()}:{line}: {text}")
    assert found == [], "합니다체 대신 해요체로 써 주세요:\n" + "\n".join(found)


def _ts_strings(source: str):
    """주석과 console 호출(여러 줄이어도 괄호가 닫힐 때까지)을 뺀 문자열 리터럴들: (시작 위치, 글자)."""
    strings = [(m.start(), m.end(), m.group("string")) for m in TS_TOKEN.finditer(source) if m.group("string")]
    skipped = {(m.start(), m.end()) for m in TS_TOKEN.finditer(source) if m.group("comment")}
    for call in CONSOLE_CALL.finditer(source):
        depth, index = 1, call.end()
        while depth and index < len(source):
            token = next(((a, b) for a, b, _ in strings if a == index), None) or next(
                ((a, b) for a, b in skipped if a == index), None
            )
            if token:
                index = token[1]
                continue
            depth += {"(": 1, ")": -1}.get(source[index], 0)
            index += 1
        skipped.add((call.start(), index))
    for start, end, text in strings:
        if not any(a <= start and end <= b for a, b in skipped):
            yield start, text


def test_ts_messages_use_the_polite_informal_style() -> None:
    found = []
    for folder in TS_SOURCES:
        for path in sorted((ROOT / folder).rglob("*.ts")):
            source = path.read_text(encoding="utf-8")
            for start, text in _ts_strings(source):
                if FORMAL.search(text):
                    line = source.count("\n", 0, start) + 1
                    found.append(f"{path.relative_to(ROOT).as_posix()}:{line}: {text}")
    assert found == [], "합니다체 대신 해요체로 써 주세요:\n" + "\n".join(found)


def test_ts_string_reading_handles_multiline_templates_and_calls() -> None:
    """위 검사의 문자열 찾기: 여러 줄 템플릿은 하나의 문자열이고, 여러 줄로 나눈 console 호출 안은 보지 않는다."""
    source = (
        "const a = `\n작업을 마쳤습니다.\n`;\n"
        "console.error(\n  \"교환에 실패했습니다.\",\n  f(\")\"),\n);\n"
        "// \"주석 안입니다.\"\n"
        "const b = \"보여요.\";\n"
    )
    texts = [text for _, text in _ts_strings(source)]
    assert texts == ["`\n작업을 마쳤습니다.\n`", '"보여요."']


def _module_strings(tree: ast.AST) -> dict[str, str]:
    """모듈 맨 위의 `이름 = "문장"` 상수들 — 에러 응답에 상수로 넘기는 문장도 검사하려고."""
    found = {}
    for node in getattr(tree, "body", []):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            found[node.targets[0].id] = node.value.value
    return found


def test_hub_error_answers_are_korean_sentences() -> None:
    """hub의 에러 응답 문장은 화면에 그대로 나온다 — "not found" 같은 영어 사유를 보내지 않는다."""
    found = []
    trees = {path: ast.parse(path.read_text(encoding="utf-8")) for path in sorted((ROOT / "apps/hub/src").rglob("*.py"))}
    constants = {name: text for tree in trees.values() for name, text in _module_strings(tree).items()}
    for path, tree in trees.items():
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            args = node.args
            message = None
            if node.func.attr == "_send_error" and len(args) >= 3:
                message = args[2]
            elif node.func.attr == "_not_found" and args:
                message = args[0]
            if isinstance(message, ast.Constant) and isinstance(message.value, str):
                text = message.value
            elif isinstance(message, ast.Name) and message.id in constants:
                text = constants[message.id]  # http_base의 GOAL_NOT_FOUND처럼 여러 경로가 같이 쓰는 문장
            else:
                continue
            if not HANGUL.search(text):
                found.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}: {text}")
    assert found == []
