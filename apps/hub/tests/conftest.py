import threading
import urllib.request
from urllib.parse import urlparse

import pytest
from hubapi import shapes
from hubapi.conformance import problems

from hub.__main__ import _find_route, _Handler
from hub.http_base import HandlerBase
from hub.process_launch import HiddenLaunchStore

# desktop이 서빙하는 UI나 Vite dev server가 보내는 Referer. 아이콘 요청은 이 UI에서 온 것만
# 응답하므로(hub.__main__.is_trusted_page) 아이콘 테스트는 이 헤더를 붙여서 요청한다.
UI_REFERER = "http://127.0.0.1:5173/"


@pytest.fixture(autouse=True)
def _handler_uses_temp_dbs(tmp_path, monkeypatch):
    """hub 서버를 띄우는 테스트가 DB 경로를 따로 정하지 않아도 실제 개발 폴더의 DB(apps/hub/goals.db 등)를 열지 않게 한다.

    경로를 직접 정하는 테스트는 이 값을 덮어쓰면 되고, 끝나면 monkeypatch가 원래 값으로 되돌린다.
    """
    data = tmp_path / "hub-data"
    data.mkdir()
    monkeypatch.setattr(_Handler, "db_path", data / "recorder.db")
    monkeypatch.setattr(_Handler, "goals_db_path", data / "goals.db")
    monkeypatch.setattr(_Handler, "sync_db_path", data / "sync.db")
    monkeypatch.setattr(_Handler, "hidden_launch", HiddenLaunchStore(data / "launch-hidden.json"))
    yield
    # 이 아래는 monkeypatch가 경로를 되돌리기 **전에** 돈다(monkeypatch를 받은 픽스처라서). 요청을 처리 중인 작업자가 남아 있으면, 경로가
    # 되돌려진 뒤에 그 요청이 진짜 개발용 DB(apps/hub/goals.db 등)를 열 수 있다 — 서버를 닫는 server_close()는 데몬 작업자를 기다리지 않는다.
    _wait_for_request_workers()


@pytest.fixture(autouse=True)
def _answers_match_their_shapes(monkeypatch):
    """hub가 보낸 JSON 응답마다 경로 표에 적은 모양(`Route.answers`, 원본은 hubapi)과 견준다 — 모든 hub 시험에서.

    화면의 TS 선언이 그 모양에서 만들어지므로, 여기서 어긋남을 잡으면 화면과 hub의 응답 모양이 갈라지지 않는다. 2xx가 아닌 응답은
    공통 오류 모양(`ApiErrorBody`)과 견준다. 요청은 서버 스레드에서 처리되지만, 시험은 응답을 받은 뒤에 끝나므로 기록은 그때 다 모여 있다.
    """
    found: list[str] = []
    send_json = HandlerBase._send_json

    def checked(self, status, payload, extra_headers=None):
        found.extend(_shape_problems(self, status, payload))
        return send_json(self, status, payload, extra_headers)

    monkeypatch.setattr(HandlerBase, "_send_json", checked)
    yield
    assert found == [], "hub의 응답이 hubapi의 모양과 다르다:\n" + "\n".join(found)


def _shape_problems(handler, status: int, payload: object) -> list[str]:
    method, raw_path = getattr(handler, "command", None), getattr(handler, "path", None)
    if method is None or raw_path is None:  # 요청 없이 처리 함수를 직접 부른 시험
        return []
    path = urlparse(raw_path).path
    where = f"{method} {path} {status}"
    if not 200 <= status < 300:
        return [f"{where}: {problem}" for problem in problems(shapes.ApiErrorBody, payload)]
    route, _ = _find_route(method, path)
    if route is None:
        return [f"{where}: 경로 표에 없는 요청에 JSON으로 답했다"]
    if route.answers is None:
        return [f"{where}: 경로 표에는 JSON으로 답하지 않는다(answers=None)고 적혀 있다"]
    return [f"{where}: {problem}" for problem in problems(route.answers, payload)]


@pytest.fixture
def ui_request():
    """UI 페이지가 보낸 것처럼 Referer를 붙인 요청을 만든다(추가 헤더는 덧붙일 수 있다)."""

    def make(url: str, **headers: str) -> urllib.request.Request:
        return urllib.request.Request(url, headers={"Referer": UI_REFERER, **headers})

    return make


#: ThreadingHTTPServer가 요청마다 띄우는 작업자 스레드의 이름 꼬리(`Thread-7 (process_request_thread)`)
_WORKER_NAME_SUFFIX = "(process_request_thread)"
_WORKER_WAIT_SECONDS = 10.0


def _wait_for_request_workers() -> None:
    """이 테스트가 띄운 hub 요청 작업자가 모두 끝나기를 기다린다. 끝나지 않으면 테스트를 실패시킨다(다음 테스트나 개발용 DB를 건드릴 수 있다)."""
    stuck = []
    for thread in threading.enumerate():
        if thread is threading.current_thread() or not thread.name.endswith(_WORKER_NAME_SUFFIX):
            continue
        thread.join(timeout=_WORKER_WAIT_SECONDS)
        if thread.is_alive():
            stuck.append(thread.name)
    if stuck:
        pytest.fail(f"요청 작업자가 {_WORKER_WAIT_SECONDS:.0f}초 안에 끝나지 않았어요: {stuck}")
