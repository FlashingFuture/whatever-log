import pytest
from common import app_links


def test_a_goal_address_carries_only_the_goal_id_and_maps_to_its_screen() -> None:
    url = app_links.goal_url(42)

    assert url == "whatever-log://goal/42"
    assert app_links.route_from_url(url) == "#/goal/42"
    assert app_links.route_from_url(url + "/") == "#/goal/42"


@pytest.mark.parametrize("url", ["whatever-log://home", "whatever-log://goal/x", "whatever-log://goal/1/../../etc", "https://evil.example", ""])
def test_any_other_address_opens_home(url) -> None:
    assert app_links.route_from_url(url) == app_links.HOME_ROUTE


@pytest.mark.parametrize(("route", "valid"), [("#/", True), ("#/goal/3", True), ("#/goal/", False), ("#/process/a.exe", False), ("javascript:x", False)])
def test_the_window_accepts_only_home_and_goal_routes(route, valid) -> None:
    assert app_links.is_valid_route(route) is valid
