r"""기록된 프로그램을 화면에서 바로 실행하기(docs/hub.md "화면에서 바로 실행하기").

화면은 **이름만** 보내고, 실행할 파일은 recorder가 기록해 둔 그 이름의 exe 경로뿐이다(아이콘 API와 같은 원칙 — 임의 경로를 실행하는 통로가 되지 않게).
인자 없이, 탐색기에서 더블클릭한 것과 같은 방식(`os.startfile`)으로 띄운다: 관리자 권한이 필요한 앱의 권한 확인(UAC)도 Windows가 알아서 묻는다.

실행하지 않는 것: 지금 그 경로에 없는 파일, `.exe`가 아닌 것, whatever.log 자신과 파이썬 인터프리터(앱 창·기록기가 이 이름으로 뜬다 — 눌러도 열리는
것이 없거나 엉뚱한 것이 뜬다), 그리고 이 폴더들 아래의 파일:
- 임시 폴더: 설치 프로그램·압축을 푼 일회성 실행 파일.
- Windows 폴더(`%SystemRoot%`): 창을 가진 Windows 구성 요소(dwm, 잠금 화면, 시작 메뉴·검색 호스트 등)도 기록되는데, 사용자가 "실행"할 프로그램이 아니다.
- `Program Files\WindowsApps`: 스토어로 설치한 앱(메모장, 터미널 등)은 exe를 직접 띄우면 열리지 않는다(앱 식별자로 열어야 한다 — 필요해지면 그때 더한다).
"""

import ipaddress
import json
import os
import sqlite3
import subprocess
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from goals import is_valid_process_name

# whatever.log가 스스로 쓰는 실행 파일 이름(번들은 이름을 바꾼 파이썬, 개발 환경은 파이썬 그대로).
_OWN_EXECUTABLES = frozenset({"whatever-log.exe", "whatever-log-cli.exe", "pythonw.exe", "python.exe"})


