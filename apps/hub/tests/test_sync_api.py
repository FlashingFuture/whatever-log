import dataclasses
import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import cloud
import keyring
import keyring.backend
import keyring.errors
import pytest
from cloud import GoalConflict, MailRefused, MailSubscription, ProgressResult, RemoteGoal, ServerUnreachable
from goals import META_SYNC_ENABLED, GoalStore
from goals.store.reports import ReportStore
from goals.store.sync import SyncStore

from hub.__main__ import _Handler
from hub.account_service import AccountService
from hub.cloud_ports import AccountPort, AccountUnavailable, CloudPorts, DevicePort, MailPort, SyncPort, SyncProblem
from hub.cloud_adapter import create_cloud_ports

UI_ORIGIN = "http://127.0.0.1:5173"
EMAIL = "a@example.com"

class _RoleView:
    """test_account.py의 _RoleView와 같다(시험 파일끼리 import하지 않는다)."""

    def __init__(self, fake, port: type) -> None:
        self._fake = fake
        self._names = {name for name in vars(port) if not name.startswith("_")}

    def __getattr__(self, name: str):
        if name not in self._names:
            raise AttributeError(name)
        return getattr(self._fake, name)


def every_role(port) -> CloudPorts:
    """가짜 하나가 네 역할을 맡되, 칸마다 그 역할의 메서드만 보인다."""
    return CloudPorts(
        account=_RoleView(port, AccountPort), sync=_RoleView(port, SyncPort), devices=_RoleView(port, DevicePort), mail=_RoleView(port, MailPort)
    )



class MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], str] = {}
        self.fail_delete = False

    def get_password(self, service, username):
        return self.items.get((service, username))

    def set_password(self, service, username, password):
        self.items[(service, username)] = password

    def delete_password(self, service, username):
        if self.fail_delete:
            raise keyring.errors.PasswordDeleteError("잠금")
        self.items.pop((service, username), None)


class FakeApi:
    """cloud.ServerApi 가짜(서버의 목표 목록을 메모리에 둔다)."""

    goals: dict[str, RemoteGoal] = {}
    fail: Exception | None = None
    created: list[tuple[str, str]] = []
    tokens: list[str] = []
    calls: list[str] = []

    def __init__(self, url: str, token: str) -> None:
        FakeApi.tokens.append(token)

    def list_goals(self):
        FakeApi.calls.append("list_goals")
        if FakeApi.fail:
            raise FakeApi.fail
        return list(FakeApi.goals.values())

    def put_goal(self, goal_id, *, name, daily_target_minutes, weekdays, base_revision, start_date=None, end_date=None):
        if FakeApi.fail:
            raise FakeApi.fail
        if any(goal.name == name for goal in FakeApi.goals.values() if not goal.deleted):
            raise GoalConflict("duplicate_name", "같은 이름", None)
        goal = RemoteGoal(goal_id, False, 1, "t", name, daily_target_minutes, frozenset(weekdays), start_date, end_date)
        FakeApi.goals[goal_id] = goal
        FakeApi.created.append((goal_id, name))
        return goal

    def delete_goal(self, goal_id):
        return True

    devices: list = []
    deleted_devices: list[str] = []
    account_deleted = False

    def list_devices(self):
        FakeApi.calls.append("list_devices")
        if FakeApi.fail:
            raise FakeApi.fail
        return list(FakeApi.devices)

    renamed: list[tuple[str, str | None]] = []

    def rename_device(self, device_id, name):
        FakeApi.calls.append("rename_device")
        if FakeApi.fail:
            raise FakeApi.fail
        found = next((d for d in FakeApi.devices if d.device_id == device_id), None)
        if found is None:
            raise cloud.ServerError(404, "not_found", "없거나 지운 기기입니다.")
        FakeApi.renamed.append((device_id, name))
        return dataclasses.replace(found, name=name)

    def delete_device(self, device_id):
        FakeApi.calls.append("delete_device")
        if FakeApi.fail:
            raise FakeApi.fail
        FakeApi.deleted_devices.append(device_id)

    def delete_account(self):
        FakeApi.calls.append("delete_account")
        if FakeApi.fail:
            raise FakeApi.fail
        FakeApi.account_deleted = True

    def put_progress(self, device_id, entries):
        return ProgressResult(0, ())

    # --- 보고서 메일 구독 ---
    mail: MailSubscription | None = None
    mail_daily = True
    mail_refuse: MailRefused | None = None
    mail_puts: list[dict] = []
    test_mails = 0

    def _mail_fail(self):
        if FakeApi.fail:
            raise FakeApi.fail
        if FakeApi.mail_refuse:
            raise FakeApi.mail_refuse

    def get_mail_subscription(self):
        self._mail_fail()
        return FakeApi.mail, FakeApi.mail_daily

    def put_mail_subscription(self, **fields):
        self._mail_fail()
        FakeApi.mail_puts.append(fields)
        created = FakeApi.mail is None
        FakeApi.mail = MailSubscription(
            fields["goal_id"], fields["frequency"], fields["weekday"], fields["day_of_month"],
            fields["send_time"], fields["timezone"], "active", None, "t", "t",
        )
        return FakeApi.mail, created, "sent"

    def set_mail_subscription_status(self, status):
        self._mail_fail()
        old = FakeApi.mail
        FakeApi.mail = MailSubscription(
            old.goal_id, old.frequency, old.weekday, old.day_of_month, old.send_time, old.timezone, status, None, "t", "t"
        )
        return FakeApi.mail

    def delete_mail_subscription(self):
        self._mail_fail()
        existed, FakeApi.mail = FakeApi.mail is not None, None
        return existed

    def send_test_mail(self):
        self._mail_fail()
        FakeApi.test_mails += 1
        return {"to": "a***@example.com", "mode": "domain"}

    def remove_progress(self, device_id, keys):
        return 0

    days: list = []  # cloud.DayProgress들(서버가 합산한 (목표, 날짜))
    progress_requests: list[tuple[str, str]] = []

    def get_progress(self, start, end):
        FakeApi.calls.append("get_progress")
        FakeApi.progress_requests.append((start, end))
        if FakeApi.fail:
            raise FakeApi.fail
        return list(FakeApi.days)


LOGIN_ATTEMPTED = threading.Event()


def _no_real_login(provider_id, config, **options):
    """진짜 `cloud.sign_in` 대신: 기본 브라우저로 Google 로그인 페이지를 열지 않고, 사용자가 취소한 것처럼 끝낸다."""
    LOGIN_ATTEMPTED.set()
    raise cloud.LoginCancelled


@pytest.fixture
def sync_server(tmp_path, monkeypatch):
    """실제 어댑터(cloud·goalsync)에 가짜 ServerApi를 단 hub 서버와, 로그인한 세션. 로그인 시작은 브라우저를 열지 않는 가짜다."""
    previous = keyring.get_keyring()
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    backend.set_password("whatever.log", "session", json.dumps({"token": "secret-token", "expires_at": None, "email": "a@example.com"}))
    FakeApi.goals, FakeApi.fail, FakeApi.created, FakeApi.tokens, FakeApi.calls = {}, None, [], [], []
    FakeApi.devices, FakeApi.deleted_devices, FakeApi.account_deleted = [], [], False
    FakeApi.renamed = []
    FakeApi.days, FakeApi.progress_requests = [], []
    FakeApi.mail, FakeApi.mail_daily, FakeApi.mail_refuse, FakeApi.mail_puts, FakeApi.test_mails = None, True, None, [], 0
    monkeypatch.setattr(cloud, "ServerApi", FakeApi)
    monkeypatch.setattr(cloud, "sign_in", _no_real_login)
    LOGIN_ATTEMPTED.clear()

    goals_db = tmp_path / "goals.db"
    saved = (_Handler.account, _Handler.goals_db_path, _Handler.allowed_origins, _Handler.sync_db_path)
    _Handler.sync_db_path = tmp_path / "sync.db"
    _Handler.account = AccountService(create_cloud_ports)
    _Handler.goals_db_path = goals_db
    _Handler.allowed_origins = frozenset({UI_ORIGIN})
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        yield server.server_port, goals_db, backend
    finally:
        server.shutdown()
        server.server_close()
        _Handler.account, _Handler.goals_db_path, _Handler.allowed_origins, _Handler.sync_db_path = saved
        keyring.set_keyring(previous)


def _session(port) -> str:
    """지금 로그인의 세션 키(화면이 계획·목록·상태에서 받아 되돌려 보내는 값)."""
    return call(port, "GET", "/api/account")[1]["session"]


def call(port, method, path, body=None, *, origin=UI_ORIGIN, host=None, content_type="application/json"):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {}
    payload = None
    if origin is not None:
        headers["Origin"] = origin
    if host is not None:
        headers["Host"] = host
    if body is not None:
        payload = json.dumps(body)
        headers["Content-Type"] = content_type
    connection.request(method, path, body=payload, headers=headers)
    response = connection.getresponse()
    raw = response.read()
    connection.close()
    return response.status, (json.loads(raw) if raw else None)


def _local_goal(goals_db, name="공부", processes=("Code.exe",)):
    with GoalStore(goals_db) as store:
        return store.create(name=name, daily_target_minutes=120, weekdays=[0, 1, 2], processes=list(processes))


def test_the_plan_lists_what_would_go_out_and_never_the_process_links(sync_server) -> None:
    port, goals_db, _ = sync_server
    _local_goal(goals_db)
    FakeApi.goals["r-1"] = RemoteGoal("r-1", False, 3, "t", "독서", 30, frozenset({5, 6}))

    status, plan = call(port, "GET", "/api/sync/plan")

    assert status == 200 and plan["email"] == "a@example.com" and plan["enabled"] is False
    kinds = {item["kind"]: item for item in plan["items"]}
    assert kinds["upload"]["name"] == "공부" and kinds["upload"]["weekdays"] == [0, 1, 2]
    assert kinds["download"]["name"] == "독서"
    assert "Code.exe" not in json.dumps(plan) and "secret-token" not in json.dumps(plan)
    assert set(kinds["upload"]) == {
        "key", "kind", "name", "daily_target_minutes", "weekdays",
        "local_daily_target_minutes", "local_weekdays", "declined",
        "start_date", "end_date", "local_start_date", "local_end_date",
    }  # fmt: skip


