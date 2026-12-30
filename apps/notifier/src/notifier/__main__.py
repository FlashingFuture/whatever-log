"""알림 에이전트: 목표의 알림 규칙을 주기적으로 확인해 마감 시각까지 하지 않았으면 Windows 알림을 띄우고, 정한 시각에 어제의 하루 보고서를
작성해 "준비됐다" 알림을 띄운다 (docs/goals.md).

hub·창과 별개의 프로세스다(창이 닫혀 있어도 알림이 가야 하므로). 일정 간격으로 goals.db의 알림 규칙을 읽고, 규칙이 있을 때만 recorder.db(읽기
전용)에서 오늘의 활성 시간을 재서 `goals.due_alerts`로 알릴 것을 가린다. **판단과 알림은 모두 이 PC 안에서 끝난다** — 서버를 부르지 않고 프로세스·
목표 이름이 PC 밖으로 나가지 않는다(그래서 로그인하지 않아도 동작한다).

같은 규칙은 하루에 한 번만 알린다. 알림을 띄우기 **전에** "오늘 알렸다"를 적는다 — 적은 뒤 알림이 실패하면 그날은 알리지 못하지만, 반대로(알린 뒤 적기)
하면 적기 전에 죽었을 때 같은 알림이 반복될 수 있다. 알림은 부가 기능이라 하나를 놓치는 쪽이 덜 해롭다. 보고서 알림도 같은 순서다(`notified_at`).

사용법:
    uv run python -m notifier                # 1분마다 계속
    uv run python -m notifier --once         # 한 번만 확인하고 끝(시험·수동 실행)
    uv run python -m notifier --test         # 알림이 뜨는지 확인하는 시험 알림 하나를 띄우고 끝
    uv run python -m notifier --test-report  # 보고서 알림 문구를 띄우고 끝(보고서를 작성하지 않는다)
"""

import argparse
import logging
import math
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from common.app_links import HOME_URL, report_url
from common.exit_codes import EXIT_ALREADY_RUNNING, EXIT_ARGUMENT_ERROR
from common.memory import keep_trimmed
from common.paths import data_path, goals_db_path, recorder_db_path
from goals import SchemaVersionError
from supervision.heartbeat import beat
from supervision.lock import AlreadyRunningError, acquire_lock
from supervision.log_setup import configure_logging

from notifier.alert_check import Notify, check_once
from notifier.report_check import check_report_once, report_notice
from notifier.toast import show_toast

DEFAULT_INTERVAL_SECONDS = 60.0
MIN_INTERVAL_SECONDS = 5.0

_APP_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_LOCK_PATH = data_path(_APP_DIR, "notifier.lock")
DEFAULT_LOG_PATH = data_path(_APP_DIR, "notifier.log", subdir="logs")
DEFAULT_RECORDER_DB = recorder_db_path()
# hub와 같은 목표 DB를 쓴다(common.paths.goals_db_path).
DEFAULT_GOALS_DB = goals_db_path()

logger = logging.getLogger("notifier")

def _interval_type(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"'{value}'는 숫자가 아니에요.") from exc
    if not math.isfinite(parsed) or parsed < MIN_INTERVAL_SECONDS:
        raise argparse.ArgumentTypeError(f"주기는 {MIN_INTERVAL_SECONDS}초 이상의 유한한 숫자여야 해요.")
    return parsed


def main(
    argv: list[str] | None = None,
    *,
    sleep: Callable[[float], None] = time.sleep,
    notify: Notify = show_toast,
    clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
) -> int:
    """에이전트를 실행한다(--once·--test가 아니면 계속 돈다). 종료 코드를 돌려준다."""
    parser = argparse.ArgumentParser(
        description="whatever.log 알림 에이전트",
        # `--inter 600` 같은 축약을 받으면 supervisor(정확한 `--interval`만 읽는다)와 주기를 다르게 읽어 박동 허용 시간이 어긋난다
        allow_abbrev=False,
    )
    parser.add_argument("--interval", type=_interval_type, default=DEFAULT_INTERVAL_SECONDS, help="확인 주기(초)")
    parser.add_argument("--once", action="store_true", help="한 번만 확인하고 끝낸다")
    parser.add_argument("--test", action="store_true", help="시험 알림 하나를 띄우고 끝낸다")
    parser.add_argument("--test-report", action="store_true", help="보고서 알림 문구를 띄우고 끝낸다(보고서는 작성하지 않는다)")
    parser.add_argument("--goals-db", type=Path, default=DEFAULT_GOALS_DB)
    parser.add_argument("--db-path", type=Path, default=DEFAULT_RECORDER_DB, help="recorder.db 경로")
    parser.add_argument("--lock-path", type=Path, default=DEFAULT_LOCK_PATH)
    parser.add_argument("--log-path", type=Path, default=DEFAULT_LOG_PATH)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return EXIT_ARGUMENT_ERROR if exit_.code else 0

    configure_logging(logger, args.log_path)
    if args.test:
        ok = notify("whatever.log", "알림이 잘 보이나요? 이 알림은 시험용이에요. 누르면 앱이 열려요.", HOME_URL)
        return 0 if ok else 1
    if args.test_report:
        title, body = report_notice(1)
        ok = notify(title, body, report_url(clock().date() - timedelta(days=1)))
        return 0 if ok else 1

    keep_trimmed()  # 쉬는 시간이 긴 백그라운드 프로세스 — 안 쓰는 물리 메모리를 돌려준다(common.memory)
    try:
        lock = acquire_lock(args.lock_path)
    except AlreadyRunningError:
        logger.exception("시작하지 못했습니다.")
        return EXIT_ALREADY_RUNNING

    try:
        while True:
            beat()  # supervisor에게 "살아서 돌고 있다"를 알린다(멈추면 supervisor가 다시 띄운다). 확인이 실패해도 돌고 있으니 결과와 무관하게 낸다
            # 알림 규칙과 보고서 알림은 따로 확인한다(한쪽의 오류가 다른 쪽을 막지 않게)
            for check in (check_once, check_report_once):
                try:
                    check(args.goals_db, args.db_path, now=clock(), notify=notify)
                except SchemaVersionError as error:
                    logger.error("%s", error)
                    return 1  # 더 새 프로그램이 만든 DB — 다시 시도해도 같다
                except Exception:  # 한 번의 예상 못 한 오류가 에이전트를 죽이지 않게(다음 주기에 다시)
                    logger.exception("알림을 확인하는 중 예상하지 못한 오류가 났습니다.")
            beat()
            if args.once:
                return 0
            sleep(args.interval)
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
