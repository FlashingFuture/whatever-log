"""웹으로 보기(docs/hub.md "화면 파일"): hub가 빌드된 화면을 내고, 앱 창의 화면을 브라우저로 열어 준다.

hub가 늘 떠 있게 되므로 "다른 웹 페이지가 이 주소를 불러도 읽지도 쓰지도 못한다"를 여기서 고정한다.
"""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest
from common.ports import HUB_SERVER_NAME

from hub.__main__ import _Handler
from hub.http_base import DEFAULT_ALLOWED_ORIGINS, default_allowed_origins, hub_origins
from hub.ui_files import LONG_CACHE, NO_CACHE, find_ui_file, page_url

EVIL = "https://evil.example"


@pytest.fixture
def hub(tmp_path, monkeypatch):
    """임시 화면 폴더(dist 모양)와 임시 DB를 가리키는 hub. 허용 출처는 main()처럼 hub 자신의 주소 + 개발용 Vite."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>whatever.log</title>", encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    (dist / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    opened: list[str] = []
    monkeypatch.setattr(_Handler, "ui_dir", dist)
    monkeypatch.setattr(_Handler, "db_path", tmp_path / "recorder.db")
    monkeypatch.setattr(_Handler, "goals_db_path", tmp_path / "goals.db")
    monkeypatch.setattr(_Handler, "browser_opener", staticmethod(lambda url: opened.append(url) or True))
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    monkeypatch.setattr(_Handler, "allowed_origins", frozenset(DEFAULT_ALLOWED_ORIGINS) | hub_origins(server.server_port))
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        yield {"base": f"http://127.0.0.1:{server.server_port}", "port": server.server_port, "dist": dist, "opened": opened}
    finally:
        server.shutdown()
        server.server_close()


def _get(url: str, headers: dict[str, str] | None = None):
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=2)


def _status(request: urllib.request.Request) -> int:
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def _post_json(url: str, body: dict, origin: str | None) -> urllib.request.Request:
    headers = {"Content-Type": "application/json"} | ({"Origin": origin} if origin else {})
    return urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")


# --- 화면 파일 ---


def test_a_release_bundle_trusts_only_the_hub_itself_not_the_dev_server() -> None:
    """hub가 로그인 때부터 늘 떠 있으므로, 사용자 PC(릴리스 번들)에서 5173을 열어 두면 같은 PC의 다른 개발 서버가 기록을 읽고 목표를 고칠 수 있다."""
    assert default_allowed_origins(bundled=True) == frozenset()
    assert default_allowed_origins(bundled=False) == frozenset(DEFAULT_ALLOWED_ORIGINS)


def test_the_screen_is_served_at_the_root_and_never_cached(hub) -> None:
    """index.html은 캐시하지 않는다 — 업데이트 뒤 브라우저가 옛 화면(옛 해시 파일 이름)을 들고 있지 않게."""
    with _get(hub["base"] + "/") as response:
        assert response.read().startswith(b"<!doctype html>")
        assert response.headers["Content-Type"] == "text/html; charset=utf-8"
        assert response.headers["Cache-Control"] == NO_CACHE
        assert response.headers["Server"] == HUB_SERVER_NAME  # 창이 8787의 주인이 hub인지 알아보는 표시


def test_hashed_assets_are_cached_for_long_with_the_right_type(hub) -> None:
    """해시가 붙은 파일만 길게 캐시한다. .js는 형식을 직접 정한다(Windows 레지스트리가 text/plain을 주면 모듈 스크립트가 거부된다)."""
    with _get(hub["base"] + "/assets/index-abc123.js") as response:
        assert response.headers["Content-Type"] == "text/javascript; charset=utf-8"
        assert response.headers["Cache-Control"] == LONG_CACHE
    with _get(hub["base"] + "/favicon.svg") as response:
        assert response.headers["Cache-Control"] == NO_CACHE


@pytest.mark.parametrize("path", ["/missing.js", "/../secret.txt", "/%2e%2e/secret.txt", "/..%5csecret.txt", "/assets/../../secret.txt"])
def test_only_files_inside_the_built_screen_are_served(hub, path) -> None:
    assert _status(urllib.request.Request(hub["base"] + path)) == 404


def test_paths_that_escape_the_folder_are_refused_without_a_server(tmp_path) -> None:
    """요청 줄을 거치지 않고 규칙만: dist 밖(상위 폴더, 다른 드라이브의 절대 경로, 백슬래시)을 가리키면 None."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    for path in ("/../secret.txt", "/%2E%2E/secret.txt", "/C:/Windows/win.ini", "/..\\secret.txt", "/a%00.js"):
        assert find_ui_file(dist, path) is None, path


def test_an_unbuilt_screen_says_so_instead_of_a_bare_404(hub) -> None:
    (hub["dist"] / "index.html").unlink()
    assert _status(urllib.request.Request(hub["base"] + "/")) == 503
    assert _status(urllib.request.Request(hub["base"] + "/missing.js")) == 404


# --- 다른 웹 페이지는 읽지도 쓰지도 못한다 ---


