"""저장소가 돌려주는 값 객체. 모두 읽기 전용이라 호출부가 실수로 바꿔 저장소와 어긋나지 않는다."""

from dataclasses import dataclass
from datetime import date

from goals.links import KIND_PROCESS, KIND_SITE, link_name_key, site_link_name


@dataclass(frozen=True)
class SiteTarget:
    """목표에 연결하는 사이트 하나: 어느 브라우저(프로세스 이름)에서 본 어느 도메인인지.

    사용 시간이 브라우저별로 따로 집계되므로(같은 사이트라도 chrome과 edge는 따로 센다) 둘을 함께 가진다.
    """

    browser: str
    domain: str


@dataclass(frozen=True)
class LinkMinutes:
    """연결 하나의 "하루 N분"(선택 값). 정해 두면 그날 그 대상의 시간이 N분이 될 때 그 연결 줄이 저절로 완료된다(goals.tasks).

    kind는 `process`나 `site`, name은 프로세스 이름이나 사이트의 저장 모양 `브라우저/도메인`이다(연결 줄의 체크와 같은 이름).
    """

    kind: str
    name: str
    minutes: int


@dataclass(frozen=True)
class Goal:
    """사용자가 설정한 목표 하나.

    weekdays는 목표를 적용하는 요일이다(파이썬 date.weekday()와 같다: 월=0 … 일=6). processes는 이
    목표에 연결된 프로세스 이름들(대소문자를 구분하지 않는 이름 순)이고, 한 프로세스는 하나의 목표에만
    연결된다. sites는 크롬·엣지 같은 브라우저의 "세부 페이지"(사이트)를 연결한 것으로, 브라우저 프로세스
    전체와 그 안의 사이트는 겹쳐 세지 않도록 함께 연결할 수 없다. created_at/updated_at은 UTC ISO 8601이다.
    """

    id: int
    name: str
    daily_target_minutes: int
    weekdays: frozenset[int]
    processes: tuple[str, ...]
    created_at: str
    updated_at: str
    sites: tuple[SiteTarget, ...] = ()
    # 목표의 기간(로컬 날짜, 양끝 포함). 둘 다 None이면 기간이 없는(무기한) 목표다 — 정하면 항상 둘 다 있다(검증이 보장한다).
    start_date: date | None = None
    end_date: date | None = None
    # 이 PC 안의 판 번호. 내용(이름·목표 시간·요일·기간·연결)이 바뀔 때마다 1씩 오른다 — 고치는 쪽이 읽은 판을 함께 보내 그사이의 변경을 덮지 않게 한다.
    # 서버와 맞추는 판(remote_revision)과는 다르다.
    revision: int = 1
    # 연결마다 정한 하루 분(정한 것만, 종류·이름 순). 목표 설정의 일부라 목표 수정으로 바꾸고 판 번호가 오른다.
    link_minutes: tuple[LinkMinutes, ...] = ()

    def links(self) -> tuple[tuple[str, str], ...]:
        """연결 전부를 (종류, 이름)으로 — 프로세스, 사이트(`브라우저/도메인`) 순. 연결 줄·스냅샷처럼 종류와 상관없이 연결마다 하는 일이 한 줄로 돈다."""
        return tuple((KIND_PROCESS, process) for process in self.processes) + tuple(
            (KIND_SITE, site_link_name(site.browser, site.domain)) for site in self.sites
        )

    def minutes_for(self, kind: str, name: str) -> int | None:
        """연결 하나의 하루 분(정하지 않았으면 None). 이름은 대소문자를 무시하는 비교 키로 맞춘다. 연결 줄이 저절로 완료되는지 정한다."""
        key = link_name_key(kind, name)
        for item in self.link_minutes:
            if item.kind == kind and link_name_key(item.kind, item.name) == key:
                return item.minutes
        return None

    def covers(self, day: date) -> bool:
        """그날이 목표의 기간 안인가. 기간이 없으면 항상 True."""
        if self.start_date is None or self.end_date is None:
            return True
        return self.start_date <= day <= self.end_date

    def applies_on(self, day: date) -> bool:
        """그날 이 목표가 적용되는가: 요일이 맞고 기간 안이다. 목표량(분모)과 수행 시간(분자) 모두 이 날들만 센다."""
        return day.weekday() in self.weekdays and self.covers(day)

    def ended_before(self, day: date) -> bool:
        """기간이 정해져 있고 그날 이전에 끝났는가(종료됨). 기간이 없으면 끝나지 않는다."""
        return self.end_date is not None and self.end_date < day


# 목표의 서버 동기화 선택: ask(아직 안 물음) / sync(서버와 동기화) / local_only(사용자가 올리지 않기로 함).
SYNC_STATES = ("ask", "sync", "local_only")


@dataclass(frozen=True)
class SyncLink:
    """목표 하나의 서버 연결 상태(docs/account-and-sync.md). 서버가 아는 것은 이름·목표 시간·요일뿐이고, 연결한
    프로세스·사이트는 여기에 없다.

    remote_id가 None이면 아직 서버에 없다. dirty는 연결된 목표를 로컬에서 고쳐 아직 서버에 못 보냈다는 뜻이다.
    """

    goal_id: int
    state: str
    remote_id: str | None
    remote_revision: int | None
    dirty: bool


@dataclass(frozen=True)
class GoalSnapshot:
    """어떤 날짜에 적용된 목표 설정의 기록. 목표를 나중에 바꿔도 지난 날의 달성률이 바뀌지 않게 한다.

    goal_id는 목표가 나중에 삭제돼도 남는다(과거 기록이므로 목표 테이블에 묶지 않는다).
    """

    day: date
    goal_id: int
    name: str
    daily_target_minutes: int
    processes: tuple[str, ...]
    sites: tuple[SiteTarget, ...] = ()
    # 그날 연결의 하루 분(정한 것만) — 지난 날의 연결 줄은 그날의 값으로 저절로 완료를 판단한다.
    link_minutes: tuple[LinkMinutes, ...] = ()


@dataclass(frozen=True)
class GoalTask:
    """그날 할 일 하나(docs/goals.md "할 일"). 사용자가 날을 정해 적고 손으로 완료를 체크한다.

    goal_id가 None이면 어느 목표에도 속하지 않는 "기타" 할 일이다. uid는 서버·다른 PC와 같은 할 일을 알아보는 무작위 값이고, id는 이 PC 안의 번호다
    (다시 쓰지 않는다). 다른 날로 옮기면 이 줄은 남고(그날 하려던 것) moved_to·moved_to_day에 옮겨 간 할 일과 날이 적힌다 — 옮긴 줄은 다시 옮기거나 체크하지 않는다.
    local_only는 공유하지 않는 할 일이다(이 PC에만 두기로 한 목표의 할 일 — 목표를 지워 기타로 와도 그대로).
    revision은 제목의 판이다(제목을 고칠 때마다 1씩, 고치는 쪽이 읽은 판을 함께 보낸다). 완료 체크는 켜고 끄기라 판을 올리지 않는다.
    """

    id: int
    uid: str
    goal_id: int | None
    day: date
    title: str
    done_at: str | None
    moved_to: int | None
    moved_to_day: date | None
    local_only: bool
    created_at: str
    updated_at: str
    revision: int

    @property
    def done(self) -> bool:
        """완료했는가."""
        return self.done_at is not None

    @property
    def moved(self) -> bool:
        """다른 날로 옮긴 줄인가."""
        return self.moved_to is not None
