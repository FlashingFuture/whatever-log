"""보고서 알림 — 받을 시각이 지나면 어제의 하루 보고서를 작성하고 "준비됐다"를 알린다(docs/goals.md "하루 보고서"). 알린 표시도 먼저 적는다."""

import logging
import sqlite3
from datetime import date, datetime, timedelta, tzinfo
from datetime import time as clock_time
from pathlib import Path

from common.app_links import report_url
from goals import GoalStore, ReportSettings, local_time
from reports import earliest_write_at, write_report

from notifier.alert_check import Notify
from notifier.toast import show_toast

logger = logging.getLogger("notifier")


def report_notice(goal_count: int) -> tuple[str, str]:
    """"준비됐다" 알림의 제목과 본문. 목표 수만 싣는다 — 목표 이름·시간은 잠금 화면에 보이지 않게 알림에 싣지 않는다."""
    return "어제 보고서가 준비됐어요", f"목표 {goal_count}개의 하루를 정리했어요. 눌러서 보고, 회고도 남겨 보세요."


def report_send_at(settings: ReportSettings, today: date, tz: tzinfo | None = None) -> datetime:
    """오늘 어제 보고서를 알릴 시각: 받을 시각과 작성할 수 있는 가장 이른 시각(오늘 00:05) 중 늦은 쪽."""
    chosen = local_time(today, clock_time.fromisoformat(settings.send_time), tz)
    return max(chosen, earliest_write_at(today - timedelta(days=1), tz))


def check_report_once(
    goals_db: Path, recorder_db: Path, *, now: datetime, notify: Notify = show_toast, tz: tzinfo | None = None
) -> bool:
    """받을 시각이 지났으면 어제 보고서를 작성하고(이미 있으면 그대로) "준비됐다" 알림을 띄운다. 띄웠으면 True.

    알리지 않는 경우: 알림이 꺼짐 / 오늘의 받을 시각 전 / 그 시각이 지난 뒤에 설정을 바꿈(바꾸자마자 뜨지 않게) / 이미 알림 / 보고서에 목표가 없음.
    날이 바뀌면 그 전날 몫은 알리지 않는다(어제만 본다 — 보고서는 앱에서 열 때 작성된다). 알림 규칙(`check_once`)과 따로 부른다.
    """
    today = now.date()
    yesterday = today - timedelta(days=1)
    with GoalStore(goals_db) as store:
        settings = store.reports.settings()
        if not settings.enabled:
            return False
        send_at = report_send_at(settings, today, tz)
        if now < send_at:
            return False
        if settings.updated_at is not None and datetime.fromisoformat(settings.updated_at) > send_at:
            return False
        existing = store.reports.get(yesterday)
        if existing is not None and existing.notified_at is not None:
            return False
        try:
            report = write_report(store, recorder_db, yesterday, now=now, tz=tz)
        except sqlite3.Error:
            logger.warning("기록 DB를 읽지 못해 어제 보고서를 이번에는 작성하지 않습니다.", exc_info=True)
            return False
        if report is None or not report.goals:
            return False
        if not store.reports.mark_notified(yesterday, settings):
            return False  # 다른 곳에서 먼저 알렸거나, 작성하는 사이에 설정이 바뀌었다(다음 확인에서 바뀐 설정으로 다시 본다)
        title, body = report_notice(len(report.goals))
        if notify(title, body, report_url(yesterday)):
            logger.info("어제(%s) 보고서 알림을 띄웠습니다.", yesterday.isoformat())
            return True
        logger.warning("어제(%s) 보고서 알림을 띄우지 못했습니다. 오늘은 다시 알리지 않습니다.", yesterday.isoformat())
        return False