def _blocked_dirs() -> list[Path]:
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    candidates = {
        tempfile.gettempdir(),
        os.environ.get("TEMP", ""),
        os.environ.get("TMP", ""),
        system_root,
        *(str(Path(base) / "WindowsApps") for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")) if base),
    }
    return [Path(path).resolve() for path in candidates if path]


def _is_inside(path: Path, folder: Path) -> bool:
    # Windows 경로는 대소문자를 구분하지 않는다.
    return str(path).casefold().startswith(str(folder).casefold().rstrip("\\/") + os.sep)


def is_launchable(name: str, exe_path: str | None) -> bool:
    """이 기록(이름, exe 경로)을 화면에서 실행해도 되는지. 화면의 실행 단추와 실행 요청이 같은 규칙을 쓴다."""
    if not exe_path or not is_valid_process_name(name):
        return False
    if name.casefold() in _OWN_EXECUTABLES or Path(exe_path).name.casefold() in _OWN_EXECUTABLES:
        return False
    path = Path(exe_path)
    if path.suffix.casefold() != ".exe" or not path.is_file():
        return False
    resolved = path.resolve()
    return not any(_is_inside(resolved, folder) for folder in _blocked_dirs())


def recorded_exe_paths(db_path: Path) -> dict[str, str]:
    """recorder가 경로를 기록해 둔 프로세스들(이름 → exe 경로). 경로 칸이 생기기 전의 옛 DB는 빈 목록이다(hub는 고치지 않는다).

    그 밖의 DB 오류(파일 없음 등)는 그대로 던진다 — 호출부가 503으로 답한다.
    """
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT name, exe_path FROM processes WHERE exe_path IS NOT NULL").fetchall()
    except sqlite3.OperationalError as error:
        if "no such column: exe_path" not in str(error):
            raise
        return {}
    finally:
        conn.close()
    return {name: path for name, path in rows if path}


def launchable_names(paths: dict[str, str]) -> list[str]:
    """실행할 수 있는 이름들(이름 순, 대소문자 무시) — 화면이 실행 단추를 그릴 항목."""
    return sorted((name for name, path in paths.items() if is_launchable(name, path)), key=str.casefold)


# 숨길 수 있는 이름의 개수 상한(파일이 끝없이 커지지 않게). 기록된 프로세스 수보다 넉넉하다.
MAX_HIDDEN = 500


class HiddenLaunchStore:
    """사용자가 "실행 목록에서 숨기기"한 프로세스 이름들. 데이터 폴더의 작은 JSON 파일(`{"hidden": [...]}`)에 두고 이 PC에만 있다(동기화하지 않는다).

    실행 규칙(`is_launchable`)과는 별개인 화면의 선택이다 — 숨겨도 실행 요청 자체는 막지 않고, 실행 가능 목록에서만 뺀다. 이름은 대소문자를 구분하지 않고
    비교한다(기록된 이름의 대소문자가 실행마다 같다는 보장이 없다). 파일을 읽지 못하면 숨긴 것이 없는 것으로 본다.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def names(self) -> set[str]:
        """숨긴 이름들(casefold) — 목록을 보여 줄 때. 파일이 없거나, 깨졌거나, 읽을 수 없으면 빈 집합(단추가 더 보일 뿐 화면은 그대로다)."""
        try:
            return self._read()
        except OSError:
            return set()

    def _read(self) -> set[str]:
        """파일의 숨긴 이름들. 파일이 없거나 내용이 깨졌으면(JSON이 아님, 너무 깊은 중첩, 모양이 다름) 빈 집합이고, 파일을 **읽을 수 없으면 OSError**를
        그대로 던진다 — 바꾸는 쪽이 "숨긴 것 없음"으로 착각해 저장 없이 성공이라고 답하지 않게."""
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return set()
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):  # 깊이 중첩된 JSON은 RecursionError로 온다
            return set()
        hidden = data.get("hidden") if isinstance(data, dict) else None
        if not isinstance(hidden, list):
            return set()
        return {name.casefold() for name in hidden if isinstance(name, str)}

    def set_hidden(self, name: str, hidden: bool) -> None:
        """이름을 숨기거나 다시 보이게 한다. 저장하지 못하면 OSError, 상한을 넘으면 ValueError(바뀐 것처럼 답하지 않게 호출부가 알린다)."""
        key = name.casefold()
        with self._lock:
            current = self._read()  # 읽지 못하면 OSError — 호출부가 503으로 알린다
            updated = current | {key} if hidden else current - {key}
            if len(updated) > MAX_HIDDEN:
                raise ValueError(f"숨길 수 있는 프로그램은 {MAX_HIDDEN}개까지입니다.")
            if updated == current:
                return
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"hidden": sorted(updated)}, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self._path)


def split_by_hidden(names: list[str], hidden: set[str]) -> tuple[list[str], list[str]]:
    """실행할 수 있는 이름들을 (보이는 것, 숨긴 것)으로 나눈다. 순서는 그대로다."""
    shown = [name for name in names if name.casefold() not in hidden]
    return shown, [name for name in names if name.casefold() in hidden]


def start_program(exe_path: str) -> None:
    """프로그램을 탐색기에서 연 것처럼 띄운다(인자 없음, 작업 폴더는 그 파일의 폴더). 띄우지 못하면 OSError."""
    os.startfile(exe_path, cwd=str(Path(exe_path).parent))  # type: ignore[attr-defined]  # Windows 전용


ProgramStarter = Callable[[str], None]


def site_url(domain: str) -> str:
    """연결한 사이트(기록된 도메인)를 여는 주소. 도메인은 경로 없이 기록되므로(chromium.urls.domain_of) 그 사이트의 첫 화면이다.

    늘 `https://`로 시작한다 — 브라우저가 이 인자를 명령줄 옵션(`--…`)으로 읽을 일이 없다. IPv6 주소(`::1`처럼 기록된다)는 URL 규칙대로 대괄호로 감싼다.
    """
    try:
        ipaddress.IPv6Address(domain)
    except ValueError:
        return f"https://{domain}/"
    return f"https://[{domain}]/"


def start_site(exe_path: str, url: str) -> None:
    """브라우저(기록된 exe)로 주소 하나를 연다. 이미 떠 있는 브라우저면 그 창에 새 탭으로 열린다(크로미움 계열의 동작). 띄우지 못하면 OSError."""
    subprocess.Popen([exe_path, url], cwd=str(Path(exe_path).parent), close_fds=True)  # noqa: S603  # 기록된 exe와 검사한 주소뿐


SiteStarter = Callable[[str, str], None]
