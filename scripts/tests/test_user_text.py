"""사용자에게 보이는 문장의 말투를 검사한다(docs/architecture.md "API 에러 형식" — 해요체, 영어 사유를 화면에 내지 않는다).

화면(apps/ui)과, 화면이 그대로 보이는 사유를 만드는 곳(hub, 목표·동기화·보고서 패키지, cloud, 서버), 창(desktop)·알림(notifier)·설치 명령
(launcher)의 문자열에 합니다체 끝맺음("…습니다", "…입니까?", "…하십시오")이 없는지 본다. 로그(`logger.info(...)` 등)·주석·docstring·console
호출은 사용자에게 보이지 않아 보지 않는다. 개발용 명령줄(cloud의 `__main__`)도 화면에 나오지 않아 뺀다.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PYTHON_SOURCES = (
    "apps/hub/src",
    "apps/desktop/src",  # 창 안의 실패 안내
    "apps/notifier/src",  # 알림 문장
    "apps/launcher/src",  # 사용자가 실행하는 설치·제거 명령(whatever-log install 등)의 진행 문장
    "packages/goals/src",
    "packages/goalsync/src",
    "packages/reports/src",
    "packages/cloud/src",
)
PYTHON_EXCLUDED = ("packages/cloud/src/cloud/__main__.py",)
TS_SOURCES = ("apps/ui/src", "apps/server/src")

FORMAL = re.compile(r"[가-힣](니다|니까\?|십시오)")
HANGUL = re.compile(r"[가-힣]")
LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical"}
TS_WORD = re.compile(r"[A-Za-z_$][\w$]*")
TS_CONSOLE_CALL = re.compile(r"console\s*\.\s*\w+\s*\(")
# 이 낱말 뒤의 `/`는 나눗셈이 아니라 정규식 리터럴의 시작이다(`return /a/.test(x)`).
TS_REGEX_AFTER_WORDS = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "yield", "await"}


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


def _quoted_end(source: str, start: int) -> int:
    """`'…'`·`"…"` 문자열이 끝난 바로 뒤 위치(줄이 바뀌면 거기서 끝난 것으로 본다)."""
    quote, index = source[start], start + 1
    while index < len(source) and source[index] not in (quote, "\n"):
        index += 2 if source[index] == "\\" else 1
    return min(index + 1, len(source))


def _regex_end(source: str, start: int) -> int:
    """정규식 리터럴이 끝난 바로 뒤 위치(`[…]` 안의 `/`는 끝이 아니다). 줄 안에서 닫히지 않으면 나눗셈으로 보고 `/`만 넘긴다."""
    index, in_class = start + 1, False
    while index < len(source) and source[index] != "\n":
        char = source[index]
        if char == "\\":
            index += 2
            continue
        if char == "/" and not in_class:
            flags = TS_WORD.match(source, index + 1)
            return flags.end() if flags else index + 1
        in_class = (in_class or char == "[") and char != "]"
        index += 1
    return start + 1


def _ts_strings(source: str):
    """주석·정규식과 console 호출(여러 줄이어도 괄호가 닫힐 때까지)을 뺀 문자열 리터럴들: (시작 위치, 글자).

    앞에서부터 차례로 읽어 주석 안의 따옴표나 `console(`, 정규식 안의 `//`를 오해하지 않는다. 템플릿 안의 `${…}`는 코드로 다시
    읽어 그 안의 문자열도 따로 내고, 템플릿 자신의 글자는 `${}`로 자리만 남긴다.
    """
    found: list[tuple[int, str]] = []

    def read_code(index: int, hidden: bool, until_brace: bool) -> int:
        depth, console_depths, regex_allowed = 0, [], True
        while index < len(source):
            char = source[index]
            if source.startswith("//", index):
                newline = source.find("\n", index)
                index = len(source) if newline < 0 else newline
                continue
            if source.startswith("/*", index):
                close = source.find("*/", index + 2)
                index = len(source) if close < 0 else close + 2
                continue
            if char in "\"'`":
                inside_hidden = hidden or bool(console_depths)
                if char == "`":
                    end, text = read_template(index, inside_hidden)
                else:
                    end = _quoted_end(source, index)
                    text = source[index:end]
                if not inside_hidden:
                    found.append((index, text))
                index, regex_allowed = end, False
                continue
            if char == "/" and regex_allowed:
                index, regex_allowed = _regex_end(source, index), False
                continue
            word = TS_WORD.match(source, index)
            if word:
                after_member = index > 0 and source[index - 1] == "."
                call = TS_CONSOLE_CALL.match(source, index)
                if call and not after_member:
                    depth += 1
                    console_depths.append(depth)
                    index, regex_allowed = call.end(), True
                    continue
                index, regex_allowed = word.end(), word.group() in TS_REGEX_AFTER_WORDS
                continue
            if char in "([{":
                depth += 1
            elif char in ")]}":
                if until_brace and char == "}" and depth == 0:
                    return index + 1
                if console_depths and console_depths[-1] == depth:
                    console_depths.pop()
                depth -= 1
            if not char.isspace():
                regex_allowed = char not in ")]}" and not char.isalnum()
            index += 1
        return index

    def read_template(start: int, hidden: bool) -> tuple[int, str]:
        text, index = "`", start + 1
        while index < len(source):
            char = source[index]
            if char == "\\":
                text += source[index : index + 2]
                index += 2
            elif char == "`":
                return index + 1, text + "`"
            elif source.startswith("${", index):
                text += "${}"
                index = read_code(index + 2, hidden, until_brace=True)
            else:
                text += char
                index += 1
        return index, text

    read_code(0, hidden=False, until_brace=False)
    yield from sorted(found)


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


def test_ts_string_reading_handles_regex_nested_templates_and_console_in_comments() -> None:
    """정규식 안의 `//`는 주석이 아니고, 템플릿 속 템플릿도 문자열이며, 주석·문자열 속 `console.x(`는 호출이 아니다."""
    source = (
        'const prefix = /^https?:\\/\\//; const a = "정규식 뒤입니다.";\n'
        "const half = total / 2; const b = \"나눗셈 뒤입니다.\"; // 주석 /\n"
        "const m = `a ${ `속 템플릿입니다.` } b`;\n"
        "// console.error(\n"
        "const c = \"console.log(\";\n"
        "const d = \"주석 뒤입니다.\";\n"
    )
    texts = [text for _, text in _ts_strings(source)]
    assert texts == [
        '"정규식 뒤입니다."',
        '"나눗셈 뒤입니다."',
        "`a ${} b`",
        "`속 템플릿입니다.`",
        '"console.log("',
        '"주석 뒤입니다."',
    ]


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


def _constants_by_module(modules: dict[str, ast.AST]) -> dict[str, dict[str, str]]:
    """모듈마다 쓸 수 있는 문장 상수: 자기 모듈의 것 + `from 모듈 import 이름`으로 가져온 것(원본 모듈의 값)."""
    own = {name: _module_strings(tree) for name, tree in modules.items()}
    visible = {}
    for name, tree in modules.items():
        constants = dict(own[name])
        for node in getattr(tree, "body", []):
            if isinstance(node, ast.ImportFrom) and node.module in own:
                for alias in node.names:
                    if alias.name in own[node.module]:
                        constants[alias.asname or alias.name] = own[node.module][alias.name]
        visible[name] = constants
    return visible


def _hub_error_texts_not_in_korean(sources: dict[str, str]) -> list[str]:
    """hub 소스들(모듈 이름 → 코드)에서 `_send_error`·`_not_found`에 넘기는 문장 중 한글이 없는 것: "모듈:줄: 문장"."""
    found = []
    trees = {module: ast.parse(code) for module, code in sources.items()}
    constants_of = _constants_by_module(trees)
    for module, tree in trees.items():
        constants = constants_of[module]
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
                found.append(f"{module}:{node.lineno}: {text}")
    return found


def test_hub_error_answers_are_korean_sentences() -> None:
    """hub의 에러 응답 문장은 화면에 그대로 나온다 — "not found" 같은 영어 사유를 보내지 않는다."""
    hub_src = ROOT / "apps/hub/src"
    sources = {
        ".".join(path.relative_to(hub_src).with_suffix("").parts): path.read_text(encoding="utf-8")
        for path in sorted(hub_src.rglob("*.py"))
    }
    assert _hub_error_texts_not_in_korean(sources) == []


def test_hub_error_constants_are_read_from_their_own_module() -> None:
    """같은 이름의 상수가 여러 모듈에 있어도 부른 모듈의 값(가져온 이름은 원본 모듈의 값)으로 검사한다."""
    sources = {
        "hub.a": 'NOT_FOUND = "not found"\nself._not_found(NOT_FOUND)\n',
        "hub.b": 'NOT_FOUND = "목표가 없어요."\nself._not_found(NOT_FOUND)\n',
        "hub.c": "from hub.a import NOT_FOUND as MISSING\nself._not_found(MISSING)\n",
    }
    assert _hub_error_texts_not_in_korean(sources) == ["hub.a:2: not found", "hub.c:2: not found"]
