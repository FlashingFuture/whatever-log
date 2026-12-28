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
TS_STRING = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`")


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


def test_ts_messages_use_the_polite_informal_style() -> None:
    found = []
    for folder in TS_SOURCES:
        for path in sorted((ROOT / folder).rglob("*.ts")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                stripped = line.strip()
                if stripped.startswith(("//", "*", "/*")) or "console." in line:
                    continue
                code = line.split(" // ", 1)[0]
                if any(FORMAL.search(literal) for literal in TS_STRING.findall(code)):
                    found.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {stripped}")
    assert found == [], "합니다체 대신 해요체로 써 주세요:\n" + "\n".join(found)


def test_hub_error_answers_are_korean_sentences() -> None:
    """hub의 에러 응답 문장은 화면에 그대로 나온다 — "not found" 같은 영어 사유를 보내지 않는다."""
    found = []
    for path in sorted((ROOT / "apps/hub/src").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            args = node.args
            message = None
            if node.func.attr == "_send_error" and len(args) >= 3:
                message = args[2]
            elif node.func.attr == "_not_found" and args:
                message = args[0]
            if isinstance(message, ast.Constant) and isinstance(message.value, str) and not HANGUL.search(message.value):
                found.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}: {message.value}")
    assert found == []
