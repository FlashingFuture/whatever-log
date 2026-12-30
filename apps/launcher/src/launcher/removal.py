"""`whatever-log uninstall`: 실행 중인 것을 끄고 이 설치본이 설치 폴더 밖에 남긴 등록(자동 시작·`whatever-log://`·알림 앱 이름·바로가기)을 지운다.

`--remove-data`면 로그인 정보와 데이터 폴더까지 지운다. 설치 폴더와 서버의 계정은 지우지 않는다. 알리는 방식은 `commands`와 같다.
"""

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from common import paths
from notifier import toast
from supervision import autostart as run_key
from supervision import url_protocol

from launcher import components, shortcuts
from launcher.commands import Say, protocol_command, stop_failure
from launcher.components import COMPONENTS, Component

_SIGN_OUT_TIMEOUT_SECONDS = 30  # 서버 토큰 폐기는 5초에 끝내지만, 파이썬을 새로 띄우는 시간까지 넉넉히


def _unregister(component: Component, say: Say, problems: list[str]) -> None:
    """이 설치본이 등록한 자동 시작만 지운다. 다른 clone이 등록한 것은 그대로 둔다(그쪽 설치가 다음 로그인부터 안 뜨게 되므로)."""
    try:
        registered = run_key.registered_command(component.run_key_value)
        if registered is None:
            say(f"{component.label}: 자동 시작 등록이 없어요.")
        elif registered != component.autostart_command():
            say(f"{component.label}: 자동 시작이 다른 설치본({registered})을 가리켜서 그대로 뒀어요.")
        else:
            run_key.disable(component.run_key_value)
            say(f"{component.label}: 자동 시작 등록을 지웠어요.")
    except OSError as error:
        problems.append(f"{component.label} 자동 시작 등록 해제: {error}")


def _unregister_protocol(say: Say, problems: list[str]) -> None:
    """이 설치본이 등록한 `whatever-log://`만 지운다(다른 설치본의 등록은 그대로 — 자동 시작과 같은 규칙)."""
    try:
        registered = url_protocol.registered_command()
        if registered is None:
            say("알림에서 열기: 등록이 없어요.")
        elif registered != protocol_command():
            say(f"알림에서 열기: 다른 설치본({registered})을 가리켜서 그대로 뒀어요.")
        else:
            url_protocol.unregister()
            say("알림에서 열기: 등록을 지웠어요.")
    except OSError as error:
        problems.append(f"알림에서 열기 등록 해제: {error}")


def _remove_shortcut(label: str, directory: Callable[[], Path], say: Say, problems: list[str]) -> None:
    """이 설치본의 바로가기를 지운다. 못 지우면 지웠다고 하지 않고 문제로 모은다."""
    try:
        removed = shortcuts.remove(directory())
        say(f"{label}: {'바로가기를 지웠어요.' if removed else '바로가기가 없어요.'}")
    except shortcuts.ForeignShortcut:
        say(f"{label}: 다른 설치본이 만든 바로가기라 그대로 뒀어요.")
    except (OSError, subprocess.CalledProcessError) as error:
        problems.append(f"{label} 바로가기 삭제: {error}")


def uninstall(say: Say, *, dry_run: bool = False, remove_data: bool = False) -> bool:
    """앱을 지우기 전 정리: 실행 중인 것(백그라운드 구성 요소와 창)을 끄고 이 설치본이 설치 폴더 밖에 남긴 등록을 지운다
    (목록은 docs/install-and-run.md의 "설치 폴더 밖에 남기는 것"). 설치 폴더 자체는 지우지 않는다(설치 프로그램이나 사용자가 지운다).

    기록·목표 같은 데이터와 로그인 정보는 기본으로 남긴다. remove_data면 그것까지 지운다 — 로그인 정보는 서버 토큰 폐기를 시도하고 지운다.
    서버의 계정·동기화한 목표·메일 구독은 어느 쪽이든 지우지 않는다(다른 PC가 쓰는 계정일 수 있다).

    하나가 실패해도 나머지는 계속하고, 하나라도 실패하면 False를 돌려준다.
    """
    if dry_run:
        _describe_uninstall(say, remove_data=remove_data)
        return True
    problems: list[str] = []
    everything_stopped = True
    for component in COMPONENTS:
        result = components.stop(component)
        if not result.ok:
            everything_stopped = False
            problems.append(stop_failure(component, result))
        _unregister(component, say, problems)
    window = components.stop_window()
    if not window.ok:
        everything_stopped = False
        problems.append(f"창: pid {', '.join(map(str, window.survivors))}를 끝내지 못했어요. 창을 닫거나 작업 관리자에서 끝내 주세요.")
    _unregister_protocol(say, problems)
    _unregister_notification_name(say, problems)
    for label, directory in (("시작 메뉴", shortcuts.start_menu_dir), ("바탕화면", shortcuts.desktop_dir)):
        _remove_shortcut(label, directory, say, problems)
    if remove_data:
        _sign_out(say, problems)
        _remove_data_folder(say, problems, everything_stopped=everything_stopped)
    for problem in problems:
        say(f"문제: {problem}")
    if remove_data:
        say("서버의 계정·동기화한 목표·메일 구독은 지우지 않았어요. 지우려면 다른 PC의 앱에서 계정을 삭제해 주세요.")
    else:
        folder = paths.data_dir()
        where = f" ({folder})" if folder is not None else ""
        say(f"기록·목표 데이터{where}와 로그인 정보는 지우지 않았어요(다시 설치하면 이어져요). 지우려면 `uninstall --remove-data`.")
    return not problems


