"""hub를 자식 프로세스로 띄우고, 비정상 종료하면 다시 띄운다.

hub는 화면(앱 창·브라우저 탭)이 여는 고정 주소(`http://127.0.0.1:8787/`)에서 늘 응답해야 해서, 기록기처럼 로그인 시 자동으로 뜨는 상시 구성 요소다
(docs/hub.md). 로그인 시 자동으로 띄우는 대상은 hub 자신이 아니라 이 supervisor다 — pythonw.exe로 콘솔 없이 돌고, hub가 죽으면 잠깐 쉬었다가
다시 띄운다(공통 루프는 packages/supervision). 로그는 hub 자신의 로그(hub.log)와 겹치지 않게 hub-supervisor.log에 따로 남긴다.

사용법: python -m hub.supervisor   (hub가 받는 인자를 그대로 전달한다)
"""

import logging
import sys
from pathlib import Path

from common.memory import keep_trimmed
from common.paths import data_path
from supervision.log_setup import configure_logging
from supervision.supervisor import standard_exit_classifier, supervise

_APP_DIR = Path(__file__).resolve().parents[2]
DEFAULT_LOG_PATH = data_path(_APP_DIR, "hub-supervisor.log", subdir="logs")

logger = logging.getLogger("hub.supervisor")

#: 재시도해도 안 풀리는 종료 코드면 멈출 사유를, 크래시면 None을 돌려준다(공통 기준).
_classify_exit = standard_exit_classifier("hub")


def main() -> None:
    """hub를 실행하고, 비정상 종료면 잠깐 쉬었다가 재시작한다(supervise() 위임)."""
    configure_logging(logger, DEFAULT_LOG_PATH)
    keep_trimmed()  # 쉬는 시간이 긴 백그라운드 프로세스 — 안 쓰는 물리 메모리를 돌려준다(common.memory)
    supervise([sys.executable, "-m", "hub", *sys.argv[1:]], logger=logger, classify_exit=_classify_exit)


if __name__ == "__main__":
    main()
