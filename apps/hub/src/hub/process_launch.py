r"""기록된 프로그램을 화면에서 바로 실행하기(docs/home-alerts-and-launch.md 4단계).

화면은 **이름만** 보내고, 실행할 파일은 recorder가 기록해 둔 그 이름의 exe 경로뿐이다(아이콘 API와 같은 원칙 — 임의 경로를 실행하는 통로가 되지 않게).
인자 없이, 탐색기에서 더블클릭한 것과 같은 방식(`os.startfile`)으로 띄운다: 관리자 권한이 필요한 앱의 권한 확인(UAC)도 Windows가 알아서 묻는다.

실행하지 않는 것: 지금 그 경로에 없는 파일, `.exe`가 아닌 것, whatever.log 자신과 파이썬 인터프리터(앱 창·기록기가 이 이름으로 뜬다 — 눌러도 열리는
것이 없거나 엉뚱한 것이 뜬다), 그리고 이 폴더들 아래의 파일:
- 임시 폴더: 설치 프로그램·압축을 푼 일회성 실행 파일.
- Windows 폴더(`%SystemRoot%`): 창을 가진 Windows 구성 요소(dwm, 잠금 화면, 시작 메뉴·검색 호스트 등)도 기록되는데, 사용자가 "실행"할 프로그램이 아니다.
- `Program Files\WindowsApps`: 스토어로 설치한 앱(메모장, 터미널 등)은 exe를 직접 띄우면 열리지 않는다(앱 식별자로 열어야 한다 — 필요해지면 그때 더한다).
"""

import os
import sqlite3
import tempfile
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


def start_program(exe_path: str) -> None:
    """프로그램을 탐색기에서 연 것처럼 띄운다(인자 없음, 작업 폴더는 그 파일의 폴더). 띄우지 못하면 OSError."""
    os.startfile(exe_path, cwd=str(Path(exe_path).parent))  # type: ignore[attr-defined]  # Windows 전용


ProgramStarter = Callable[[str], None]