def test_the_plan_uses_the_session_token_for_the_server(sync_server) -> None:
    port, _, _ = sync_server

    call(port, "GET", "/api/sync/plan")

    assert FakeApi.tokens == ["secret-token"]


def test_applying_only_what_the_user_checked(sync_server) -> None:
    port, goals_db, _ = sync_server
    keep = _local_goal(goals_db, "공부")
    other = _local_goal(goals_db, "운동", processes=("chrome.exe",))
    _, plan = call(port, "GET", "/api/sync/plan")
    upload_keys = {item["name"]: item["key"] for item in plan["items"]}

    status, result = call(port, "POST", "/api/sync/apply", {"session": _session(port), "email": "a@example.com", "accepted": [upload_keys["공부"]]})

    assert status == 200
    assert (result["uploaded"], result["kept_local"], result["errors"]) == (1, 1, [])
    assert [name for _, name in FakeApi.created] == ["공부"]  # 체크하지 않은 목표는 올라가지 않았다
    with GoalStore(goals_db) as store:
        links = {link.goal_id: link for link in store.sync.links()}
        assert links[keep.id].remote_id is not None and links[other.id].state == "local_only"
        assert store.sync.get_meta(META_SYNC_ENABLED) == "1"
        assert store.get(keep.id).processes == ("Code.exe",)  # 프로세스 연결은 그대로


def test_downloading_a_server_goal_creates_it_here_without_process_links(sync_server) -> None:
    port, goals_db, _ = sync_server
    FakeApi.goals["r-1"] = RemoteGoal("r-1", False, 3, "t", "독서", 30, frozenset({5, 6}))
    _, plan = call(port, "GET", "/api/sync/plan")

    status, result = call(port, "POST", "/api/sync/apply", {"session": _session(port), "email": "a@example.com", "accepted": [plan["items"][0]["key"]]})

    assert status == 200 and result["downloaded"] == 1
    with GoalStore(goals_db) as store:
        (goal,) = store.list_goals()
        assert (goal.name, goal.processes, goal.sites) == ("독서", (), ())


def test_a_name_taken_after_the_plan_was_shown_becomes_a_merge_not_an_error(sync_server) -> None:
    port, goals_db, _ = sync_server
    _local_goal(goals_db, "공부")
    _, plan = call(port, "GET", "/api/sync/plan")
    FakeApi.goals["r-x"] = RemoteGoal("r-x", False, 1, "t", "공부", 10, frozenset({0}))  # 그 사이 다른 기기가 같은 이름을 만들었다

    status, result = call(port, "POST", "/api/sync/apply", {"session": _session(port), "email": "a@example.com", "accepted": [plan["items"][0]["key"]]})

    # 다시 읽은 계획에서는 같은 이름이라 합치기가 되므로 오류 없이 합쳐진다(두 기기가 같은 목표를 쓰게 된다).
    assert status == 200 and result["merged"] == 1 and result["errors"] == []


@pytest.mark.parametrize("failure", [ServerUnreachable(), cloud.ServerError(500, "internal_error", "서버 오류")])
def test_server_trouble_is_a_503_with_a_user_sentence(sync_server, failure) -> None:
    port, goals_db, _ = sync_server
    _local_goal(goals_db)
    FakeApi.fail = failure

    plan_status, plan_body = call(port, "GET", "/api/sync/plan")
    apply_status, apply_body = call(port, "POST", "/api/sync/apply", {"session": _session(port), "email": "a@example.com", "accepted": []})

    assert plan_status == apply_status == 503
    assert plan_body["error"]["code"] == "unavailable" and plan_body["error"]["message"]
    assert "secret-token" not in json.dumps([plan_body, apply_body])


def test_an_expired_token_asks_the_user_to_log_in_again(sync_server) -> None:
    port, _, _ = sync_server
    FakeApi.fail = cloud.NotAuthorized()

    status, body = call(port, "GET", "/api/sync/plan")

    assert status == 409 and "다시 로그인" in body["error"]["message"]


def test_signed_out_users_get_a_login_required_answer_and_nothing_is_sent(sync_server) -> None:
    port, goals_db, backend = sync_server
    backend.items.clear()
    _local_goal(goals_db)

    assert call(port, "GET", "/api/sync/plan")[0] == 409
    assert call(port, "POST", "/api/sync/apply", {"session": _session(port), "email": "a@example.com", "accepted": []})[0] == 409
    assert FakeApi.tokens == [] and FakeApi.created == []


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"email": "a@example.com", "session": "S", "accepted": "all"},
        {"email": "a@example.com", "session": "S", "accepted": [1]},
        {"email": "a@example.com", "session": "S", "accepted": [""]},
        {"email": "a@example.com", "session": "S", "accepted": ["x" * 101]},
        {"email": "a@example.com", "session": "S", "accepted": ["a"] * 101},
        {"email": "a@example.com", "session": "S", "accepted": [], "extra": 1},
        {"accepted": []},
        {"email": "a@example.com", "accepted": []},  # session이 없다
        {"session": "S", "accepted": []},  # email이 없다
        {"email": 5, "session": "S", "accepted": []},
        {"email": "a@example.com", "session": 5, "accepted": []},
        {"email": "x" * 321, "session": "S", "accepted": []},
        {"email": "a@example.com", "session": "s" * 65, "accepted": []},
    ],
)
def test_invalid_apply_bodies_are_400(sync_server, body) -> None:
    port, goals_db, _ = sync_server
    _local_goal(goals_db)
    body = {key: (_session(port) if value == "S" else value) for key, value in body.items()}

    assert call(port, "POST", "/api/sync/apply", body)[0] == 400
    assert FakeApi.created == []


@pytest.mark.parametrize("origin", [None, "http://evil.example", "http://127.0.0.1:5174"])
def test_apply_needs_the_exact_ui_origin(sync_server, origin) -> None:
    port, goals_db, _ = sync_server
    _local_goal(goals_db)

    assert call(port, "POST", "/api/sync/apply", {"session": _session(port), "email": "a@example.com", "accepted": []}, origin=origin)[0] == 403
    assert FakeApi.created == []


def test_apply_rejects_a_foreign_host_and_a_non_json_body(sync_server) -> None:
    port, _, _ = sync_server

    assert call(port, "POST", "/api/sync/apply", {"session": _session(port), "email": "a@example.com", "accepted": []}, host="evil.example")[0] == 403
    assert call(port, "POST", "/api/sync/apply", {"session": _session(port), "email": "a@example.com", "accepted": []}, content_type="text/plain")[0] == 415


def test_reading_the_plan_from_a_foreign_host_is_refused(sync_server) -> None:
    port, _, _ = sync_server

    assert call(port, "GET", "/api/sync/plan", host="evil.example")[0] == 403


def test_without_cloud_the_sync_endpoints_answer_503_and_nothing_else_breaks(sync_server) -> None:
    port, _, _ = sync_server

    def broken():
        raise AccountUnavailable

    _Handler.account = AccountService(broken)

    assert call(port, "GET", "/api/sync/plan")[0] == 503
    assert call(port, "POST", "/api/sync/apply", {"session": _session(port), "email": "a@example.com", "accepted": []})[0] == 503
    assert call(port, "GET", "/api/goals")[0] == 200  # 목표 기능은 그대로


def test_a_second_apply_while_one_is_running_is_409() -> None:
    entered = threading.Event()
    release = threading.Event()

    class SlowPort:
        def providers(self):
            return ()

        def current(self):
            return None

        def sync_apply(self, goals_db, accepted, email, session):
            entered.set()
            release.wait(5)
            return {}

    service = AccountService(lambda: every_role(SlowPort()))
    first = threading.Thread(target=lambda: service.sync_apply(None, [], None, None))
    first.start()
    assert entered.wait(2)

    from hub.cloud_ports import SyncBusy

    with pytest.raises(SyncBusy):
        service.sync_apply(None, [], None, None)
    release.set()
    first.join()
    service.sync_apply(None, [], None, None)  # 끝난 뒤에는 다시 받는다


def test_sync_problem_carries_a_user_sentence() -> None:
    problem = SyncProblem("서버에 연결하지 못했습니다.", signed_out=False)

    assert problem.message == "서버에 연결하지 못했습니다." and problem.signed_out is False


def test_a_plan_confirmed_for_one_account_is_never_applied_to_another(sync_server) -> None:
    port, goals_db, backend = sync_server
    _local_goal(goals_db)
    _, plan = call(port, "GET", "/api/sync/plan")
    key = plan["items"][0]["key"]
    # 확인 창을 연 사이에 다른 계정으로 로그인했다
    backend.set_password(
        "whatever.log", "session", json.dumps({"token": "tok-b", "expires_at": None, "email": "b@example.com"})
    )

    status, body = call(port, "POST", "/api/sync/apply", {"email": plan["email"], "session": plan["session"], "accepted": [key]})

    assert status == 503 and "계정이 바뀌었어요" in body["error"]["message"]
    assert FakeApi.created == [] and FakeApi.calls == ["list_goals"]  # 계획 때의 한 번뿐 — 적용 때는 서버를 부르지 않았다
    with GoalStore(goals_db) as store:
        assert store.sync.get_meta(META_SYNC_ENABLED) is None  # 아무것도 켜지지 않았다


def test_a_token_the_server_rejects_is_forgotten_so_the_login_button_shows(sync_server) -> None:
    port, _, backend = sync_server
    FakeApi.fail = cloud.NotAuthorized()

    status, _ = call(port, "GET", "/api/sync/plan")

    assert status == 409
    assert backend.items == {}  # 이 PC의 로그인 정보가 지워졌다
    assert call(port, "GET", "/api/account")[1]["signed_in"] is False


def test_a_bad_server_address_is_a_clear_message_not_a_crash(sync_server, monkeypatch) -> None:
    port, _, _ = sync_server
    monkeypatch.setenv("WHATEVER_LOG_SERVER_URL", "ftp://nope")

    status, body = call(port, "GET", "/api/sync/plan")

    assert status == 503 and "서버 주소" in body["error"]["message"]


# --- 동기화 상태 / 기기 목록 / 계정 삭제 ---

