"""launcher의 동작들: install / uninstall / start / stop / status.

각 동작은 한 일을 한 줄씩 `say`로 알린다(콘솔 창 없이 도는 pythonw에서는 sys.stdout이 없어 `say`가 아무것도 안 한다). 설치는 여러 번
실행해도 같은 결과여야 하고(이미 된 것은 그대로 두고), `dry_run`이면 아무것도 바꾸지 않고 할 일만 보여 준다.

한 단계가 실패해도 나머지는 계속하고, 끝에서 무엇이 안 됐는지 알린 뒤 실패(False/0이 아닌 종료 코드)로 끝낸다 — 일부만 된 것을 성공이라고 하지 않는다.
"""

import ctypes
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Collection
from pathlib import Path

from common import paths
from common.app_links import HOME_ROUTE, route_from_url
from notifier import toast
from supervision import autostart as run_key
from supervision import url_protocol
from supervision import heartbeat
from supervision.autostart import module_command, pythonw_path

from launcher import components, shortcuts, ui_build
from launcher.components import COMPONENTS, Component

Say = Callable[[str], None]

_SIGN_OUT_TIMEOUT_SECONDS = 30  # 서버 토큰 폐기는 5초에 끝내지만, 파이썬을 새로 띄우는 시간까지 넉넉히

_UNSUPERVISED_HINT = "{label}: 감독(supervisor) 없이 혼자 떠 있어요. 죽어도 다시 뜨지 않으니 `whatever-log stop` 뒤에 다시 시작해 주세요."
_BLOCKED_HINT = (
    "{label}: 다른 폴더의 설치본이 같은 데이터로 이미 실행 중이라 시작하지 못했어요. "
    "그 폴더에서 `whatever-log stop`을 실행한 뒤 다시 시작해 주세요."
)


def _report_start(component: Component, say: Say, problems: list[str]) -> None:
    """구성 요소를 시작하고 결과를 알린다. 시작하지 못하거나 감독 없이 떠 있으면 문제로 모은다."""
    try:
        result = components.start(component)
    except OSError as error:
        problems.append(f"{component.label} 시작: {error}")
        return
    if result == components.STARTED:
        say(f"{component.label}: 지금 시작했어요.")
    elif result == components.SUPERVISED:
        say(f"{component.label}: 이미 실행 중이에요.")
    elif result == components.BLOCKED:
        problems.append(_BLOCKED_HINT.format(label=component.label))
    else:
        problems.append(_UNSUPERVISED_HINT.format(label=component.label))


def install(
    say: Say,
    *,
    dry_run: bool = False,
    desktop_shortcut: bool = False,
    build_ui: bool = True,
    start_now: bool = True,
) -> bool:
    """자동 시작·바로가기를 등록하고 화면을 빌드하고 백그라운드 구성 요소를 띄운다. 모두 잘 됐으면 True.

    한 단계가 실패해도 나머지는 계속한다(예: Node가 없어 화면을 빌드하지 못해도 기록기 등록은 해 둔다) — 무엇이 안 됐는지는 끝에서 알린다.
    """
    problems: list[str] = []
    prefix = "[미리보기] " if dry_run else ""

    if build_ui:
        if ui_build.is_built():
            say("화면: 이미 빌드되어 있어요.")
        elif dry_run:
            say(f"{prefix}화면: 빌드합니다(pnpm install, pnpm build).")
        else:
            say("화면: 빌드하는 중… (처음 한 번, 1~2분)")
            try:
                ui_build.build()
                say("화면: 빌드했어요.")
            except ui_build.UiBuildError as error:
                problems.append(f"화면 빌드: {error}")

    # 이전 설치본의 프로그램이 아직 떠 있으면(끄지 못함) 그 폴더를 가리키는 등록을 넘겨받지 않고, 이 폴더의 프로그램도 띄우지 않는다 —
    # 등록을 덮으면 다시 install해도 이전 폴더를 찾지 못하고, 새 프로그램이 공유 DB를 새 스키마로 올리면 남은 이전 프로그램이 그 DB를 열지 못한다.
    still_running = {
        scripts
        for scripts in _previous_installs()
        if not _stop_previous_window_and_hub(scripts, say, problems, dry_run=dry_run)
    }
    handed_over = not still_running
    for component in COMPONENTS:
        if not _take_over_from_another_install(component, say, problems, dry_run=dry_run, still_running=still_running):
            handed_over = False
            continue  # 등록을 이전 폴더 그대로 둬야 다시 install할 때 다시 끈다
        if dry_run:
            say(f"{prefix}{component.label}: 로그인할 때 자동으로 시작되게 등록합니다.")
            continue
        try:
            run_key.enable(component.run_key_value, component.autostart_command())
            say(f"{component.label}: 로그인할 때 자동으로 시작되게 등록했어요.")
        except OSError as error:
            problems.append(f"{component.label} 자동 시작 등록: {error}")

    if dry_run:
        say(f"{prefix}알림에서 열기: whatever-log:// 주소를 이 설치본으로 열게 등록합니다.")
    else:
        try:
            url_protocol.register(protocol_command())
            say("알림에서 열기: 알림을 누르면 앱이 열리게 등록했어요.")
        except OSError as error:
            problems.append(f"알림에서 열기 등록: {error}")

    targets = [("시작 메뉴", shortcuts.start_menu_dir)]
    if desktop_shortcut:
        targets.append(("바탕화면", shortcuts.desktop_dir))
    for label, directory in targets:
        if dry_run:
            say(f"{prefix}{label}: whatever.log 바로가기를 만듭니다.")
            continue
        try:
            say(f"{label}: 바로가기를 만들었어요 ({shortcuts.create(directory())}).")
        except (OSError, subprocess.CalledProcessError) as error:
            problems.append(f"{label} 바로가기: {error}")

    if start_now and not handed_over:
        problems.append(f"이전 설치본이 아직 떠 있어 이 폴더의 프로그램을 띄우지 않았어요 — 위의 것을 끝낸 뒤 {_install_command()}를 다시 해 주세요.")
    elif start_now:
        for component in COMPONENTS:
            if dry_run:
                say(f"{prefix}{component.label}: 지금 시작합니다(이미 떠 있으면 그대로 둡니다).")
            else:
                _report_start(component, say, problems)

    for problem in problems:
        say(f"문제: {problem}")
    if not problems:
        say("끝났어요. 시작 메뉴의 'whatever.log'를 열거나 `whatever-log start`로 창을 열 수 있어요.")
    return not problems


