"""자식 프로세스를 띄우고, 비정상 종료하면 재시작하는 범용 supervisor 루프.

원래 recorder 전용으로 있었다(apps/recorder) — hub도 똑같은 모양의 문제(자식
프로세스를 띄우고, 크래시면 재시작하되 크래시 루프는 포기하고 멈춘다)를
풀어야 해서 공통 모듈로 뺐다. "어떤 종료 코드가 재시도해도 안 풀리는
상황인지"는 호출부마다 다르므로(recorder는 EXIT_ARGUMENT_ERROR/
EXIT_ALREADY_RUNNING, hub는 EXIT_ALREADY_RUNNING만) classify_exit 콜백으로
받는다.
"""

import logging
import os
import subprocess
import time
from collections.abc import Callable
from threading import Event

from common.exit_codes import EXIT_ALREADY_RUNNING, EXIT_ARGUMENT_ERROR

from supervision.heartbeat import ENV_VAR, Heartbeat, HeartbeatWatch

RESTART_DELAY_SECONDS = 5.0

# 디스크 꽉 찬 경우나 DB 영구 손상처럼 재시도해도 절대 안 풀리는 문제를
# classify_exit로 미리 분류해둘 수는 없다. 대신 "뜨자마자 바로 죽는" 패턴이
# 연속으로 반복되면 크래시 루프로 보고 재시작을 멈춘다.
MAX_CONSECUTIVE_FAILURES = 5
# 이 시간 이상 버티고 나서 죽은 거라면 크래시 루프가 아니라 "오래 쓰다가 가끔
# 한 번씩 죽은 것"으로 보고 연속 실패 횟수를 리셋한다.
MIN_STABLE_RUN_SECONDS = 60.0


def standard_exit_classifier(program: str) -> Callable[[int], str | None]:
    """앱 공통 종료 코드(`common.exit_codes`)로 `classify_exit`를 만든다 — 자식을 감시하는 곳마다 같은 기준을 쓰게 하려는 것.

    정상 종료(0)는 더 돌 필요가 없고, 인자 오류는 같은 인자로 다시 띄워도 똑같이 실패하며, 이미 실행 중(다른 프로세스가 lock을 잡음)은 크래시가
    아니라서 재시도하면 로그만 쌓인다 — 셋 다 재시작하지 않는다. 그 외는 미리 분류할 수 없어(디스크 가득 등) None을 돌려 크래시로 보게 한다.
    앱에만 있는 종료 코드가 생기면 그 앱이 이 결과를 감싸서 더 분류한다. `program`은 로그에 남길 이름이다.
    """

    def classify(exit_code: int) -> str | None:
        if exit_code == 0:
            return f"{program}: 정상 종료했습니다"
        if exit_code == EXIT_ARGUMENT_ERROR:
            return f"{program}: 인자가 잘못되었습니다"
        if exit_code == EXIT_ALREADY_RUNNING:
            return f"{program}: 다른 인스턴스가 이미 실행 중입니다"
        return None

    return classify