DEVICE_A = "00000000-0000-4000-8000-00000000000a"
DEVICE_B = "00000000-0000-4000-8000-00000000000b"


def _record(goals_db, **kwargs):
    from goals import sync_status

    with GoalStore(goals_db) as store:
        return sync_status.record(store, **kwargs)


def test_the_sync_status_is_off_until_the_user_turns_sync_on(sync_server) -> None:
    port, goals_db, _ = sync_server

    status, body = call(port, "GET", "/api/sync/status")

    assert status == 200 and body["enabled"] is False and body["state"] == "off"


def test_the_sync_status_reports_waiting_ok_error_and_a_silent_agent(sync_server) -> None:
    from datetime import UTC, datetime, timedelta

    port, goals_db, _ = sync_server
    with GoalStore(goals_db) as store:
        store.sync.set_meta(META_SYNC_ENABLED, "1")
    assert call(port, "GET", "/api/sync/status")[1]["state"] == "waiting"

    now = datetime.now(UTC)
    _record(goals_db, result="ok", problems=0, interval=300, now=now)
    ok = call(port, "GET", "/api/sync/status")[1]
    assert ok["state"] == "ok" and ok["last_success_at"] == ok["last_attempt_at"]

    _record(goals_db, result="unreachable", problems=0, interval=300, now=now)
    failed = call(port, "GET", "/api/sync/status")[1]
    assert (failed["state"], failed["result"]) == ("error", "unreachable") and failed["last_success_at"]

    _record(goals_db, result="ok", problems=0, interval=300, now=now - timedelta(hours=2))
    assert call(port, "GET", "/api/sync/status")[1]["state"] == "stale"


def test_a_missing_login_recorded_before_hub_knew_of_the_login_is_pending(sync_server) -> None:
    """hub가 로그인을 알게 된 때(로그인을 마친 때, 아니면 hub가 뜬 때)보다 앞선 "로그인 안 됨"은 로그인 전 주기의 기록이다."""
    from datetime import UTC, datetime, timedelta

    port, goals_db, _ = sync_server
    with GoalStore(goals_db) as store:
        store.sync.set_meta(META_SYNC_ENABLED, "1")

    _record(goals_db, result="signed_out", problems=0, interval=300, now=datetime.now(UTC) - timedelta(minutes=2))
    assert call(port, "GET", "/api/sync/status")[1]["state"] == "pending"

    _record(goals_db, result="signed_out", problems=0, interval=300, now=datetime.now(UTC) + timedelta(seconds=1))
    assert call(port, "GET", "/api/sync/status")[1]["state"] == "error"


def test_the_sync_status_needs_no_login_and_never_calls_the_server(sync_server) -> None:
    port, goals_db, backend = sync_server
    backend.items.clear()

    assert call(port, "GET", "/api/sync/status")[0] == 200
    assert FakeApi.calls == [] and FakeApi.tokens == []


def test_the_sync_status_has_only_counts_kinds_and_times(sync_server) -> None:
    port, goals_db, _ = sync_server
    with GoalStore(goals_db) as store:
        store.sync.set_meta(META_SYNC_ENABLED, "1")
    _record(goals_db, result="ok", problems=2, interval=300)

    body = call(port, "GET", "/api/sync/status")[1]

    assert set(body) == {"enabled", "state", "result", "last_attempt_at", "last_success_at", "problems", "interval_seconds"}


def test_the_sync_status_is_readable_even_without_the_account_feature(sync_server) -> None:
    port, _, _ = sync_server

    def broken():
        raise AccountUnavailable

    _Handler.account = AccountService(broken)

    assert call(port, "GET", "/api/sync/status")[0] == 200


def _device(device_id, *, name=None, reappeared_at=None, rows=3, kind="windows"):
    from cloud import DeviceInfo

    return DeviceInfo(
        device_id, kind, name, "2026-11-01T00:00:00.000Z", "2026-11-06T03:05:00.000Z", reappeared_at, "2026-11-06T03:00:00.000Z", rows
    )


def _rename(port, device_id, name, *, email=EMAIL, session=None, **kwargs):
    return call(port, "PUT", f"/api/devices/{device_id}/name", {"name": name, "email": email, "session": session or _session(port)}, **kwargs)


def test_a_device_can_be_named_and_the_name_cleared_including_this_pcs_own(sync_server, tmp_path) -> None:
    from goalsync import SyncState

    port, _, _ = sync_server
    with SyncState(tmp_path / "sync.db") as state:
        mine = state.device_id()
    FakeApi.devices = [_device(DEVICE_A), _device(mine)]

    status, body = _rename(port, DEVICE_A, "회사 PC")
    assert status == 200 and body["name"] == "회사 PC" and body["is_this_device"] is False
    assert _rename(port, mine, "집 PC")[1]["is_this_device"] is True
    assert _rename(port, DEVICE_A, None)[0] == 200

    assert FakeApi.renamed == [(DEVICE_A, "회사 PC"), (mine, "집 PC"), (DEVICE_A, None)]


@pytest.mark.parametrize("name", ["", " 공백", "줄\n바꿈", "가" * 31, "e\u0301", 3])
def test_a_device_name_that_breaks_the_rules_is_refused_before_the_server(sync_server, name) -> None:
    port, _, _ = sync_server
    FakeApi.devices = [_device(DEVICE_A)]

    status, body = _rename(port, DEVICE_A, name)

    assert status == 400 and body["error"]["fields"][0]["field"] == "name"
    assert "1~30자" in body["error"]["fields"][0]["message"]
    assert FakeApi.renamed == []


def test_renaming_needs_the_same_login_the_exact_fields_and_the_ui_origin(sync_server) -> None:
    port, _, backend = sync_server
    FakeApi.devices = [_device(DEVICE_A)]

    assert _rename(port, DEVICE_A, "PC", origin="http://evil.example")[0] == 403
    assert call(port, "PUT", f"/api/devices/{DEVICE_A}/name", {"name": "PC"})[0] == 400  # 로그인 칸이 없다
    session = _session(port)
    backend.set_password("whatever.log", "session", json.dumps({"token": "tok-b", "expires_at": None, "email": "b@example.com"}))
    status, body = _rename(port, DEVICE_A, "PC", session=session)
    assert status == 503 and "계정이 바뀌었어요" in body["error"]["message"]
    assert FakeApi.renamed == []


def test_renaming_a_device_deleted_meanwhile_says_so(sync_server) -> None:
    port, _, _ = sync_server
    FakeApi.devices = []

    status, body = _rename(port, DEVICE_A, "PC")

    assert status == 503 and "그새 지워졌어요" in body["error"]["message"]


def test_the_device_list_marks_this_pc_by_the_agents_device_id(sync_server, tmp_path) -> None:
    from goalsync import SyncState

    port, _, _ = sync_server
    with SyncState(tmp_path / "sync.db") as state:
        mine = state.device_id()
    FakeApi.devices = [_device(DEVICE_A, name="회사 PC", reappeared_at="2026-11-06T04:00:00.000Z"), _device(mine, rows=9)]

    status, body = call(port, "GET", "/api/devices")

    assert status == 200
    assert [(d["device_id"], d["is_this_device"]) for d in body["devices"]] == [(DEVICE_A, False), (mine, True)]
    assert body["devices"][0] == {
        "device_id": DEVICE_A,
        "kind": "windows",
        "name": "회사 PC",
        "first_seen_at": "2026-11-01T00:00:00.000Z",
        "last_seen_at": "2026-11-06T03:05:00.000Z",
        "reappeared_at": "2026-11-06T04:00:00.000Z",
        "last_sent_at": "2026-11-06T03:00:00.000Z",
        "rows": 3,
        "is_this_device": False,
    }


def test_no_device_is_marked_as_this_pc_before_the_agent_has_ever_run(sync_server) -> None:
    port, _, _ = sync_server
    FakeApi.devices = [_device(DEVICE_A)]

    assert call(port, "GET", "/api/devices")[1]["devices"][0]["is_this_device"] is False


def test_a_device_can_be_deleted_but_not_this_pcs_own(sync_server, tmp_path) -> None:
    from goalsync import SyncState

    port, _, _ = sync_server
    with SyncState(tmp_path / "sync.db") as state:
        mine = state.device_id()

    assert call(port, "DELETE", f"/api/devices/{DEVICE_A}?email={EMAIL}&session={_session(port)}")[0] == 204
    refused = call(port, "DELETE", f"/api/devices/{mine}?email={EMAIL}&session={_session(port)}")

    assert FakeApi.deleted_devices == [DEVICE_A]
    assert refused[0] == 503 and "이 기기" in refused[1]["error"]["message"]


@pytest.mark.parametrize("path", ["/api/devices/not-a-uuid", "/api/devices/", "/api/devices/00000000-0000-4000-8000-00000000000a/x"])
def test_malformed_device_paths_are_404(sync_server, path) -> None:
    port, _, _ = sync_server

    assert call(port, "DELETE", path + f"?email={EMAIL}&session={_session(port)}")[0] == 404
    assert FakeApi.deleted_devices == []


def test_device_deletion_needs_the_exact_origin_and_no_body(sync_server) -> None:
    port, _, _ = sync_server

    assert call(port, "DELETE", f"/api/devices/{DEVICE_A}?email={EMAIL}&session={_session(port)}", origin="http://evil.example")[0] == 403
    assert call(port, "DELETE", f"/api/devices/{DEVICE_A}?email={EMAIL}&session={_session(port)}", origin=None)[0] == 403
    assert call(port, "DELETE", f"/api/devices/{DEVICE_A}?email={EMAIL}&session={_session(port)}", {"x": 1})[0] == 400
    assert FakeApi.deleted_devices == []


def test_device_endpoints_report_server_trouble_and_expired_logins(sync_server) -> None:
    port, _, backend = sync_server
    FakeApi.fail = ServerUnreachable()
    assert call(port, "GET", "/api/devices")[0] == 503
    assert call(port, "DELETE", f"/api/devices/{DEVICE_A}?email={EMAIL}&session={_session(port)}")[0] == 503

    FakeApi.fail = cloud.NotAuthorized()
    assert call(port, "GET", "/api/devices")[0] == 409
    assert backend.items == {}  # 거부된 토큰은 지워진다


