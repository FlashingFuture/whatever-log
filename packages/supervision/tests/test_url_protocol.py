from unittest.mock import MagicMock, patch

from supervision import url_protocol


def test_registering_writes_the_scheme_and_the_open_command_under_the_users_classes() -> None:
    with patch("supervision.url_protocol.winreg") as winreg:
        winreg.CreateKeyEx.return_value.__enter__.return_value = MagicMock()
        url_protocol.register('"C:\app\pythonw.exe" -m launcher open "%1"')

    keys = [call.args[1] for call in winreg.CreateKeyEx.call_args_list]
    assert keys == [r"Software\Classes\whatever-log", r"Software\Classes\whatever-log\shell\open\command"]
    values = [(call.args[1], call.args[4]) for call in winreg.SetValueEx.call_args_list]
    assert ("URL Protocol", "") in values
    assert ("", '"C:\app\pythonw.exe" -m launcher open "%1"') in values


def test_the_registered_command_is_read_back_or_none() -> None:
    with patch("supervision.url_protocol.winreg") as winreg:
        winreg.QueryValueEx.return_value = ("cmd", 1)
        assert url_protocol.registered_command() == "cmd"
        winreg.OpenKey.side_effect = FileNotFoundError
        assert url_protocol.registered_command() is None


def test_unregistering_deletes_from_the_innermost_key_and_ignores_missing_ones() -> None:
    with patch("supervision.url_protocol.winreg") as winreg:
        winreg.DeleteKey.side_effect = [None, FileNotFoundError, None, None]
        url_protocol.unregister()

    paths = [call.args[1] for call in winreg.DeleteKey.call_args_list]
    assert paths[0].endswith(r"\shell\open\command") and paths[-1] == r"Software\Classes\whatever-log"


def test_the_protocol_command_leaves_a_slot_for_the_address() -> None:
    assert url_protocol.protocol_command("run") == 'run "%1"'