def _previous_installs() -> list[Path]:
    """자동 시작 등록이 가리키는 다른 폴더의 설치본들(Scripts 폴더). install이 넘겨받을 대상이다."""
    found: list[Path] = []
    for component in COMPONENTS:
        try:
            registered = run_key.registered_command(component.run_key_value)
        except OSError:
            continue
        scripts = components.scripts_dir_of(registered) if registered else None
        if scripts is not None and scripts != components.this_scripts_dir() and scripts not in found:
            found.append(scripts)
    return found


def _stop_previous_window_and_hub(scripts: Path, say: Say, problems: list[str], *, dry_run: bool) -> bool:
    """넘겨받는 이전 설치본의 창과 hub를 끈다. 다 꺼졌으면(또는 떠 있지 않았으면) True.

    창을 먼저 끈다 — 1.0.0 전의 창은 hub를 자식으로 감독해서, hub만 끄면 다시 띄운다. 그 hub는 자동 시작 등록이 없어(창이 띄웠다)
    구성 요소별 인계로는 끄지 못하는데, 같은 데이터의 lock을 쥐고 있어 이 폴더의 hub가 시작하지 못한다.
    """
    if dry_run:
        say(f"[미리보기] 이전 폴더({scripts})의 창과 화면 서버가 떠 있으면 끕니다.")
        return True
    window = components.stop_window(scripts_dir=scripts)
    if not window.ok:
        problems.append(f"이전 폴더의 창: pid {', '.join(map(str, window.survivors))}를 끝내지 못했어요. 창을 닫거나 작업 관리자에서 끝내 주세요.")
        return False
    hub = components.stop(components.HUB, scripts_dir=scripts)
    if not hub.ok:
        problems.append(_stop_failure(components.HUB, hub))
        return False
    if window.stopped or hub.stopped:
        say("이전 폴더에서 열려 있던 창과 화면 서버를 껐어요.")
    return True