def _delete_account(port, email=EMAIL, session=None, **kwargs):
    return call(port, "POST", "/api/account/delete", {"email": email, "session": session or _session(port)}, **kwargs)


def test_deleting_the_account_removes_the_server_data_then_cleans_this_pc(sync_server) -> None:
    port, goals_db, backend = sync_server
    goal = _local_goal(goals_db)
    with GoalStore(goals_db) as store:
        store.sync.link_remote(goal.id, "r-1", 2)
        store.sync.set_meta(META_SYNC_ENABLED, "1")
        store.sync.set_meta("account_email", EMAIL)

    status, body = _delete_account(port)

    assert status == 200 and FakeApi.account_deleted is True
    assert (body["deleted_on_server"], body["signed_out"], body["connections_cleared"]) == (True, True, True)
    assert body["signed_in"] is False and backend.items == {}  # 로그인 정보가 지워졌다
    with GoalStore(goals_db) as store:
        link = store.sync.links()[0]
        assert (link.remote_id, link.state) == (None, "ask")  # 서버 연결은 끊겼지만
        assert store.get(goal.id).processes == ("Code.exe",)  # 목표와 프로세스 연결은 이 PC에 그대로 있다
        assert store.sync.get_meta(META_SYNC_ENABLED) is None


def _linked_and_enabled(goals_db):
    goal = _local_goal(goals_db)
    with GoalStore(goals_db) as store:
        store.sync.link_remote(goal.id, "r-1", 2)
        store.sync.set_meta(META_SYNC_ENABLED, "1")


def test_when_the_server_refuses_to_delete_this_pc_is_left_exactly_as_it_was(sync_server) -> None:
    port, goals_db, backend = sync_server
    _linked_and_enabled(goals_db)
    FakeApi.fail = cloud.ServerError(500, "internal_error", "서버 오류")

    status, body = _delete_account(port)

    assert status == 503 and body["error"]["message"]  # 서버가 거부했다 — 지워지지 않았다고 말할 수 있다
    assert backend.items != {}  # 계정은 남아 있으니 로그인 정보도 그대로다(지울 방법을 잃지 않는다)
    with GoalStore(goals_db) as store:
        assert store.sync.links()[0].remote_id == "r-1" and store.sync.get_meta(META_SYNC_ENABLED) == "1"


def test_when_the_answer_is_lost_the_outcome_is_reported_as_unknown_and_this_pc_is_left_alone(sync_server) -> None:
    port, goals_db, backend = sync_server
    _linked_and_enabled(goals_db)
    FakeApi.fail = ServerUnreachable()  # 요청은 보냈지만 응답을 받지 못했다 — 서버가 이미 지웠을 수 있다

    status, body = _delete_account(port)

    assert status == 504  # "연결하지 못했다"가 아니라 "결과를 알 수 없다"
    message = body["error"]["message"]
    assert "지워졌는지 확인하지 못했어요" in message and "다시 시도해 주세요" in message
    # 로그아웃은 삭제의 증거가 아니다 — 토큰이 만료·폐기돼도 로그아웃으로 보인다. 그렇다고 말하면 안 된다.
    assert "지워진 거예요" not in message and "지워졌다고 볼 수 없어요" in message
    assert backend.items != {}  # 단정할 수 없으니 이 PC는 그대로 둔다
    with GoalStore(goals_db) as store:
        assert store.sync.links()[0].remote_id == "r-1"


def test_after_a_lost_answer_the_next_server_call_notices_the_deleted_account(sync_server) -> None:
    port, goals_db, backend = sync_server
    FakeApi.fail = ServerUnreachable()
    assert _delete_account(port)[0] == 504

    FakeApi.fail = cloud.NotAuthorized()  # 서버는 정말로 지웠다 — 이제 토큰이 거부된다
    status, _ = call(port, "GET", "/api/sync/plan")

    assert status == 409 and backend.items == {}  # 그때 이 PC의 로그인 정보가 정리되어 로그인 버튼이 보인다


def test_a_failure_to_read_the_account_after_the_server_deleted_is_still_a_success(sync_server, monkeypatch) -> None:
    port, goals_db, _ = sync_server
    session = _session(port)  # snapshot이 터지기 전에 구해 둔다
    original = _Handler.account.snapshot
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        raise OSError("keyring exploded") if calls["n"] >= 1 else None

    monkeypatch.setattr(_Handler.account, "snapshot", flaky)

    status, body = _delete_account(port, session=session)

    assert status == 200 and body["deleted_on_server"] is True  # 이미 지워진 계정에 503을 보내지 않는다
    # 읽지 못한 것은 단정하지 않는다: 로그인 여부를 응답에 넣지 않고, 화면이 다시 읽도록 state_known을 거짓으로 둔다.
    assert "signed_in" not in body and body["state_known"] is False and original is not None


def test_an_account_confirmed_for_someone_else_is_never_deleted(sync_server) -> None:
    port, _, backend = sync_server

    status, body = _delete_account(port, email="someone-else@example.com")

    assert status == 503 and "계정이 바뀌었어요" in body["error"]["message"]
    assert FakeApi.account_deleted is False and backend.items != {}


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"email": "a@example.com"},  # session이 없다
        {"session": "S"},  # email이 없다
        {"email": 5, "session": "S"},
        {"email": "a@example.com", "session": 5},
        {"email": "a@example.com", "session": ""},
        {"email": "a@example.com", "session": "S", "extra": 1},
        {"email": "x" * 321, "session": "S"},
        {"email": "a@example.com", "session": "s" * 65},
    ],
)
def test_invalid_delete_account_bodies_are_400(sync_server, body) -> None:
    port, _, _ = sync_server
    body = {key: (_session(port) if value == "S" else value) for key, value in body.items()}

    assert call(port, "POST", "/api/account/delete", body)[0] == 400
    assert FakeApi.account_deleted is False


def test_deleting_the_account_needs_the_exact_origin_json_and_a_login(sync_server) -> None:
    port, _, backend = sync_server

    assert _delete_account(port, origin="http://evil.example")[0] == 403
    assert _delete_account(port, origin=None)[0] == 403
    assert _delete_account(port, host="evil.example")[0] == 403
    assert call(port, "POST", "/api/account/delete", {"email": EMAIL, "session": "x"}, content_type="text/plain")[0] == 415
    assert FakeApi.account_deleted is False

    session = _session(port)
    backend.items.clear()
    assert _delete_account(port, session=session)[0] == 409  # 로그인 전
    assert FakeApi.account_deleted is False


def test_an_expired_token_during_account_deletion_clears_the_login_and_says_so(sync_server) -> None:
    port, _, backend = sync_server
    FakeApi.fail = cloud.NotAuthorized()

    status, _ = _delete_account(port)

    assert status == 409 and backend.items == {}


def test_a_failed_local_cleanup_after_the_server_deleted_is_reported_not_hidden(sync_server) -> None:
    port, goals_db, backend = sync_server
    backend.fail_delete = True

    status, body = _delete_account(port)

    assert status == 200 and FakeApi.account_deleted is True
    assert body["deleted_on_server"] is True and body["signed_out"] is False  # 서버에서는 지워졌지만 이 PC는 로그아웃하지 못했다


def test_deleting_the_account_cancels_a_login_in_progress(sync_server) -> None:
    port, _, _ = sync_server
    cancelled: list[bool] = []
    original = _Handler.account.cancel_login
    _Handler.account.cancel_login = lambda: (cancelled.append(True), original())[1]

    _delete_account(port)

    assert cancelled == [True]


# --- 리뷰: 기기 목록과 계정, 이 기기 확인, 삭제 중 로그인 ---


def test_the_device_list_says_which_account_it_belongs_to(sync_server) -> None:
    port, _, _ = sync_server

    assert call(port, "GET", "/api/devices")[1]["email"] == EMAIL


def test_a_device_confirmed_in_one_accounts_list_is_never_deleted_from_another_account(sync_server) -> None:
    port, goals_db, backend = sync_server
    backend.set_password("whatever.log", "session", json.dumps({"token": "tok-b", "expires_at": None, "email": "b@example.com"}))

    status, body = call(port, "DELETE", f"/api/devices/{DEVICE_A}?email={EMAIL}&session={_session(port)}")  # 계정 A의 목록에서 누른 삭제

    assert status == 503 and "계정이 바뀌었어요" in body["error"]["message"]
    assert FakeApi.deleted_devices == []


@pytest.mark.parametrize(
    "query",
    [
        "",
        "?other=1",
        "?email=a@example.com",  # session이 없다
        "?session=S",  # email이 없다
        "?email=a@example.com&email=b@example.com&session=S",
        "?email=a@example.com&session=S&session=S",
        "?email=a@example.com&session=S&x=1",
        "?email=" + "x" * 321 + "&session=S",
        "?email=a@example.com&session=",
        "?email=a@example.com&session=" + "s" * 65,
    ],
)
def test_the_device_delete_needs_exactly_one_email_and_session(sync_server, query) -> None:
    port, _, _ = sync_server
    query = query.replace("session=S", f"session={_session(port)}")

    assert call(port, "DELETE", f"/api/devices/{DEVICE_A}{query}")[0] == 400
    assert FakeApi.deleted_devices == []


def test_this_pc_is_recognized_through_the_shared_goals_db_even_if_the_sync_db_path_differs(sync_server) -> None:
    port, goals_db, _ = sync_server
    with GoalStore(goals_db) as store:
        store.sync.set_meta("device_id", DEVICE_B)  # 에이전트가 goals.db에 알린 이 PC의 기기 ID(sync.db는 hub가 보는 위치에 없다)
    FakeApi.devices = [_device(DEVICE_B), _device(DEVICE_A)]

    devices = call(port, "GET", "/api/devices")[1]["devices"]
    refused = call(port, "DELETE", f"/api/devices/{DEVICE_B}?email={EMAIL}&session={_session(port)}")

    assert {d["device_id"]: d["is_this_device"] for d in devices} == {DEVICE_B: True, DEVICE_A: False}
    assert refused[0] == 503 and "이 기기" in refused[1]["error"]["message"]
    assert FakeApi.deleted_devices == []


