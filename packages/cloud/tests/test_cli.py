from dataclasses import replace
from datetime import UTC, datetime, timedelta

import keyring.errors
import pytest

import cloud.__main__ as cli
from cloud import Account, InMemoryTokenStore, LoginCancelled, LoginFailed, Session

NOW = datetime(2026, 11, 6, 3, 0, tzinfo=UTC)


def _account(session: Session | None = None) -> Account:
    store = InMemoryTokenStore()
    if session:
        store.save(session)
    return Account(store, now=lambda: NOW)


def test_status_reports_signed_out(capsys) -> None:
    assert cli.main(["status"], account=_account()) == 1
    assert "로그인되어 있지 않습니다" in capsys.readouterr().out


def test_status_shows_the_email_and_expiry_but_never_the_token(capsys) -> None:
    session = Session("secret-token-value", NOW + timedelta(days=30), "a@example.com")

    assert cli.main(["status"], account=_account(session)) == 0

    out = capsys.readouterr().out
    assert "a@example.com" in out and "2026-12-06" in out
    assert "secret-token-value" not in out


def test_logout_clears_the_session_and_revokes_the_server_token(capsys) -> None:
    account = _account(Session("tok"))
    revoked: list[tuple[str, str]] = []

    assert cli.main(["logout"], account=account, revoke=lambda url, token: revoked.append((url, token)) or True) == 0

    assert not account.is_signed_in()
    assert [token for _, token in revoked] == ["tok"]
    assert "서버의 토큰도 폐기했습니다" in capsys.readouterr().out


def test_logout_still_finishes_on_this_pc_when_the_server_is_unreachable(capsys) -> None:
    account = _account(Session("tok"))

    assert cli.main(["logout"], account=account, revoke=lambda url, token: False) == 0

    assert not account.is_signed_in()
    assert "만료 때까지 남습니다" in capsys.readouterr().out


def test_logout_when_signed_out_does_not_call_the_server(capsys) -> None:
    def must_not_call(url, token):
        raise AssertionError("로그인되어 있지 않으면 서버를 부르지 않는다")

    assert cli.main(["logout"], account=_account(), revoke=must_not_call) == 0
    assert "로그인되어 있지 않습니다" in capsys.readouterr().out


def test_login_stores_the_session_on_success(monkeypatch, capsys) -> None:
    session = Session("tok", NOW + timedelta(days=30), "a@example.com")
    monkeypatch.setattr(cli, "sign_in_with_google", lambda config, **kwargs: session)
    account = _account()

    assert cli.main(["login"], account=account) == 0

    assert account.require_session() == replace(session, provider="google")  # 화면의 로그인과 같이 방식을 적는다
    assert "a@example.com" in capsys.readouterr().out


@pytest.mark.parametrize("error", [LoginCancelled(), LoginFailed("서버에 연결하지 못했습니다.")])
def test_login_failures_keep_the_user_signed_out(monkeypatch, capsys, error) -> None:
    def fail(config, **kwargs):
        raise error

    monkeypatch.setattr(cli, "sign_in_with_google", fail)
    account = _account()

    assert cli.main(["login"], account=account) == 1

    assert not account.is_signed_in()
    assert str(error) in capsys.readouterr().out


def test_unknown_commands_are_rejected() -> None:
    with pytest.raises(SystemExit):
        cli.main(["delete-everything"], account=_account())


class _BrokenStore:
    """자격 증명 관리자를 쓸 수 없는 상태: 저장도 삭제도 실패한다."""

    def load(self) -> Session | None:
        return Session("tok")

    def save(self, session: Session) -> None:
        raise keyring.errors.KeyringError("저장할 수 없음")

    def clear(self) -> None:
        raise keyring.errors.PasswordDeleteError("지울 수 없음")


def test_a_failure_to_store_the_session_is_reported_not_a_traceback(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "sign_in_with_google", lambda config, **kwargs: Session("tok", None, "a@example.com"))

    assert cli.main(["login"], account=Account(_BrokenStore(), now=lambda: NOW)) == 1

    out = capsys.readouterr().out
    assert "저장하지 못했습니다" in out and "로그인했습니다" not in out


def test_a_failure_to_clear_the_session_is_not_reported_as_logged_out(capsys) -> None:
    def must_not_call(url, token):
        raise AssertionError("이 PC에서 지우지 못했으면 서버 토큰은 폐기하지 않는다")

    assert cli.main(["logout"], account=Account(_BrokenStore(), now=lambda: NOW), revoke=must_not_call) == 1

    out = capsys.readouterr().out
    assert "지우지 못했습니다" in out and "로그아웃했습니다" not in out