def _describe_uninstall(say: Say, *, remove_data: bool) -> None:
    """`uninstall --dry-run`: 아무것도 바꾸지 않고 할 일만 알린다."""
    prefix = "[미리보기] "
    for component in COMPONENTS:
        say(f"{prefix}{component.label}: 끄고 자동 시작 등록을 지워요.")
    say(f"{prefix}창: 열려 있으면 닫아요.")
    say(f"{prefix}알림에서 열기: 이 설치본의 등록이면 지워요.")
    say(f"{prefix}알림 앱 이름: 등록을 지워요.")
    for label in ("시작 메뉴", "바탕화면"):
        say(f"{prefix}{label}: 바로가기를 지워요(있다면).")
    if remove_data:
        say(f"{prefix}로그인 정보: 서버 토큰 폐기를 시도하고 이 PC에서 지워요.")
        folder = paths.data_dir()
        refusal = _data_folder_refusal(folder)
        if refusal is not None:
            say(f"{prefix}{refusal}")
        else:
            say(f"{prefix}데이터 폴더({folder}): 지워요(그때 이 폴더를 쓰는 프로세스가 남아 있으면 지우지 않아요).")


def _unregister_notification_name(say: Say, problems: list[str]) -> None:
    """알림에 보이는 앱 이름(whatever.log) 등록을 지운다."""
    try:
        removed = toast.unregister_app_id()
        say(f"알림 앱 이름: {'등록을 지웠어요.' if removed else '등록이 없어요.'}")
    except OSError as error:
        problems.append(f"알림 앱 이름 등록 해제: {error}")


def _sign_out(say: Say, problems: list[str]) -> None:
    """로그인 정보를 지운다. launcher는 로컬 기능이라 `cloud`를 import하지 않고, 이 설치본의 파이썬으로 `-m cloud logout`을 실행한다."""
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "cloud", "logout"],
            cwd=components.REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_SIGN_OUT_TIMEOUT_SECONDS,
            check=False,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        problems.append(f"로그인 정보 삭제: {error}")
        return
    output = completed.stdout.strip() or completed.stderr.strip()
    if completed.returncode != 0:
        problems.append(f"로그인 정보 삭제: {output or f'종료 코드 {completed.returncode}'}")
    else:
        say(f"로그인 정보: {output}")


def _data_folder_refusal(folder: Path | None) -> str | None:
    """데이터 폴더를 통째로 지우면 안 되는 이유(지워도 되면 None). 미리보기와 실제 삭제가 같은 규칙을 쓴다.

    - 개발 모양(데이터가 각 앱 폴더에 있다)에서는 지우지 않는다.
    - 폴더 이름이 표준(`whatever.log`)이 아니면(환경 변수로 다른 폴더를 가리킨 경우) 다른 파일이 섞여 있을 수 있어 지우지 않는다.
    """
    if folder is None:
        return "데이터 폴더: 개발 모양이라 데이터가 각 앱 폴더에 있어 지우지 않아요. 직접 지워 주세요."
    if folder.name != paths.APP_FOLDER_NAME:
        return f"데이터 폴더: 표준 위치가 아니라({folder}) 다른 파일이 섞여 있을 수 있어 지우지 않아요. 직접 지워 주세요."
    return None


def _remove_data_folder(say: Say, problems: list[str], *, everything_stopped: bool) -> None:
    """데이터 폴더(기록·목표·로그·설정)를 지운다. 잘못 지우면 되돌릴 수 없어서 지울 수 있는 경우를 좁힌다(`_data_folder_refusal`).

    이 설치본의 프로세스를 다 껐더라도, 다른 폴더의 설치본이 같은 데이터 폴더를 쓰고 있을 수 있다 — 그 폴더의 lock이 하나라도 잡혀 있으면
    지우지 않는다(다른 설치본을 대신 끄지는 않는다).
    """
    folder = paths.data_dir()
    refusal = _data_folder_refusal(folder)
    if refusal is not None:
        problems.append(refusal)
        return
    if not everything_stopped:
        problems.append(f"데이터 폴더: 끝내지 못한 프로세스가 있어 지우지 않았어요({folder}).")
        return
    if not folder.exists():
        say("데이터 폴더: 없어요.")
        return
    in_use = components.held_locks(folder)
    if in_use:
        names = ", ".join(path.name for path in in_use)
        problems.append(
            f"데이터 폴더: 다른 설치본이 아직 쓰고 있어 지우지 않았어요({names}). 그 설치본을 끄거나 지운 뒤 다시 실행해 주세요."
        )
        return
    try:
        shutil.rmtree(folder)
    except OSError as error:
        problems.append(f"데이터 폴더 삭제({folder}): {error}")
        return
    say(f"데이터 폴더를 지웠어요({folder}).")