def test_when_sync_is_on_but_this_pc_cannot_be_identified_nothing_is_deleted(sync_server) -> None:
    port, goals_db, _ = sync_server
    with GoalStore(goals_db) as store:
        store.sync.set_meta(META_SYNC_ENABLED, "1")  # 켰는데 에이전트가 기기 ID를 아직 알리지 않았다

    status, body = call(port, "DELETE", f"/api/devices/{DEVICE_A}?email={EMAIL}&session={_session(port)}")

    assert status == 503 and "확인하지 못했어요" in body["error"]["message"] and "에이전트" in body["error"]["message"]
    assert FakeApi.deleted_devices == []


def test_when_sync_is_off_other_devices_can_be_deleted_without_knowing_this_pcs_id(sync_server) -> None:
    port, _, _ = sync_server

    assert call(port, "DELETE", f"/api/devices/{DEVICE_A}?email={EMAIL}&session={_session(port)}")[0] == 204
    assert FakeApi.deleted_devices == [DEVICE_A]


def test_logging_in_is_refused_while_the_account_is_being_deleted(sync_server) -> None:
    import threading as _threading

    port, _, _ = sync_server
    inside = _threading.Event()
    release = _threading.Event()
    original = FakeApi.delete_account

    def slow(self):
        inside.set()
        assert release.wait(5)
        return original(self)

    FakeApi.delete_account = slow
    try:
        worker = _threading.Thread(target=lambda: _delete_account(port))
        worker.start()
        assert inside.wait(5)

        status, body = call(port, "POST", "/api/account/login", {"provider": "google"})

        assert status == 409 and "지우는 중" in body["error"]["message"]
        release.set()
        worker.join()
        status = call(port, "POST", "/api/account/login", {"provider": "google"})[0]
        assert status in (202, 503)  # 끝난 뒤에는 다시 받는다
        if status == 202:
            # 로그인은 뒤에서 돈다 — 가짜가 불린 뒤에 끝내야, fixture가 진짜 sign_in을 되돌린 다음에 불려 브라우저가 열리는 일이 없다
            assert LOGIN_ATTEMPTED.wait(5)
    finally:
        FakeApi.delete_account = original
        release.set()


def test_the_account_reset_after_deletion_raises_the_sync_generation(sync_server) -> None:
    port, goals_db, _ = sync_server
    with GoalStore(goals_db) as store:
        before = store.sync.generation()

    assert _delete_account(port)[0] == 200

    with GoalStore(goals_db) as store:
        assert store.sync.generation() == before + 1  # 진행 중이던 에이전트 주기의 낡은 쓰기는 이제 거절된다


# --- 리뷰 3: 세션 키, 불확실한 삭제 추적, 토큰이 맞는 세션만 지우기, 이 기기 후보들, 삭제와 로그인 ---


def _login_as(backend, email, token):
    """다른 로그인으로 바꾼다(로그아웃하고 새로 로그인한 것과 같다)."""
    backend.set_password("whatever.log", "session", json.dumps({"token": token, "expires_at": None, "email": email}))


def test_the_session_key_is_opaque_and_differs_for_every_login(sync_server) -> None:
    port, _, backend = sync_server
    first = _session(port)
    _login_as(backend, "a@example.com", "token-two-for-the-same-email")  # 같은 이메일로 다시 로그인

    second = _session(port)

    assert first != second  # 이메일이 같아도 로그인이 바뀌면 달라진다
    assert "secret-token" not in first and "token-two" not in second  # 토큰이 새지 않는다
    assert len(first) == 24 and all(c in "0123456789abcdef" for c in first)


def test_two_logins_without_an_email_are_still_told_apart(sync_server) -> None:
    """이메일을 알 수 없는 두 계정은 둘 다 None이라 이메일로는 구분되지 않는다. 세션 키가 구분해야 한다(계정 B가 A의 확인으로 지워지지 않게)."""
    port, _, backend = sync_server
    _login_as(backend, None, "token-of-account-a")
    plan = call(port, "GET", "/api/sync/plan")[1]
    assert plan["email"] is None
    _login_as(backend, None, "token-of-account-b")  # 이메일이 없는 다른 계정으로 전환

    apply = call(port, "POST", "/api/sync/apply", {"email": None, "session": plan["session"], "accepted": []})
    delete = call(port, "POST", "/api/account/delete", {"email": None, "session": plan["session"]})

    assert apply[0] == 503 and "계정이 바뀌었어요" in apply[1]["error"]["message"]
    assert delete[0] == 503 and "계정이 바뀌었어요" in delete[1]["error"]["message"]
    assert FakeApi.account_deleted is False and FakeApi.created == []


def test_the_same_email_logging_in_again_must_be_confirmed_again(sync_server) -> None:
    port, _, backend = sync_server
    old = _session(port)
    _login_as(backend, "a@example.com", "a-brand-new-token")

    status, _ = call(port, "POST", "/api/account/delete", {"email": EMAIL, "session": old})

    assert status == 503 and FakeApi.account_deleted is False


def test_the_plan_the_device_list_and_the_account_all_carry_the_session_key(sync_server) -> None:
    port, _, _ = sync_server

    keys = {
        call(port, "GET", "/api/account")[1]["session"],
        call(port, "GET", "/api/sync/plan")[1]["session"],
        call(port, "GET", "/api/devices")[1]["session"],
    }

    assert len(keys) == 1 and None not in keys


def test_a_401_for_an_old_request_does_not_delete_the_new_logins_credentials(sync_server, monkeypatch) -> None:
    import threading as _threading

    port, _, backend = sync_server
    inside = _threading.Event()
    release = _threading.Event()

    def slow_then_reject(self):
        inside.set()
        assert release.wait(5)
        raise cloud.NotAuthorized()  # 이 요청이 쓴 (옛) 토큰을 서버가 거부했다

    monkeypatch.setattr(FakeApi, "list_devices", slow_then_reject)
    worker = _threading.Thread(target=lambda: call(port, "GET", "/api/devices"))
    worker.start()
    assert inside.wait(5)
    _login_as(backend, "b@example.com", "token-of-the-new-login")  # 요청이 끝나기 전에 다른 계정으로 로그인했다

    release.set()
    worker.join()

    assert backend.items, "새 로그인의 자격 증명이 지워졌다"
    assert call(port, "GET", "/api/account")[1]["email"] == "b@example.com"


def test_a_401_for_the_current_token_still_clears_it(sync_server) -> None:
    port, _, backend = sync_server
    FakeApi.fail = cloud.NotAuthorized()

    assert call(port, "GET", "/api/devices")[0] == 409
    assert backend.items == {}


def test_an_uncertain_deletion_is_remembered_and_shown_for_that_login(sync_server) -> None:
    port, goals_db, _ = sync_server
    FakeApi.fail = ServerUnreachable()

    assert _delete_account(port)[0] == 504

    account = call(port, "GET", "/api/account")[1]
    assert account["deletion_uncertain"] is True and account["signed_in"] is True  # 로그인은 그대로이고, 결과가 불확실하다는 표시가 남는다
    with GoalStore(goals_db) as store:
        assert store.sync.get_meta("deletion_uncertain") == account["session"]


def test_the_uncertain_mark_belongs_to_that_login_only(sync_server) -> None:
    port, _, backend = sync_server
    FakeApi.fail = ServerUnreachable()
    _delete_account(port)

    _login_as(backend, "other@example.com", "someone-elses-token")

    assert call(port, "GET", "/api/account")[1]["deletion_uncertain"] is False  # 다른 로그인에 근거 없는 경고를 띄우지 않는다


def test_after_an_uncertain_deletion_a_rejected_token_also_clears_the_sync_links(sync_server) -> None:
    port, goals_db, backend = sync_server
    goal = _local_goal(goals_db)
    with GoalStore(goals_db) as store:
        store.sync.link_remote(goal.id, "r-1", 2)
        store.sync.set_meta(META_SYNC_ENABLED, "1")
        store.sync.set_meta("account_email", EMAIL)
    FakeApi.fail = ServerUnreachable()
    _delete_account(port)  # 결과를 알 수 없다 — 서버는 실제로 지웠을 수 있다

    FakeApi.fail = cloud.NotAuthorized()  # 이제 서버가 토큰을 거부한다
    status, body = call(port, "GET", "/api/devices")

    assert status == 409 and "결과를 확인하지 못한 상태" in body["error"]["message"]
    assert backend.items == {}
    with GoalStore(goals_db) as store:
        link = store.sync.links()[0]
        assert (link.remote_id, link.state) == (None, "ask")  # 같은 이메일로 다시 가입해도 목표가 확인 창에서 빠지지 않는다
        assert store.sync.get_meta("deletion_uncertain") is None and store.sync.get_meta(META_SYNC_ENABLED) is None
        assert store.get(goal.id).name == "공부"  # 목표 자체는 이 PC에 그대로 있다


def test_a_rejected_token_without_an_uncertain_deletion_keeps_the_sync_links(sync_server) -> None:
    """일반 만료는 연결을 끊지 않는다 — 같은 계정으로 다시 로그인하면 확인 창 없이 이어져야 한다."""
    port, goals_db, _ = sync_server
    goal = _local_goal(goals_db)
    with GoalStore(goals_db) as store:
        store.sync.link_remote(goal.id, "r-1", 2)
    FakeApi.fail = cloud.NotAuthorized()

    status, body = call(port, "GET", "/api/devices")

    assert status == 409 and "결과를 확인하지 못한" not in body["error"]["message"]
    with GoalStore(goals_db) as store:
        assert store.sync.links()[0].remote_id == "r-1"


def test_a_successful_retry_clears_the_uncertain_mark(sync_server) -> None:
    port, goals_db, _ = sync_server
    FakeApi.fail = ServerUnreachable()
    _delete_account(port)
    FakeApi.fail = None  # 연결이 돌아왔다

    assert _delete_account(port)[0] == 200

    with GoalStore(goals_db) as store:
        assert store.sync.get_meta("deletion_uncertain") is None


def test_a_definite_failure_does_not_leave_an_uncertain_mark(sync_server) -> None:
    port, goals_db, _ = sync_server
    FakeApi.fail = cloud.ServerError(500, "internal_error", "서버 오류")

    assert _delete_account(port)[0] == 503

    with GoalStore(goals_db) as store:
        assert store.sync.get_meta("deletion_uncertain") is None  # 서버가 명시적으로 거부했다 — 지워지지 않았다