def supervise(
    command: list[str],
    *,
    logger: logging.Logger,
    classify_exit: Callable[[int], str | None],
    restart_delay_seconds: float = RESTART_DELAY_SECONDS,
    max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
    min_stable_run_seconds: float = MIN_STABLE_RUN_SECONDS,
    stop_event: Event | None = None,
    heartbeat: Heartbeat | None = None,
) -> None:
    """command를 자식 프로세스로 띄우고, 비정상 종료하면 재시작한다.

    classify_exit(exit_code)가 문자열을 반환하면 "재시도해도 안 풀리는
    상황"으로 보고 그 문자열을 사유로 로그에 남긴 뒤 멈춘다(정상 종료, 인자
    오류, 이미 실행 중 등 호출부가 아는 특수 케이스). None을 반환하면
    크래시로 보고, min_stable_run_seconds도 못 버틴 실패가
    max_consecutive_failures번 연속되면 크래시 루프로 판단해 포기한다.

    stop_event가 주어지고 밖에서 set되면(예: desktop이 창을 닫을 때), 지금
    떠 있는 자식 프로세스를 종료시키고 더 재시작하지 않고 바로 리턴한다.
    stop_event를 안 주면 내부적으로 아무도 안 건드리는 Event를 만들어 쓴다
    (recorder처럼 "이 프로세스가 끝날 때까지" 영원히 감시하는 경우).

    heartbeat를 주면 "떠 있지만 멈춘" 자식도 잡는다(supervision.heartbeat). 자식이 박동(`beat()`)을 허용 시간 넘게 내지 않으면 종료시키고 크래시와 같은
    규칙으로 다시 띄운다 — 뜨자마자 계속 멈추면(연속 실패) 포기하는 것도 같다. 에이전트마다 다른 것은 주기뿐이라 허용 시간만 받고, 감시·종료·재시작·포기는
    여기서 한다. 주지 않으면 이전과 똑같이 "프로세스가 끝났을 때"만 반응한다.
    """
    stop_event = stop_event if stop_event is not None else Event()
    consecutive_failures = 0

    while not stop_event.is_set():
        logger.info("%s를 시작합니다", command)
        started_at = time.monotonic()
        if heartbeat is None:
            process = subprocess.Popen(command)
            watch = None
        else:
            watch = HeartbeatWatch(heartbeat, started_at=started_at)  # 이전 실행의 박동 파일을 지운 뒤 자식을 띄운다
            process = subprocess.Popen(command, env={**os.environ, ENV_VAR: str(heartbeat.path)})
        hung = False
        never_beat = False

        while process.poll() is None:
            if stop_event.wait(timeout=0.2):
                logger.info("중지 요청을 받아 %s를 종료합니다", command)
                _terminate(process, command, logger)
                return
            if watch is not None and watch.is_hung(time.monotonic()):
                logger.warning(
                    "%s가 %.0f초 넘게 박동이 없어 멈춘 것으로 보고 종료합니다.", command, watch.silent_seconds_limit
                )
                _terminate(process, command, logger)
                hung = True
                never_beat = not watch.has_beaten
                break

        exit_code = process.returncode
        ran_for_seconds = time.monotonic() - started_at

        # 우리가 종료시킨 것은 크래시로 본다 — 종료 코드가 무엇이든(우리가 죽인 값이 "정상 종료"와 겹칠 수 있다) 재시작 대상이다.
        stop_reason = None if hung else classify_exit(exit_code)
        if stop_reason is not None:
            logger.info("%s (exit code %d). 재시작하지 않고 멈춥니다.", stop_reason, exit_code)
            return

        # 첫 박동도 없이 멈춘 실행은 오래 기다렸어도(시작 유예가 안정 실행 시간보다 길다) 일을 시작하지 못한 것이라 안정 실행으로 세지 않는다 —
        # 세면 연속 실패 횟수가 계속 리셋돼 "뜨자마자 계속 멈추는" 자식을 영영 포기하지 못한다.
        if ran_for_seconds >= min_stable_run_seconds and not never_beat:
            consecutive_failures = 0
        else:
            consecutive_failures += 1

        if consecutive_failures >= max_consecutive_failures:
            logger.error(
                "%s가 %s초도 못 버티고 연속 %d번 비정상 종료했습니다"
                " (exit code %d). 같은 문제가 반복되는 것으로 보여 재시작을 멈춥니다.",
                command,
                min_stable_run_seconds,
                consecutive_failures,
                exit_code,
            )
            return

        logger.warning(
            "%s가 비정상 종료했습니다 (exit code %d, 연속 실패 %d/%d). %s초 후 재시작합니다.",
            command,
            exit_code,
            consecutive_failures,
            max_consecutive_failures,
            restart_delay_seconds,
        )
        if stop_event.wait(timeout=restart_delay_seconds):
            logger.info("중지 요청을 받아 재시작을 멈춥니다.")
            return


def _terminate(process: subprocess.Popen, command: list[str], logger: logging.Logger) -> None:
    """자식을 종료시킨다. terminate()에 5초 안에 안 죽으면 kill()한다.

    멈춰 있는 프로세스를 그냥 두고 리턴하면 포트/lock을 쥔 채로 좀비가 남는다 — 다음 실행이 "이미 실행 중"으로 막혀 버린다.
    """
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        logger.warning("%s가 5초 안에 종료되지 않아 강제 종료합니다", command)
        process.kill()
        process.wait()
