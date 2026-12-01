"""recorder 워커를 자식 프로세스로 띄우고, 비정상 종료하면 다시 띄운다.

ActivityWatch의 aw-qt가 aw-watcher-window/aw-watcher-afk를 감시하는 것과 같은
패턴이다(docs/recorder-sqlite-design.md "나중에 고려할 것" 참고). Windows
서비스는 쓰지 않는다 — 서비스는 Session 0에 격리돼서 recorder가 필요로 하는
사용자 데스크톱(GetForegroundWindow 등)에 접근할 수 없다. 대신 이 supervisor를
로그인 시 실행되게 등록하고(Registry Run 키 또는 시작 폴더), 크래시 복구는
공통 모듈(packages/supervision)에 구현해두고 여기서는 "어떤 종료 코드가
재시도해도 안 풀리는 상황인지"만 알려준다 — hub(apps/hub)도 같은 모듈을
쓴다(docs/2026-10-hub-architecture.md 참고).

recorder.__main__과 같은 방식(log_setup.configure_logging)으로 로그를 남긴다 —
둘 다 pythonw.exe로 콘솔 없이 실행되는 전제라서, "recorder가 왜 죽었는지"뿐
아니라 "supervisor가 왜/언제 재시작했는지"도 추적할 수 있어야 한다. 같은 파일을
두 프로세스가 공유하면 로테이션 시점에 부딪힐 수 있어 로그 파일은 따로 둔다
(recorder.log / supervisor.log).

사용법: python -m recorder.supervisor --interval 15
(recorder.__main__이 받는 인자를 그대로 전달한다)
"""

import logging
import sys
from pathlib import Path

from common.memory import keep_trimmed
from common.paths import data_path
from supervision.log_setup import configure_logging
from supervision.supervisor import standard_exit_classifier, supervise

DEFAULT_LOG_PATH = data_path(Path(__file__).resolve().parent.parent.parent, "supervisor.log", subdir="logs")

logger = logging.getLogger("recorder.supervisor")


#: 재시도해도 안 풀리는 종료 코드면 멈출 사유를, 크래시면 None을 돌려준다(공통 기준).
_classify_exit = standard_exit_classifier("recorder")


def main() -> None:
    """recorder를 실행하고, 비정상 종료면 잠깐 쉬었다가 재시작한다(supervise() 위임)."""
    configure_logging(logger, DEFAULT_LOG_PATH)
    keep_trimmed()  # 쉬는 시간이 긴 백그라운드 프로세스 — 안 쓰는 물리 메모리를 돌려준다(common.memory)
    args = sys.argv[1:]

    supervise(
        [sys.executable, "-m", "recorder", *args],
        logger=logger,
        classify_exit=_classify_exit,
    )


if __name__ == "__main__":
    main()