def test_both_known_device_ids_are_treated_as_this_pc(sync_server, tmp_path) -> None:
    """에이전트의 상태 DB를 바꾼 직후에는 goals.db의 옛 ID와 sync.db의 새 ID가 다를 수 있다. 어느 쪽이 현재인지 단정하지 않고 둘 다 지키지 않는다."""
    from goalsync import SyncState

    port, goals_db, _ = sync_server
    with GoalStore(goals_db) as store:
        store.sync.set_meta("device_id", DEVICE_A)  # goals.db에 남은 옛 ID
    with SyncState(tmp_path / "sync.db") as state:
        current = state.device_id()  # 에이전트가 지금 쓰는 새 ID
    FakeApi.devices = [_device(DEVICE_A), _device(current), _device(DEVICE_B)]

    marks = {d["device_id"]: d["is_this_device"] for d in call(port, "GET", "/api/devices")[1]["devices"]}
    refused_old = call(port, "DELETE", f"/api/devices/{DEVICE_A}?email={EMAIL}&session={_session(port)}")
    refused_new = call(port, "DELETE", f"/api/devices/{current}?email={EMAIL}&session={_session(port)}")
    allowed = call(port, "DELETE", f"/api/devices/{DEVICE_B}?email={EMAIL}&session={_session(port)}")

    assert marks == {DEVICE_A: True, current: True, DEVICE_B: False}
    assert (refused_old[0], refused_new[0], allowed[0]) == (503, 503, 204)
    assert FakeApi.deleted_devices == [DEVICE_B]


def test_a_login_that_is_still_exchanging_blocks_the_deletion_instead_of_racing_it(monkeypatch) -> None:
    """서버에서 코드를 교환하는 중인 로그인이 삭제 뒤에 끝나면 서버가 계정을 다시 만든다. 끝났음을 확인하지 못하면 삭제하지 않는다."""
    import threading as _threading

    from hub.cloud_ports import SyncBusy

    exchanging = _threading.Event()
    release = _threading.Event()
    deleted: list[bool] = []

    class Port:
        def providers(self):
            return (type("P", (), {"id": "google", "label": "Google"})(),)

        def current(self):
            return None

        def sign_in(self, provider_id, *, cancelled):
            exchanging.set()
            release.wait(10)  # 서버와 코드를 교환하는 중이다(취소해도 이 호출은 바로 끝나지 않는다)

        def delete_account(self, goals_db, email, session):
            deleted.append(True)
            return {}

    service = AccountService(lambda: every_role(Port()))
    monkeypatch.setattr(AccountService, "LOGIN_WRAP_UP_SECONDS", 0.3)
    service.start_login("google")
    assert exchanging.wait(5)

    with pytest.raises(SyncBusy):
        service.delete_account(None, None, "key")

    assert deleted == []  # 교환이 끝나기 전에는 서버를 부르지 않았다
    release.set()
    service.wait_for_login(5)
    service.delete_account(None, None, "key")  # 끝난 뒤에는 삭제한다
    assert deleted == [True]


def test_the_login_state_is_reset_before_the_deletion_guard_is_released(monkeypatch) -> None:
    """가드를 푼 직후 시작된 새 로그인의 "진행 중"을 삭제 정리가 idle로 덮어쓰지 않아야 한다."""
    import threading as _threading

    started: list[str] = []

    class Port:
        def providers(self):
            return (type("P", (), {"id": "google", "label": "Google"})(),)

        def current(self):
            return None

        def sign_in(self, provider_id, *, cancelled):
            started.append("login")
            _threading.Event().wait(0.3)

        def delete_account(self, goals_db, email, session):
            return {}

    service = AccountService(lambda: every_role(Port()))
    service.delete_account(None, None, "key")

    service.start_login("google")  # 삭제가 끝난 직후에 시작한 새 로그인
    snapshot = service.snapshot()

    assert snapshot["login"]["state"] == "pending"  # 이전 삭제의 정리가 idle로 덮어쓰지 않았다
    service.wait_for_login(5)
    assert started == ["login"]


def test_deleting_the_account_reports_the_real_sync_setting_not_a_guess(sync_server, monkeypatch) -> None:
    """이 PC의 정리가 실패해 동기화 설정이 켜진 채 남았다면, 응답이 꺼졌다고 단정하지 않는다."""
    port, goals_db, _ = sync_server
    with GoalStore(goals_db) as store:
        store.sync.set_meta(META_SYNC_ENABLED, "1")
    monkeypatch.setattr(SyncStore, "reset", lambda self: (_ for _ in ()).throw(OSError("db locked")))

    status, body = _delete_account(port)

    assert status == 200 and body["connections_cleared"] is False
    assert body["sync_enabled"] is True  # 실제로 켜져 있다


def test_requests_are_logged_without_query_or_body(sync_server, caplog) -> None:
    port, _, _ = sync_server
    caplog.set_level("INFO", logger="hub")

    call(port, "DELETE", f"/api/devices/{DEVICE_B}?email=secret@example.com&session=abcdef")

    lines = [record.getMessage() for record in caplog.records if record.name == "hub"]
    assert any(line.startswith("DELETE /api/devices/:id -> ") for line in lines)
    assert not any("secret@example.com" in line or "abcdef" in line or DEVICE_B in line for line in lines)


def test_an_apply_body_with_missing_fields_logs_which_fields_arrived(sync_server, caplog) -> None:
    port, _, _ = sync_server
    caplog.set_level("INFO", logger="hub")

    status, _ = call(port, "POST", "/api/sync/apply", {"accepted": [], "email": "a@example.com"})  # 낡은 화면의 본문

    assert status == 400
    assert any("받은 칸=['accepted', 'email']" in record.getMessage() for record in caplog.records)


@pytest.mark.parametrize(
    ("path", "shown"),
    [
        ("/api/processes/secret.exe/usage", "/api/processes/:name/usage"),
        ("/api/icons/secret.exe", "/api/icons/:name"),
        ("/api/site-icons/private.example.com", "/api/site-icons/:domain"),
        (f"/api/devices/{DEVICE_A}", "/api/devices/:id"),
        ("/api/goals/12", "/api/goals/:id"),
        ("/api/sync/apply", "/api/sync/apply"),
        ("/api/goals/progress", "/api/goals/progress"),
        ("/api/unknown/a/b/secret", "/other"),
        ("/whatever/secret", "/other"),
    ],
)
def test_the_access_log_hides_identifiers_in_paths(path, shown) -> None:
    from hub.__main__ import loggable_path

    assert loggable_path(path) == shown


def test_a_new_login_is_refused_while_a_cancelled_one_is_still_finishing() -> None:
    """취소했지만 끝나지 않은 로그인 스레드를 놓치면, 삭제가 그것을 기다리지 못해 삭제 뒤에 계정이 다시 만들어진다."""
    import threading as _threading

    from hub.cloud_ports import SyncBusy

    release = _threading.Event()

    class Port:
        def providers(self):
            return (type("P", (), {"id": "google", "label": "Google"})(),)

        def current(self):
            return None

        def sign_in(self, provider_id, *, cancelled):
            release.wait(10)

        def delete_account(self, goals_db, email, session):
            return {}

    service = AccountService(lambda: every_role(Port()))
    service.start_login("google")
    service.cancel_login()
    with service._lock:  # 삭제가 시간 초과로 물러나 상태를 idle로 되돌린 뒤의 모습
        service._state = "idle"

    with pytest.raises(SyncBusy):
        service.start_login("google")

    release.set()
    service.wait_for_login(5)
    service.start_login("google")  # 끝난 뒤에는 받는다
    service.wait_for_login(5)


def test_an_apply_that_outlives_an_account_reset_writes_nothing(sync_server, monkeypatch) -> None:
    """계정 A의 올리기 응답을 기다리는 사이 계정이 정리(reset_sync)되면, 늦게 돌아온 응답이 이전 연결을 저장하지 않는다."""
    port, goals_db, _ = sync_server
    goal = _local_goal(goals_db)
    plan = call(port, "GET", "/api/sync/plan")[1]
    key = plan["items"][0]["key"]
    original = FakeApi.put_goal

    def reset_while_waiting(self, *args, **kwargs):
        created = original(self, *args, **kwargs)
        with GoalStore(goals_db) as store:
            store.sync.reset()  # 응답을 기다리는 사이 다른 쪽에서 계정이 정리됐다
        return created

    monkeypatch.setattr(FakeApi, "put_goal", reset_while_waiting)

    status, body = call(port, "POST", "/api/sync/apply", {"email": plan["email"], "session": plan["session"], "accepted": [key]})

    assert status == 503 and "계정이 바뀌어서" in body["error"]["message"]
    with GoalStore(goals_db) as store:
        link = store.sync.links()[0]
        assert link.remote_id is None  # 늦게 돌아온 연결이 정리된 DB에 되살아나지 않았다
        assert store.get(goal.id).name == "공부"


def test_the_sync_reset_for_a_rejected_session_happens_before_the_session_is_cleared(sync_server) -> None:
    """초기화를 세션 정리 뒤에 하면 그 사이 같은 이메일로 다시 로그인해 켠 동기화를 지울 수 있다. 순서를 고정한다."""
    port, goals_db, backend = sync_server
    order: list[str] = []
    original_delete = backend.delete_password
    original_reset = SyncStore.reset

    def traced_delete(*args, **kwargs):
        order.append("sign_out")
        return original_delete(*args, **kwargs)

    def traced_reset(self):
        order.append("reset")
        return original_reset(self)

    backend.delete_password = traced_delete
    SyncStore.reset = traced_reset
    try:
        FakeApi.fail = ServerUnreachable()
        _delete_account(port)  # 불확실 표시
        FakeApi.fail = cloud.NotAuthorized()
        call(port, "GET", "/api/devices")
    finally:
        SyncStore.reset = original_reset

    assert order == ["reset", "sign_out"]


# --- 목표별 모든 기기 합계(홈의 "전체 xx분 | 현 기기 xx분") ---


def _day(goal_id: str, day: str, minutes: int):
    return cloud.DayProgress(goal_id=goal_id, day=day, minutes=minutes, target_minutes=60, percent=100, devices=2)


