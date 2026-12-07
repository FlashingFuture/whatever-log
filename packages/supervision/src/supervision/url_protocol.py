r"""`whatever-log://` 주소를 이 설치본으로 열게 등록한다(현재 사용자 HKCU\Software\Classes — 관리자 권한이 필요 없다).

알림(토스트)을 누르면 Windows가 이 주소를 열고, 등록한 명령(launcher의 `open`)이 꺼진 구성 요소를 띄우고 그 화면으로 창을 연다. 자동 시작(`autostart`)처럼
등록하는 곳은 launcher 하나이고, 등록 시점의 실행 파일 경로를 문자열로 박으므로 설치 폴더가 바뀌면 `install`을 다시 해야 한다.
"""

import winreg

from common.app_links import SCHEME

_KEY = rf"Software\Classes\{SCHEME}"
_SHELL = rf"{_KEY}\shell"
_OPEN = rf"{_SHELL}\open"
_COMMAND = rf"{_OPEN}\command"


def protocol_command(base_command: str) -> str:
    """주소를 열 때 실행할 명령: base_command 뒤에 Windows가 채워 줄 주소 자리(`"%1"`)를 붙인다."""
    return f'{base_command} "%1"'


def register(command: str) -> None:
    """주소 형식을 등록하고 열 때의 명령을 command로 정한다(있으면 덮어쓴다)."""
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:whatever.log")
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _COMMAND, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command)


def registered_command() -> str | None:
    """지금 등록된 명령. 등록되지 않았으면 None."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _COMMAND, 0, winreg.KEY_QUERY_VALUE) as key:
            value, _ = winreg.QueryValueEx(key, "")
    except FileNotFoundError:
        return None
    return value if isinstance(value, str) else None


def unregister() -> None:
    """등록을 지운다(아래 키부터). 없으면 조용히 넘어간다."""
    for path in (_COMMAND, _OPEN, _SHELL, _KEY):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
        except FileNotFoundError:
            pass
