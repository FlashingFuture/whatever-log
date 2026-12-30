"""창이 열 hub가 hub 포트에서 답하는지 확인한다: hub / 다른 프로그램 / 아무도 듣지 않음, 그리고 열지 못했을 때 창에 보일 안내.

hub를 불러오지 않는다(포트와 Server 헤더 이름은 `common.ports`) — 창 프로세스가 무거운 hub 모듈을 싣지 않게.
"""

import http.client
import time
from collections.abc import Callable

from common.ports import HUB_PORT, HUB_SERVER_NAME

#: 8787에서 답한 것: hub / 다른 프로그램 / 아무도 듣지 않음.
HUB_READY, OTHER_PROGRAM, NO_ANSWER = "ready", "other", "none"


def probe_hub(port: int = HUB_PORT, timeout: float = 1.0) -> str:
    """그 포트에서 답하는 것이 hub인지 본다(응답의 Server 헤더 — `common.ports.HUB_SERVER_NAME`).

    헤더만으로 정하고 본문은 기다리지 않는다 — 다른 프로그램이 헤더 뒤 본문을 늦게 보내도 "답이 없다"가 아니라 "다른 프로그램"으로 알린다.
    """
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/", headers={"Host": f"127.0.0.1:{port}"})
        server = connection.getresponse().getheader("Server") or ""
    except (OSError, http.client.HTTPException):
        return NO_ANSWER
    finally:
        connection.close()
    return HUB_READY if server.split(" ")[0] == HUB_SERVER_NAME else OTHER_PROGRAM


def wait_for_hub(port: int, timeout: float, probe: Callable[[int], str] = probe_hub) -> str:
    """hub가 답할 때까지 기다린다. 다른 프로그램이 답하면 기다리지 않고 바로 알린다(그 프로그램이 비켜 주지 않는 한 hub는 그 포트를 쓰지 못한다)."""
    deadline = time.monotonic() + timeout
    while True:
        answer = probe(port)
        if answer != NO_ANSWER or time.monotonic() >= deadline:
            return answer
        time.sleep(0.2)


#: hub를 열지 못했을 때 창에 보이는 안내(docs/install-and-run.md "문제가 생기면").
OTHER_PROGRAM_MESSAGE = (
    f"화면을 열지 못했어요.\n127.0.0.1:{HUB_PORT}을 다른 프로그램이 쓰고 있어요. 그 프로그램을 끈 뒤 whatever.log를 다시 열어 주세요."
)
NO_ANSWER_MESSAGE = (
    "화면을 열지 못했어요.\n화면 서버(hub)가 아직 답하지 않아요. 잠시 뒤 아래 '다시 시도'를 눌러 주세요.\n"
    "계속되면 시작 메뉴에서 whatever.log를 다시 열거나, 로그(hub-supervisor.log, hub.log)를 확인해 주세요."
)
