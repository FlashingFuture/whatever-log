from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def protocol_registry(monkeypatch):
    """`whatever-log://` 등록(url_protocol)을 가짜로 바꾼다 — install·uninstall·status 시험이 이 PC의 실제 레지스트리(HKCU)를 건드리지 않게.

    처음에는 등록이 없는 상태다. 등록을 보는 시험은 이 픽스처를 받아 `registered_command.return_value`를 바꾸거나 호출을 확인한다.
    """
    fake = MagicMock()
    fake.registered_command.return_value = None
    fake.protocol_command.side_effect = lambda base: f'{base} "%1"'
    for module in ("commands", "removal", "status"):
        monkeypatch.setattr(f"launcher.{module}.url_protocol", fake)
    return fake


@pytest.fixture(autouse=True)
def notification_name(monkeypatch):
    """알림 앱 이름 등록(notifier.toast)을 가짜로 바꾼다 — uninstall 시험이 이 PC의 실제 레지스트리(HKCU)를 건드리지 않게. 처음에는 등록이 있는 상태다."""
    fake = MagicMock()
    fake.unregister_app_id.return_value = True
    monkeypatch.setattr("launcher.removal.toast", fake)
    return fake


@pytest.fixture(autouse=True)
def window_processes(monkeypatch):
    """창·hub 끄기를 가짜로 바꾼다 — 시험이 이 가상환경으로 떠 있는 실제 창(개발 중인 앱)을 끄지 않게. 처음에는 끌 것이 없는 상태다."""
    from launcher import components

    fake = MagicMock(return_value=components.StopResult(0, ()))
    monkeypatch.setattr("launcher.components.stop_window", fake)
    return fake