def _synced_goal(goals_db, name="공부", remote_id="r-1"):
    """서버에 연결된 목표 하나와, 켜 둔 동기화(목표마다 다른 프로세스를 연결한다 — 같은 프로세스는 한 목표에만 연결할 수 있다)."""
    goal = _local_goal(goals_db, name, processes=(f"{name}.exe",))
    with GoalStore(goals_db) as store:
        store.sync.link_remote(goal.id, remote_id, 1)
        store.sync.set_state(goal.id, "sync")
        store.sync.set_meta(META_SYNC_ENABLED, "1")
    return goal


TOTALS = "/api/goals/all-devices?from=2026-11-09&to=2026-11-15"


def test_the_total_sums_every_day_of_every_device_for_each_linked_goal(sync_server) -> None:
    port, goals_db, _ = sync_server
    first = _synced_goal(goals_db, "공부", "r-1")
    second = _synced_goal(goals_db, "운동", "r-2")
    FakeApi.days = [_day("r-1", "2026-11-09", 30), _day("r-1", "2026-11-10", 45), _day("r-2", "2026-11-10", 20)]

    status, body = call(port, "GET", TOTALS)

    assert status == 200 and body["state"] == "synced"
    assert body["goals"] == [{"id": first.id, "minutes": 75}, {"id": second.id, "minutes": 20}]
    assert FakeApi.progress_requests == [("2026-11-09", "2026-11-15")]


def test_a_linked_goal_without_server_records_counts_as_zero_minutes(sync_server) -> None:
    port, goals_db, _ = sync_server
    goal = _synced_goal(goals_db)

    assert call(port, "GET", TOTALS)[1]["goals"] == [{"id": goal.id, "minutes": 0}]


def test_goals_that_are_not_synced_are_left_out_so_the_screen_uses_this_pcs_value(sync_server) -> None:
    port, goals_db, _ = sync_server
    synced = _synced_goal(goals_db, "공부", "r-1")
    local_only = _local_goal(goals_db, "운동", processes=("chrome.exe",))
    with GoalStore(goals_db) as store:
        store.sync.set_state(local_only.id, "local_only")
    FakeApi.days = [_day("r-1", "2026-11-09", 10), _day("r-other", "2026-11-09", 99)]  # 모르는 서버 목표는 어느 목표에도 더하지 않는다

    body = call(port, "GET", TOTALS)[1]

    assert [item["id"] for item in body["goals"]] == [synced.id] and body["goals"][0]["minutes"] == 10


def test_without_sync_turned_on_no_server_call_is_made(sync_server) -> None:
    port, goals_db, _ = sync_server
    _local_goal(goals_db)  # 로그인은 했지만 동기화를 켜지 않았다

    status, body = call(port, "GET", TOTALS)

    assert (status, body) == (200, {"state": "local", "goals": []})
    assert "get_progress" not in FakeApi.calls


def test_when_signed_out_the_answer_is_local_and_not_an_error(sync_server) -> None:
    port, goals_db, backend = sync_server
    _synced_goal(goals_db)
    backend.items.clear()

    assert call(port, "GET", TOTALS) == (200, {"state": "local", "goals": []})
    assert FakeApi.calls == []


@pytest.mark.parametrize("failure", [ServerUnreachable(), cloud.ServerError(500, "internal_error", "서버 오류")])
def test_a_server_failure_is_reported_as_unavailable_with_status_200(sync_server, failure) -> None:
    """합계를 못 받아도 홈은 이 PC의 값을 그대로 보여 준다 — 오류 응답이 아니라 state로 알린다."""
    port, goals_db, _ = sync_server
    _synced_goal(goals_db)
    FakeApi.fail = failure

    assert call(port, "GET", TOTALS) == (200, {"state": "unavailable", "goals": []})


def test_the_server_is_asked_once_a_minute_not_on_every_refresh(sync_server, monkeypatch) -> None:
    """홈은 15초마다 다시 불러온다 — 그때마다 서버를 부르면 사용자 한 명이 하루에 수천 번 요청한다."""
    port, goals_db, _ = sync_server
    _synced_goal(goals_db)
    FakeApi.days = [_day("r-1", "2026-11-09", 5)]

    for _ in range(4):
        call(port, "GET", TOTALS)
    assert FakeApi.calls.count("get_progress") == 1

    call(port, "GET", "/api/goals/all-devices?from=2026-11-01&to=2026-11-30")  # 다른 구간은 따로 받는다
    assert FakeApi.calls.count("get_progress") == 2


def test_the_cache_expires_and_never_crosses_logins(sync_server, monkeypatch) -> None:
    port, goals_db, backend = sync_server
    _synced_goal(goals_db)
    FakeApi.days = [_day("r-1", "2026-11-09", 5)]
    call(port, "GET", TOTALS)

    import hub.cloud_adapter.sync as adapter

    clock = {"now": adapter._now() + adapter.TOTALS_CACHE_SECONDS + 1}
    monkeypatch.setattr(adapter, "_now", lambda: clock["now"])  # 모듈 전용 시계만 바꾼다(표준 time은 그대로)
    call(port, "GET", TOTALS)
    assert FakeApi.calls.count("get_progress") == 2  # 1분이 지나면 다시 받는다

    _login_as(backend, "b@example.com", "token-of-another-login")  # 다른 로그인은 같은 구간이어도 다른 키다
    call(port, "GET", TOTALS)
    assert FakeApi.calls.count("get_progress") == 3


@pytest.mark.parametrize(
    "query",
    [
        "",
        "?from=2026-11-09",
        "?to=2026-11-09",
        "?from=2026-11-09&from=2026-11-10&to=2026-11-11",
        "?from=2026-11-09&to=2026-11-15&x=1",
        "?from=2026-11-9&to=2026-11-15",  # 형식이 다르다
        "?from=2026-02-30&to=2026-03-01",  # 없는 날짜
        "?from=2026-11-15&to=2026-11-09",  # 끝이 시작보다 앞
        "?from=2025-01-01&to=2026-11-09",  # 400일 초과
        "?from=%0A2026-11-09&to=2026-11-15",
    ],
)
def test_invalid_ranges_are_400_and_never_reach_the_server(sync_server, query) -> None:
    port, goals_db, _ = sync_server
    _synced_goal(goals_db)

    status, body = call(port, "GET", "/api/goals/all-devices" + query)

    assert status == 400 and body["error"]["code"] == "invalid_request"
    assert "get_progress" not in FakeApi.calls


def test_a_range_of_exactly_400_days_is_accepted(sync_server) -> None:
    port, goals_db, _ = sync_server
    _synced_goal(goals_db)

    assert call(port, "GET", "/api/goals/all-devices?from=2025-10-06&to=2026-11-09")[0] == 200  # 400일(양 끝 포함)
    assert call(port, "GET", "/api/goals/all-devices?from=2025-10-05&to=2026-11-09")[0] == 400  # 401일


def test_the_totals_never_contain_tokens_or_process_names(sync_server) -> None:
    port, goals_db, _ = sync_server
    _synced_goal(goals_db)
    FakeApi.days = [_day("r-1", "2026-11-09", 5)]

    text = json.dumps(call(port, "GET", TOTALS)[1])

    assert "secret-token" not in text and ".exe" not in text and "r-1" not in text  # 서버 목표 id도 밖에 내지 않는다


def test_the_cloud_missing_means_local_not_an_error(sync_server, monkeypatch) -> None:
    """cloud를 불러오지 못하는 설치에서도 홈은 이 PC의 값을 보여 줘야 한다."""
    port, _, _ = sync_server
    monkeypatch.setattr(_Handler.account, "_get_ports", lambda: (_ for _ in ()).throw(AccountUnavailable()))

    assert call(port, "GET", TOTALS) == (200, {"state": "local", "goals": []})


