"""목표 동기화 확인 창(계획·적용)과 모든 기기의 합계(`SyncPort`, docs/account-and-sync.md)."""

import threading
import time
from collections.abc import Collection
from pathlib import Path
from typing import Any

from goals import META_SYNC_ENABLED

from hub.cloud_adapter.session import CloudSession, open_goals, same_login, session_key
from hub.cloud_ports import SyncProblem

# 모든 기기 합계(서버에서 받는다)를 기억해 두는 시간. 홈 화면이 15초마다 다시 불러와서, 그때마다 서버를 부르지 않게 한다.
# 다른 기기의 기록은 에이전트가 5분마다 올리므로 1분 늦는 것은 눈에 띄지 않는다.
TOTALS_CACHE_SECONDS = 60.0
_TOTALS_CACHE_MAX = 32


def _now() -> float:
    """합계 캐시가 쓰는 시계(단조 시계). 시험이 이것만 바꿀 수 있게 따로 둔다 — 표준 `time` 모듈을 바꾸면 같은 프로세스의 서버·소켓 코드까지 영향을 받는다."""
    return time.monotonic()


class SyncAdapter:
    """확인 창은 goalsync로 계획을 만들어 적용하고, 합계는 서버에서 받아 1분 동안 기억한다."""

    def __init__(self, session: CloudSession) -> None:
        self._session = session
        # (세션 키, 시작일, 끝일) → (받은 시각, {서버 목표 id: 분 합계}). 세션 키가 들어 있어 로그인이 바뀌면 다른 키가 된다.
        self._totals_cache: dict[tuple[str, str, str], tuple[float, dict[str, int]]] = {}
        self._totals_lock = threading.Lock()
        # 같은 키의 합계를 동시에 받으려는 요청이 서버를 여러 번 부르지 않게 하는 키별 잠금(다른 키는 서로 기다리지 않는다)
        self._totals_fetch_locks: dict[tuple[str, str, str], threading.Lock] = {}

    def sync_plan(self, goals_db: Path) -> dict[str, Any]:
        """서버의 목표 목록을 받아 이 PC의 목표와 견준 계획."""
        goalsync = self._session.goalsync

        def run():
            api, email, key = self._session.server()
            remote = api.list_goals()
            with open_goals(goals_db) as store:
                return {**_plan_json(goalsync.build_plan(store, remote, email)), "session": key}

        return self._session.guard(run, goals_db)

    def sync_apply(
        self, goals_db: Path, accepted: Collection[str], confirmed_email: str | None, confirmed_session: str | None
    ) -> dict[str, Any]:
        """체크한 항목을 적용한다(서버 상태를 다시 읽어 계획을 새로 만든 뒤, 같은 key의 항목에 적용한다).

        confirmed_email·confirmed_session은 사용자가 확인 창에서 선택한 로그인이다. 그 사이 로그인이 바뀌었다면(다른 계정으로 다시
        로그인) 계정 A에서 고른 목표가 계정 B에 올라가거나 B의 목표와 합쳐질 수 있으므로 아무것도 하지 않고 다시 확인받는다.
        """
        goalsync = self._session.goalsync

        def run():
            api, email, key = self._session.server()
            if not same_login(email, key, confirmed_email, confirmed_session):
                raise SyncProblem("로그인한 계정이 바뀌었어요. 목표 동기화를 다시 열어 확인해 주세요.")
            with open_goals(goals_db) as store:
                # 서버를 부르기 전에 세대를 잡는다: 응답을 기다리는 사이 다른 계정으로 바뀌어 동기화가 초기화되면, 이 적용의 쓰기는 거절된다.
                guarded = goalsync.guarded_store(store)
                plan = goalsync.build_plan(guarded, api.list_goals(), email)
                result = goalsync.apply_choices(guarded, api, plan, set(accepted))
            return {
                "uploaded": result.uploaded,
                "merged": result.merged,
                "downloaded": result.downloaded,
                "kept_local": result.kept_local,
                "errors": [{"key": key, "message": message} for key, message in result.errors],
            }

        return self._session.guard(run, goals_db)

    def goal_totals(self, goals_db: Path, start_day: str, end_day: str) -> dict[str, Any]:
        """목표별 **모든 기기의 합계**(분). 날짜는 `YYYY-MM-DD`이고 끝날을 포함한다.

        돌려주는 값: `{"state": "local" | "synced", "goals": [{"id": 이 PC의 목표 id, "minutes": 합계}]}`.
        - `local`: 다른 기기의 기록을 받을 수 없다(로그인하지 않았거나 동기화를 켜지 않았다). 이때 화면은 이 PC의 값을 전체로 본다 —
          다른 기기가 올린 것이 없으니 틀리지 않다.
        - `synced`: 서버에서 받은 합계. 서버에 연결된 목표(서버 id가 있는 것)만 들어 있고, 서버에 기록이 없으면 0분이다.
        서버·로그인 문제는 SyncProblem. 서버 호출은 1분 동안 기억한다.
        """
        session = self._session.account.session()
        if session is None:
            return {"state": "local", "goals": []}
        with open_goals(goals_db) as store:
            if store.sync.get_meta(META_SYNC_ENABLED) != "1":
                return {"state": "local", "goals": []}
            # 서버 id가 있는 목표 = 서버와 연결된 목표(연결된 목표의 동기화 상태는 바뀌지 않는다 — store.sync.set_state)
            links = {link.remote_id: link.goal_id for link in store.sync.links() if link.remote_id is not None}
        key = (session_key(session.token), start_day, end_day)
        totals = self._cached_totals(key)
        if totals is None:
            with self._fetch_lock_for(key):
                # 잠금을 기다리는 사이 앞선 요청이 이미 받아 두었을 수 있다 — 다시 확인해서 서버를 한 번만 부른다
                totals = self._cached_totals(key)
                if totals is None:

                    def run():
                        api, _, _ = self._session.server()
                        summed: dict[str, int] = {}
                        for day in api.get_progress(start_day, end_day):
                            summed[day.goal_id] = summed.get(day.goal_id, 0) + day.minutes
                        return summed

                    totals = self._session.guard(run, goals_db)
                    self._remember_totals(key, totals)
        return {
            "state": "synced",
            "goals": [{"id": goal_id, "minutes": totals.get(remote_id, 0)} for remote_id, goal_id in sorted(links.items(), key=lambda item: item[1])],
        }

    def _fetch_lock_for(self, key: tuple[str, str, str]) -> threading.Lock:
        """이 키의 합계를 받는 동안 잡는 잠금. 키가 쌓이지 않게, 많아지면 아무도 쓰지 않는 잠금부터 버린다."""
        with self._totals_lock:
            if len(self._totals_fetch_locks) > 4 * _TOTALS_CACHE_MAX:
                self._totals_fetch_locks = {k: lock for k, lock in self._totals_fetch_locks.items() if lock.locked()}
            return self._totals_fetch_locks.setdefault(key, threading.Lock())

    def _cached_totals(self, key: tuple[str, str, str]) -> dict[str, int] | None:
        """기억해 둔 합계(1분 안의 것). 없거나 오래됐으면 None."""
        with self._totals_lock:
            entry = self._totals_cache.get(key)
            if entry is not None and _now() - entry[0] < TOTALS_CACHE_SECONDS:
                return entry[1]
            return None

    def _remember_totals(self, key: tuple[str, str, str], totals: dict[str, int]) -> None:
        """받은 합계를 기억한다. 오래 쓰면 키가 쌓이므로 상한을 넘으면 오래된 것부터 버린다."""
        with self._totals_lock:
            self._totals_cache[key] = (_now(), totals)
            while len(self._totals_cache) > _TOTALS_CACHE_MAX:
                oldest = min(self._totals_cache, key=lambda item: self._totals_cache[item][0])
                del self._totals_cache[oldest]


def _plan_json(plan) -> dict[str, Any]:
    """계획을 화면용 JSON으로. 올라가는 값(이름·목표 시간·요일·기간)만 담고, 프로세스·사이트·내부 id는 담지 않는다."""
    return {
        "email": plan.email,
        "enabled": plan.enabled,
        "items": [
            {
                "key": item.key,
                "kind": item.kind,
                "name": item.name,
                "daily_target_minutes": item.daily_target_minutes,
                "weekdays": list(item.weekdays),
                "local_daily_target_minutes": item.local_daily_target_minutes,
                "local_weekdays": None if item.local_weekdays is None else list(item.local_weekdays),
                "start_date": item.start_date,
                "end_date": item.end_date,
                "local_start_date": item.local_start_date,
                "local_end_date": item.local_end_date,
                "declined": item.declined,
            }
            for item in plan.items
        ],
    }
