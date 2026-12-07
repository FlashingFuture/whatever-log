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
    monkeypatch.setattr("launcher.commands.url_protocol", fake)
    return fake