def test_concurrent_requests_for_the_same_range_call_the_server_once(sync_server, monkeypatch) -> None:
    """캐시가 비어 있을 때 같은 구간을 동시에 요청해도 서버는 한 번만 부른다(나머지는 앞선 요청의 결과를 쓴다)."""
    import time as _time

    port, goals_db, _ = sync_server
    _synced_goal(goals_db)
    FakeApi.days = [_day("r-1", "2026-11-09", 5)]
    original = FakeApi.get_progress

    def slow(self, start, end):
        _time.sleep(0.3)  # 첫 요청이 서버를 기다리는 동안 다른 요청들이 도착한다
        return original(self, start, end)

    monkeypatch.setattr(FakeApi, "get_progress", slow)
    results: list[int] = []
    threads = [threading.Thread(target=lambda: results.append(call(port, "GET", TOTALS)[1]["goals"][0]["minutes"])) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results == [5] * 5
    assert FakeApi.calls.count("get_progress") == 1


def test_different_ranges_do_not_wait_for_each_other(sync_server, monkeypatch) -> None:
    """키별 잠금이라 느린 구간 하나가 다른 구간의 요청을 막지 않는다.

    시간을 재지 않고 순서로 본다: 느린 구간은 다른 구간의 답이 온 뒤에야 풀린다 — 다른 구간이 그 잠금을 기다렸다면
    느린 구간이 제한 시간으로 먼저 끝나 있다(CI 러너가 느려도 결과가 같다).
    """
    port, goals_db, _ = sync_server
    _synced_goal(goals_db)
    original = FakeApi.get_progress
    entered, release = threading.Event(), threading.Event()

    def slow_for_first(self, start, end):
        if start == "2026-11-09":
            entered.set()
            release.wait(timeout=10)
        return original(self, start, end)

    monkeypatch.setattr(FakeApi, "get_progress", slow_for_first)
    slow = threading.Thread(target=lambda: call(port, "GET", TOTALS))
    slow.start()
    try:
        assert entered.wait(timeout=10)
        call(port, "GET", "/api/goals/all-devices?from=2026-10-01&to=2026-10-31")
        still_waiting = slow.is_alive() and not release.is_set()
    finally:
        release.set()
        slow.join()

    assert still_waiting


# --- 보고서 메일 구독(hub가 서버에 중개한다) ---

MAIL_REMOTE = "00000000-0000-4000-8000-0000000000aa"
MAIL_SCHEDULE = {"frequency": "weekly", "weekday": 0, "day_of_month": None, "send_time": "09:00", "timezone": "Asia/Seoul"}


def _login(port) -> dict:
    """화면이 구독을 읽었을 때의 로그인(쓰기에 함께 보내는 확인한 로그인)."""
    state = call(port, "GET", "/api/mail/subscription")[1]
    return {"email": state["email"], "session": state["session"]}


def _mail_goal(goals_db, name="공부", remote=MAIL_REMOTE):
    goal = _local_goal(goals_db, name)
    with GoalStore(goals_db) as store:
        store.sync.link_remote(goal.id, remote, 1)
    return goal


def test_the_subscription_is_shown_with_this_pcs_goal_not_the_server_id(sync_server) -> None:
    port, goals_db, _ = sync_server
    goal = _mail_goal(goals_db)
    FakeApi.mail = MailSubscription(MAIL_REMOTE, "weekly", 0, None, "09:00", "Asia/Seoul", "active", None, "t", "t")

    status, body = call(port, "GET", "/api/mail/subscription")

    assert status == 200
    assert body["subscription"]["goal_id"] == goal.id and body["subscription"]["goal_name"] == "공부"
    assert MAIL_REMOTE not in json.dumps(body)  # 서버 목표 id는 화면에 나가지 않는다
    assert body["daily_available"] is True


def test_a_subscription_for_a_goal_this_pc_does_not_have_shows_no_goal(sync_server) -> None:
    port, _, _ = sync_server
    FakeApi.mail = MailSubscription(MAIL_REMOTE, "daily", None, None, "09:00", "UTC", "paused", None, "t", "t")

    _, body = call(port, "GET", "/api/mail/subscription")

    assert (body["subscription"]["goal_id"], body["subscription"]["goal_name"]) == (None, None)


def test_subscribing_sends_the_server_goal_and_clears_only_that_goals_old_schedule(sync_server) -> None:
    port, goals_db, _ = sync_server
    goal = _mail_goal(goals_db)
    other = _local_goal(goals_db, "운동", processes=("chrome.exe",))
    with GoalStore(goals_db) as store:
        for goal_id in (goal.id, other.id):
            store.reports.set_schedule(goal_id, enabled=True, frequency="weekly", weekday=0, day_of_month=None, send_time="09:00")

    status, body = call(
        port, "PUT", "/api/mail/subscription", {"goal_id": goal.id, **MAIL_SCHEDULE, "replace": False, **_login(port)}
    )

    assert status == 200 and body["created"] is True and body["welcome"] == "sent"
    assert body["subscription"]["goal_id"] == goal.id
    assert FakeApi.mail_puts == [{"goal_id": MAIL_REMOTE, **MAIL_SCHEDULE, "replace": False}]
    with GoalStore(goals_db) as store:
        assert store.reports.schedule(goal.id) is None  # 이제 이 목표의 일정 원본은 서버다
        assert store.reports.schedule(other.id) is not None  # 다른 목표의 옛 일정은 나중에 그 목표를 신청할 때 쓴다


def test_a_local_cleanup_failure_after_the_server_saved_still_answers_success(sync_server, monkeypatch) -> None:
    import sqlite3

    port, goals_db, _ = sync_server
    goal = _mail_goal(goals_db)
    with GoalStore(goals_db) as store:
        store.reports.set_schedule(goal.id, enabled=True, frequency="weekly", weekday=0, day_of_month=None, send_time="09:00")

    def locked(self, goal_id):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(ReportStore, "delete_schedule", locked)
    status, body = call(port, "PUT", "/api/mail/subscription", {"goal_id": goal.id, **MAIL_SCHEDULE, **_login(port)})

    assert status == 200 and body["subscription"]["goal_id"] == goal.id  # 서버에는 저장됐다

def test_a_goal_that_is_not_synced_cannot_be_subscribed(sync_server) -> None:
    port, goals_db, _ = sync_server
    goal = _local_goal(goals_db)

    status, body = call(port, "PUT", "/api/mail/subscription", {"goal_id": goal.id, **MAIL_SCHEDULE, **_login(port)})

    assert status == 409 and body["error"]["code"] == "goal_not_synced"
    assert FakeApi.mail_puts == []


def test_the_servers_refusals_pass_through_with_their_code(sync_server) -> None:
    port, goals_db, _ = sync_server
    goal = _mail_goal(goals_db)
    login = _login(port)
    FakeApi.mail_refuse = MailRefused(409, "subscription_exists", "이미 다른 목표의 보고서를 받고 있어요.")

    status, body = call(port, "PUT", "/api/mail/subscription", {"goal_id": goal.id, **MAIL_SCHEDULE, **login})

    assert status == 409
    assert body["error"] == {"code": "subscription_exists", "message": "이미 다른 목표의 보고서를 받고 있어요."}


def test_status_delete_and_test_mail_are_forwarded(sync_server) -> None:
    port, goals_db, _ = sync_server
    _mail_goal(goals_db)
    FakeApi.mail = MailSubscription(MAIL_REMOTE, "weekly", 0, None, "09:00", "Asia/Seoul", "active", None, "t", "t")

    status, body = call(port, "POST", "/api/mail/subscription/status", {"status": "paused", **_login(port)})
    assert status == 200 and body["subscription"]["status"] == "paused"
    assert call(port, "POST", "/api/mail/test", {})[1] == {"to": "a***@example.com", "mode": "domain"}
    login = call(port, "GET", "/api/mail/subscription")[1]
    query = f"?email={login['email']}&session={login['session']}"
    assert call(port, "DELETE", f"/api/mail/subscription{query}")[0] == 204
    assert FakeApi.mail is None and FakeApi.test_mails == 1


def test_mail_requests_need_sign_in_and_the_apps_origin(sync_server) -> None:
    port, goals_db, backend = sync_server
    goal = _mail_goal(goals_db)
    assert call(port, "PUT", "/api/mail/subscription", {"goal_id": goal.id, **MAIL_SCHEDULE}, origin="http://evil.example")[0] == 403
    assert call(port, "POST", "/api/mail/test", {}, origin=None)[0] == 403
    backend.items.clear()  # 로그아웃
    status, body = call(port, "GET", "/api/mail/subscription")
    assert status == 409 and body["error"]["code"] == "invalid_request"


@pytest.mark.parametrize(
    "body",
    [
        {"goal_id": "1", **MAIL_SCHEDULE},
        {"goal_id": 1, **MAIL_SCHEDULE, "frequency": "hourly"},
        {"goal_id": 1, **MAIL_SCHEDULE, "replace": "yes"},
        {"goal_id": 1, **MAIL_SCHEDULE, "to": "x@example.com"},  # 받을 주소는 서버가 아는 계정 주소뿐이다
        {"goal_id": 1, **MAIL_SCHEDULE, "weekday": "월"},
    ],
)
def test_a_malformed_subscription_request_is_refused_before_the_server(sync_server, body) -> None:
    port, _, _ = sync_server
    assert call(port, "PUT", "/api/mail/subscription", body)[0] == 400
    assert FakeApi.mail_puts == []


def test_a_bad_status_request_is_refused(sync_server) -> None:
    port, _, _ = sync_server
    assert call(port, "POST", "/api/mail/subscription/status", {"status": "ended"})[0] == 400



def test_stopping_needs_the_login_that_saw_the_subscription(sync_server) -> None:
    """확인 창을 연 뒤 다른 계정으로 바뀌었으면 그 계정의 구독을 지우지 않는다(기기 삭제와 같은 규칙)."""
    port, goals_db, _ = sync_server
    _mail_goal(goals_db)
    FakeApi.mail = MailSubscription(MAIL_REMOTE, "weekly", 0, None, "09:00", "Asia/Seoul", "active", None, "t", "t")
    login = call(port, "GET", "/api/mail/subscription")[1]
    assert login["session"]

    assert call(port, "DELETE", "/api/mail/subscription")[0] == 400  # 확인한 로그인 없이
    status, _ = call(port, "DELETE", f"/api/mail/subscription?email={login['email']}&session=someone-else")
    assert status == 503
    assert FakeApi.mail is not None  # 지우지 않았다


def test_moving_needs_the_login_that_saw_the_other_subscription(sync_server) -> None:
    port, goals_db, _ = sync_server
    goal = _mail_goal(goals_db)
    login = call(port, "GET", "/api/mail/subscription")[1]
    move = {"goal_id": goal.id, **MAIL_SCHEDULE, "replace": True}

    assert call(port, "PUT", "/api/mail/subscription", move)[0] == 400  # 확인한 로그인 없이
    assert call(port, "PUT", "/api/mail/subscription", {**move, "email": login["email"], "session": "someone-else"})[0] == 503
    assert FakeApi.mail_puts == []

    status, _ = call(port, "PUT", "/api/mail/subscription", {**move, "email": login["email"], "session": login["session"]})
    assert status == 200 and FakeApi.mail_puts[0]["replace"] is True
    assert "session" not in FakeApi.mail_puts[0] and "email" not in FakeApi.mail_puts[0]  # 서버로는 보내지 않는다



def test_every_mail_write_needs_the_login_that_saw_the_subscription(sync_server) -> None:
    """폼을 연 뒤 다른 계정으로 바뀌었으면 그 계정의 구독을 만들거나 바꾸거나 되살리지 않는다(시험 메일은 결과가 가벼워 제외)."""
    port, goals_db, _ = sync_server
    goal = _mail_goal(goals_db)
    FakeApi.mail = MailSubscription(MAIL_REMOTE, "weekly", 0, None, "09:00", "Asia/Seoul", "paused", None, "t", "t")
    stale = {**_login(port), "session": "someone-else"}

    assert call(port, "PUT", "/api/mail/subscription", {"goal_id": goal.id, **MAIL_SCHEDULE})[0] == 400  # 확인한 로그인 없이
    assert call(port, "PUT", "/api/mail/subscription", {"goal_id": goal.id, **MAIL_SCHEDULE, **stale})[0] == 503
    assert call(port, "POST", "/api/mail/subscription/status", {"status": "active"})[0] == 400
    assert call(port, "POST", "/api/mail/subscription/status", {"status": "active", **stale})[0] == 503
    assert FakeApi.mail_puts == [] and FakeApi.mail.status == "paused"
