"""창은 하나만: 두 번째 실행이 첫 창에 화면 주소를 넘기는 통로."""

import os
import socket
import threading

from desktop.single_instance import HandoffListener, send_to_running_window


def test_a_route_handed_over_reaches_the_first_window(tmp_path) -> None:
    received: list[str] = []
    arrived = threading.Event()

    def on_route(route: str) -> None:
        received.append(route)
        arrived.set()

    listener = HandoffListener(tmp_path / "desktop.port", on_route)
    listener.start()
    try:
        assert send_to_running_window(tmp_path / "desktop.port", "#/goal/3", timeout=2) is True
        assert arrived.wait(2)
    finally:
        listener.close()

    assert received == ["#/goal/3"]
    assert not (tmp_path / "desktop.port").exists()  # 닫으면 자기 포트 파일을 지운다


def test_a_route_the_window_must_not_open_is_refused(tmp_path) -> None:
    """이 PC의 다른 프로그램도 통로에 닿을 수 있다 — 홈·목표 개요 말고는 받지 않는다."""
    received: list[str] = []
    listener = HandoffListener(tmp_path / "desktop.port", received.append)
    listener.start()
    try:
        port, pid = map(int, (tmp_path / "desktop.port").read_text(encoding="ascii").split())
        assert pid == os.getpid()  # 두 번째 실행은 이 pid에만 포그라운드를 허락한다
        with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
            connection.sendall(b'{"route": "javascript:alert(1)"}' + b"\n")
            assert connection.makefile("rb").readline().strip() == b"no"
        assert send_to_running_window(tmp_path / "desktop.port", "#/process/x.exe", timeout=0.3) is False
    finally:
        listener.close()

    assert received == []


def test_without_a_first_window_the_handover_gives_up(tmp_path) -> None:
    assert send_to_running_window(tmp_path / "missing.port", "#/", timeout=0.3) is False


def test_a_slow_window_does_not_block_the_next_handover(tmp_path) -> None:
    """창을 옮기는 일이 오래 걸려도(페이지가 뜨기를 기다리는 중) 통로는 다음 요청에 바로 답한다."""
    release = threading.Event()
    received: list[str] = []

    def slow(route: str) -> None:
        release.wait(5)
        received.append(route)

    listener = HandoffListener(tmp_path / "desktop.port", slow)
    listener.start()
    try:
        assert send_to_running_window(tmp_path / "desktop.port", "#/goal/1", timeout=1) is True
        assert send_to_running_window(tmp_path / "desktop.port", "#/goal/2", timeout=1) is True
        release.set()
        for _ in range(50):
            if len(received) == 2:
                break
            threading.Event().wait(0.05)
    finally:
        listener.close()

    assert received == ["#/goal/1", "#/goal/2"]  # 받은 순서대로
