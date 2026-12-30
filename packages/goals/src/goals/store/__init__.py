"""goals.db 저장. GoalStore가 목표를 맡고, 딸린 부분(스냅샷·알림·보고서·동기화·할 일)은 같은 연결(GoalsDb)을 나눠 받는 파일마다 따로 있다."""

from goals.store.db import META_ACCOUNT_EMAIL, META_DEVICE_ID, META_GENERATION, META_SYNC_ENABLED, GoalsDb
from goals.store.goal_store import GoalListener, GoalStore
from goals.store.schema import SCHEMA_VERSION
from goals.store.tasks import TaskDb, TaskStore

__all__ = [
    "META_ACCOUNT_EMAIL",
    "META_DEVICE_ID",
    "META_GENERATION",
    "META_SYNC_ENABLED",
    "SCHEMA_VERSION",
    "GoalListener",
    "GoalStore",
    "GoalsDb",
    "TaskDb",
    "TaskStore",
]
