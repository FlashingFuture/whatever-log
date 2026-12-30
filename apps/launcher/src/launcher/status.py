"""`whatever-log status`: 구성 요소별 실행·자동 시작 등록과 화면·바로가기·주소 등록 상태를 보여 준다(아무것도 바꾸지 않는다)."""

import sys
from pathlib import Path

from common import paths
from supervision import autostart as run_key
from supervision import heartbeat, url_protocol

from launcher import components, shortcuts, ui_build
from launcher.commands import Say, protocol_command
from launcher.components import COMPONENTS, Component


_STATE_TEXT = {
    components.STOPPED: "꺼져 있음",
    components.SUPERVISED: "실행 중",
    components.UNSUPERVISED: "감독 없이 혼자 실행 중(죽어도 다시 뜨지 않아요)",
}


def _ago(seconds: float) -> str:
    """"12초 전", "3분 전", "2시간 전"."""
    if seconds < 60:
        return f"{int(seconds)}초 전"
    if seconds < 3600:
        return f"{int(seconds // 60)}분 전"
    return f"{int(seconds // 3600)}시간 전"


def _last_check_text(component: Component, state: str) -> str:
    """실행 중인 구성 요소의 "마지막 확인" 표시(박동을 쓰는 것만). 떠 있는데 박동이 오래됐거나 없으면 멈췄을 수 있다는 단서가 된다."""
    path = components.heartbeat_path(component)
    if path is None or state == components.STOPPED:
        return ""
    age = heartbeat.age_seconds(path)
    return " · 아직 확인 기록 없음" if age is None else f" · 마지막 확인 {_ago(age)}"


def _status_line(component: Component) -> str:
    pids = components.running_pids(component)
    state = components.state(component)
    running = _STATE_TEXT[state] + (f" (pid {', '.join(map(str, pids))})" if pids else "")
    registered = "자동 시작 등록됨" if run_key.is_enabled(component.run_key_value) else "자동 시작 등록 안 됨"
    return f"{component.label}: {running} · {registered}{_last_check_text(component, state)}"


def status(say: Say) -> None:
    """구성 요소별 실행 여부·자동 시작 등록 여부와 화면 빌드·바로가기 상태를 보여 준다(아무것도 바꾸지 않는다)."""
    for component in COMPONENTS:
        say(_status_line(component))
    say(f"화면: {'빌드됨' if ui_build.is_built() else '빌드 안 됨(`whatever-log install`이 빌드해요)'}")
    link: Path = shortcuts.start_menu_dir() / shortcuts.SHORTCUT_NAME
    say(f"시작 메뉴 바로가기: {'있음' if link.exists() else '없음'}")
    registered = url_protocol.registered_command()
    protocol = "등록 안 됨" if registered is None else "등록됨" if registered == protocol_command() else f"다른 설치본({registered})"
    say(f"알림에서 열기(whatever-log://): {protocol}")
    say(f"버전: {paths.version()}")
    folder = paths.data_dir()
    say(f"데이터 폴더: {folder if folder is not None else '앱 폴더 안(개발용 저장소)'}")
    say(f"파이썬: {sys.executable}")