def _take_over_from_another_install(
    component: Component, say: Say, problems: list[str], *, dry_run: bool, still_running: Collection[Path] = ()
) -> bool:
    """이미 다른 폴더의 설치가 등록돼 있으면(예: 새 버전을 새 폴더에 푼 경우) 그 설치본의 프로그램을 끄고, 등록을 넘겨받아도 되는지 알린다.

    이전 폴더의 프로그램이 떠 있으면 같은 데이터의 lock을 잡고 있어서 이 폴더의 프로그램이 시작하지 못한다 — 예전에는 사용자가
    이전 폴더에서 `whatever-log stop`을 직접 해야 했다. 끄는 것은 **등록이 가리키던 가상환경의 프로세스뿐**이고, 그 밖의 설치본은
    건드리지 않는다. 끄지 못했으면 False — 등록을 덮으면 이전 폴더를 다시 찾을 길이 없어져, 다시 install해도 끄기를 다시 하지 못한다.
    `still_running`은 창·hub를 끄지 못한 이전 폴더들이다 — 그 폴더를 가리키는 등록은 끄려 하지 않고 그대로 둔다(False).
    """
    try:
        previous = run_key.registered_command(component.run_key_value)
    except OSError:
        return True
    if previous is None or previous == component.autostart_command():
        return True
    prefix = "[미리보기] " if dry_run else ""
    say(f"{prefix}{component.label}: 다른 폴더의 설치({previous})가 등록돼 있었어요. 이 폴더로 바꿉니다.")
    previous_scripts = components.scripts_dir_of(previous)
    if previous_scripts is None or previous_scripts == components.this_scripts_dir():
        return True
    if previous_scripts in still_running:
        say(f"{component.label}: 그 폴더의 창·화면 서버가 아직 떠 있어 등록을 그대로 뒀어요.")
        return False
    if dry_run:
        say(f"{prefix}{component.label}: 그 폴더의 프로그램이 떠 있으면 끕니다.")
        return True
    result = components.stop(component, scripts_dir=previous_scripts)
    if not result.ok:
        problems.append(
            f"{_stop_failure(component, result)} 자동 시작은 이전 폴더를 가리키게 그대로 뒀어요 — 끝낸 뒤 {_install_command()}를 다시 해 주세요."
        )
        return False
    if result.stopped:
        say(f"{component.label}: 이전 폴더에서 실행 중이던 것을 껐어요.")
    return True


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


def protocol_command() -> str:
    """`whatever-log://` 주소를 열 때 실행할 명령: 콘솔 없이 `launcher open "<주소>"`."""
    return url_protocol.protocol_command(module_command("launcher", "open"))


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
            problems.append(_stop_failure(component, result))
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
        say(f"{prefix}{component.label}: 끄고 자동 시작 등록을 지웁니다.")
    say(f"{prefix}창: 열려 있으면 닫습니다.")
    say(f"{prefix}알림에서 열기: 이 설치본의 등록이면 지웁니다.")
    say(f"{prefix}알림 앱 이름: 등록을 지웁니다.")
    for label in ("시작 메뉴", "바탕화면"):
        say(f"{prefix}{label}: 바로가기를 지웁니다(있다면).")
    if remove_data:
        say(f"{prefix}로그인 정보: 서버 토큰 폐기를 시도하고 이 PC에서 지웁니다.")
        folder = paths.data_dir()
        refusal = _data_folder_refusal(folder)
        if refusal is not None:
            say(f"{prefix}{refusal}")
        else:
            say(f"{prefix}데이터 폴더({folder}): 지웁니다(그때 이 폴더를 쓰는 프로세스가 남아 있으면 지우지 않습니다).")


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


def _stop_failure(component: Component, result: components.StopResult) -> str:
    return f"{component.label}: pid {', '.join(map(str, result.survivors))}를 끝내지 못했어요(권한이 없을 수 있어요). 작업 관리자에서 끝내 주세요."


def _show_message(text: str) -> None:
    """콘솔이 없을 때(시작 메뉴 바로가기는 pythonw로 돈다) 사용자가 볼 수 있게 대화 상자로 알린다."""
    ctypes.windll.user32.MessageBoxW(None, text, "whatever.log", 0x10)  # MB_ICONERROR


def _install_command() -> str:
    """사용자에게 보여 줄 설치 명령. 번들에서는 `whatever-log.cmd`, 개발용 저장소에서는 `uv run whatever-log`."""
    return "whatever-log.cmd install" if paths.bundle_info() is not None else "uv run whatever-log install"


def _desktop_log() -> Path:
    """창(desktop)의 로그 파일 위치. 번들에서는 사용자 데이터 폴더의 logs/, 개발용 저장소에서는 apps/desktop/ 안이다(common.paths와 같은 규칙)."""
    return paths.data_path(components.REPO_ROOT / "apps" / "desktop", "desktop.log", subdir="logs")


