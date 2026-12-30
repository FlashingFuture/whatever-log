"""옛 이름 — 부분(`store.alerts`·`store.reports`·`store.sync`·`store.days`)으로 나누기 전의 GoalStore 메서드 이름.

다른 폴더의 호출부를 새 이름으로 옮기는 동안만 둔다. 다 옮기면 이 파일과 GoalStore의 상속을 지운다.
"""

from typing import Any

from goals.store.alerts import AlertStore
from goals.store.reports import ReportStore
from goals.store.snapshots import SnapshotStore
from goals.store.sync import SyncStore


class LegacyNames:
    alerts: AlertStore
    reports: ReportStore
    sync: SyncStore
    days: SnapshotStore

    def list_alerts(self, *args: Any, **kwargs: Any) -> Any:
        return self.alerts.list(*args, **kwargs)

    def get_alert(self, *args: Any, **kwargs: Any) -> Any:
        return self.alerts.get(*args, **kwargs)

    def create_alert(self, *args: Any, **kwargs: Any) -> Any:
        return self.alerts.create(*args, **kwargs)

    def update_alert(self, *args: Any, **kwargs: Any) -> Any:
        return self.alerts.update(*args, **kwargs)

    def delete_alert(self, *args: Any, **kwargs: Any) -> Any:
        return self.alerts.delete(*args, **kwargs)

    def fired_alert_ids(self, *args: Any, **kwargs: Any) -> Any:
        return self.alerts.fired_ids(*args, **kwargs)

    def mark_alert_fired(self, *args: Any, **kwargs: Any) -> Any:
        return self.alerts.mark_fired(*args, **kwargs)

    def report_settings(self, *args: Any, **kwargs: Any) -> Any:
        return self.reports.settings(*args, **kwargs)

    def set_report_settings(self, *args: Any, **kwargs: Any) -> Any:
        return self.reports.set_settings(*args, **kwargs)

    def daily_report(self, *args: Any, **kwargs: Any) -> Any:
        return self.reports.get(*args, **kwargs)

    def write_daily_report(self, *args: Any, **kwargs: Any) -> Any:
        return self.reports.write(*args, **kwargs)

    def mark_report_notified(self, *args: Any, **kwargs: Any) -> Any:
        return self.reports.mark_notified(*args, **kwargs)

    def set_reflection(self, *args: Any, **kwargs: Any) -> Any:
        return self.reports.set_reflection(*args, **kwargs)

    def report_schedule(self, *args: Any, **kwargs: Any) -> Any:
        return self.reports.schedule(*args, **kwargs)

    def set_report_schedule(self, *args: Any, **kwargs: Any) -> Any:
        return self.reports.set_schedule(*args, **kwargs)

    def delete_report_schedule(self, *args: Any, **kwargs: Any) -> Any:
        return self.reports.delete_schedule(*args, **kwargs)

    def clear_report_schedules(self, *args: Any, **kwargs: Any) -> Any:
        return self.reports.clear_schedules(*args, **kwargs)

    def generation(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.generation(*args, **kwargs)

    def get_meta(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.get_meta(*args, **kwargs)

    def set_meta(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.set_meta(*args, **kwargs)

    def sync_links(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.links(*args, **kwargs)

    def set_sync_state(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.set_state(*args, **kwargs)

    def link_remote(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.link_remote(*args, **kwargs)

    def mark_pushed(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.mark_pushed(*args, **kwargs)

    def unlink(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.unlink(*args, **kwargs)

    def apply_remote(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.apply_remote(*args, **kwargs)

    def create_from_remote(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.create_from_remote(*args, **kwargs)

    def pending_deletions(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.pending_deletions(*args, **kwargs)

    def clear_deletion(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.clear_deletion(*args, **kwargs)

    def reset_sync(self, *args: Any, **kwargs: Any) -> Any:
        return self.sync.reset(*args, **kwargs)

    def snapshot_today(self, *args: Any, **kwargs: Any) -> Any:
        return self.days.record_today(*args, **kwargs)