def test_the_screen_cannot_be_framed_or_read_by_another_page(hub) -> None:
    """다른 페이지가 화면을 프레임에 넣어 클릭을 가로채거나(클릭재킹), fetch로 읽지 못한다(CORS 헤더 없음)."""
    with _get(hub["base"] + "/", {"Origin": EVIL}) as response:
        assert response.headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert "Access-Control-Allow-Origin" not in response.headers


def test_another_page_cannot_read_records(hub) -> None:
    """기록(사용 시간)을 담은 응답에 다른 출처의 CORS 허용이 붙지 않는다 — 브라우저가 그 페이지에 응답을 넘기지 않는다."""
    url = hub["base"] + "/api/goals"
    with _get(url, {"Origin": EVIL}) as response:
        assert "Access-Control-Allow-Origin" not in response.headers
    with _get(url, {"Origin": "http://localhost:8787" if hub["port"] != 8787 else "http://localhost:1"}) as response:
        assert "Access-Control-Allow-Origin" not in response.headers  # 같은 PC라도 이 hub가 아닌 포트는 다른 출처다


def test_another_page_cannot_write(hub) -> None:
    """쓰기(목표 만들기·브라우저 열기)와 그 사전 요청은 다른 출처에서 403이다."""
    assert _status(_post_json(hub["base"] + "/api/goals", {"name": "x"}, EVIL)) == 403
    assert _status(_post_json(hub["base"] + "/api/app/open-in-browser", {"route": "#/"}, EVIL)) == 403
    preflight = urllib.request.Request(hub["base"] + "/api/goals", headers={"Origin": EVIL}, method="OPTIONS")
    assert _status(preflight) == 403
    assert hub["opened"] == []


def test_a_rebinding_host_cannot_get_even_the_screen(hub) -> None:
    """DNS 리바인딩(공격자 도메인이 127.0.0.1을 가리킴)은 Host가 로컬이 아니라 화면 파일도 403이다."""
    assert _status(urllib.request.Request(hub["base"] + "/", headers={"Host": "evil.example:8787"})) == 403


def test_the_hub_trusts_its_own_address_under_both_local_names(hub) -> None:
    """브라우저로 `localhost:<포트>`를 열어도 같은 hub다 — 그 화면의 읽기·쓰기도 받는다."""
    for origin in (f"http://127.0.0.1:{hub['port']}", f"http://localhost:{hub['port']}"):
        with _get(hub["base"] + "/api/goals", {"Origin": origin}) as response:
            assert response.headers["Access-Control-Allow-Origin"] == origin


def test_the_default_handler_trusts_the_default_hub_address() -> None:
    assert hub_origins(8787) <= _Handler.allowed_origins


# --- 브라우저에서 열기 ---


def test_open_in_browser_opens_the_same_screen_on_this_hub(hub) -> None:
    origin = f"http://127.0.0.1:{hub['port']}"
    assert _status(_post_json(hub["base"] + "/api/app/open-in-browser", {"route": "#/process/chrome.exe"}, origin)) == 204
    assert hub["opened"] == [f"http://127.0.0.1:{hub['port']}/#/process/chrome.exe"]


@pytest.mark.parametrize(
    "body",
    [{"route": "javascript:alert(1)"}, {"route": "https://evil.example"}, {"route": "#/a b"}, {"route": "#/" + "a" * 3000}, {"route": 3}, {}],
)
def test_open_in_browser_takes_only_a_screen_address(hub, body) -> None:
    """여는 주소는 이 hub의 화면뿐이다 — 화면 주소(`#/...`) 모양이 아니면 열지 않는다."""
    origin = f"http://127.0.0.1:{hub['port']}"
    assert _status(_post_json(hub["base"] + "/api/app/open-in-browser", body, origin)) == 400
    assert hub["opened"] == []


def test_open_in_browser_reports_when_no_browser_opened(hub, monkeypatch) -> None:
    monkeypatch.setattr(_Handler, "browser_opener", staticmethod(lambda url: False))
    origin = f"http://127.0.0.1:{hub['port']}"
    assert _status(_post_json(hub["base"] + "/api/app/open-in-browser", {"route": "#/"}, origin)) == 503


def test_the_longest_process_name_still_opens_in_the_browser() -> None:
    """프로세스 이름은 UTF-16 255자까지 된다 — 화면이 encodeURIComponent로 늘린 상세 주소도 받아야 한다."""
    from urllib.parse import quote

    longest = "가" * 251 + ".exe"  # 255자, 한 자가 `%XX%XX%XX` 9글자가 된다
    assert page_url(8787, "#/process/" + quote(longest, safe="")) is not None


def test_page_url_rule() -> None:
    assert page_url(8787, "#/") == "http://127.0.0.1:8787/#/"
    assert page_url(8787, "#/goal/3/alerts") == "http://127.0.0.1:8787/#/goal/3/alerts"
    assert page_url(8787, "#/process/%ED%81%AC%EB%A1%AC.exe") is not None
    assert page_url(8787, "/#/") is None