def start(say: Say, *, open_window: bool = True, route: str = HOME_ROUTE, background: bool = True) -> bool:
    """꺼져 있는 백그라운드 구성 요소를 띄우고(background — 아니어도 창을 열면 hub는 띄운다), 창을 route 화면으로 연다(창이 닫힐 때까지 기다린다). 잘 됐으면 True.

    이미 창이 떠 있으면 창(desktop)이 그 창을 앞으로 가져와 route로 옮기고 바로 끝난다(창은 하나만). 화면이 빌드되어 있지 않거나 창이 오류로 끝나면
    그 사실과 복구 방법을 알린다 — 콘솔이 없으면 대화 상자로.
    """
    problems: list[str] = []
    # 창은 hub의 주소를 연다 — 백그라운드를 켜지 않을 때(알림을 누름)도 hub만은 켠다. hub는 기록을 하지 않고 읽기만 한다.
    to_start = COMPONENTS if background else (components.HUB,) if open_window else ()
    for component in to_start:
        _report_start(component, say, problems)
    if open_window:
        if not ui_build.is_built():
            if paths.bundle_info() is not None:
                # 번들에는 화면을 빌드할 입력(Node·화면 소스)이 없다 — install이 고칠 수 없으니 정상 zip을 다시 푼다.
                problems.append("화면 파일(apps/ui/dist)이 없어요. 번들이 손상됐으니 릴리스 zip을 새 폴더에 다시 풀고 install.cmd를 실행해 주세요.")
            else:
                problems.append(f"화면이 아직 빌드되지 않았어요. `{_install_command()}`을 실행해 주세요.")
        else:
            window = [str(pythonw_path()), "-m", "desktop"] + ([] if route == HOME_ROUTE else ["--route", route])
            completed = subprocess.run(window, cwd=components.REPO_ROOT, check=False)
            if completed.returncode != 0:
                problems.append(f"창이 오류로 끝났어요(종료 코드 {completed.returncode}). {_desktop_log()}를 확인해 주세요.")
    for problem in problems:
        say(f"문제: {problem}")
    if problems and sys.stdout is None:
        _show_message("\n".join(problems))
    return not problems


def open_address(say: Say, address: str) -> bool:
    """`whatever-log://` 주소(알림을 누르면 Windows가 넘긴다)를 연다: **창만** 그 화면으로 연다. 모르는 주소는 홈으로.

    백그라운드 구성 요소(기록기·동기화·알림)는 켜지 않는다 — 이 주소는 웹 페이지의 링크로도 열 수 있어서, 켜면 사용자가 `stop`으로 멈춰 둔 기록을
    밖에서 다시 켤 수 있다. 알림을 누른 경우에는 알림 에이전트가 이미 떠 있고, 백그라운드를 켜는 길은 시작 메뉴(`start`)와 자동 시작뿐이다.
    창이 여는 hub만은 켠다(기록하지 않고 읽기만 한다).
    """
    return start(say, route=route_from_url(address), background=False)


def stop(say: Say, *, with_window: bool = False) -> bool:
    """백그라운드 구성 요소(기록기, 동기화·알림 에이전트, 화면 서버 hub)를 끈다. 다 껐으면 True.

    열려 있는 창은 보통 그대로 둔다(hub가 꺼졌으니 다시 켤 때까지 화면은 내용을 불러오지 못한다). with_window면 창도 끈다 — 설치 프로그램이
    업데이트로 파일을 덮어쓰기 전에 부른다(떠 있는 프로세스가 설치 폴더의 파일을 잡고 있으면 덮어쓰지 못한다).
    """
    ok = True
    for component in COMPONENTS:
        result = components.stop(component)
        if not result.ok:
            ok = False
            say(f"문제: {_stop_failure(component, result)}")
        else:
            say(f"{component.label}: {'껐어요.' if result.stopped else '실행 중이 아니었어요.'}")
    if with_window:
        window = components.stop_window()
        if not window.ok:
            ok = False
            say(f"문제: 창: pid {', '.join(map(str, window.survivors))}를 끝내지 못했어요. 창을 닫거나 작업 관리자에서 끝내 주세요.")
        else:
            say(f"창: {'껐어요.' if window.stopped else '열려 있지 않았어요.'}")
    return ok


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
    say(f"화면: {'빌드됨' if ui_build.is_built() else '빌드 안 됨(`whatever-log install`이 빌드합니다)'}")
    link: Path = shortcuts.start_menu_dir() / shortcuts.SHORTCUT_NAME
    say(f"시작 메뉴 바로가기: {'있음' if link.exists() else '없음'}")
    registered = url_protocol.registered_command()
    protocol = "등록 안 됨" if registered is None else "등록됨" if registered == protocol_command() else f"다른 설치본({registered})"
    say(f"알림에서 열기(whatever-log://): {protocol}")
    say(f"버전: {paths.version()}")
    folder = paths.data_dir()
    say(f"데이터 폴더: {folder if folder is not None else '앱 폴더 안(개발용 저장소)'}")
    say(f"파이썬: {sys.executable}")
