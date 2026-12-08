"""어제의 숫자로 하루 보고서 한 통(제목·숫자 줄·문장)을 만든다 — 알림(토스트)과 앱의 "어제 보고서"가 같은 규칙을 쓴다.

모두 순수 함수다. 숫자 측정(기록 DB)·보낸 기록 저장(goals.db)·서버 합계는 부르는 쪽이 맡고, 여기서는 그 값으로 단계를 정하고 문장을 고르고 채운다.
문장 고르기: 그 단계의 문장 중 채울 수 있고 길이 안에 드는 것 → 이 목표에서 가장 오래 안 쓴 것들 → (목표, 날)의 해시로 하나. 같은 입력에는 같은 문장이
나오고, 같은 단계가 이어지면 문장이 차례로 돌아간다. 보고서 날짜 자신의 기록은 보지 않으므로 알림을 보낸 뒤 앱에서 같은 날을 다시 그려도 같은 문장이다.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date

from summary.bank import Bank, Template
from summary.text import fnv1a32, format_minutes
from summary.tiers import MET_TIERS, NONE, OFF_DAY, classify, floor_rate

# 앱 보고서의 "전체" 상태: 서버 합계가 확정(이 PC가 오늘 동기화에 성공한 뒤) / 아직 다 모이지 않음 / 이 PC 값뿐(로그인·동기화 안 함, 서버 실패)
TOTAL_SYNCED = "synced"
TOTAL_INCOMPLETE = "incomplete"
TOTAL_LOCAL = "local"
TOTAL_STATES = frozenset({TOTAL_SYNCED, TOTAL_INCOMPLETE, TOTAL_LOCAL})


@dataclass(frozen=True)
class DayFacts:
    """보고서 하나에 들어가는 어제의 값. 시간은 모두 분이다(초는 `summary.tiers.to_minutes`로 한 번만 바꾼다).

    - minutes: 보일 수행 시간 — 알림은 이 PC, 앱은 전체(서버 합계와 이 PC 중 큰 쪽).
    - device_minutes: 이 PC의 수행 시간.
    - target: 그날의 목표량(0 = 목표 없는 요일).
    - streak: 이 PC 기록으로 어제까지 이어진 연속 달성 일수(0 = 없음).
    - target_minutes: 이 PC의 연결(프로세스·사이트)별 수행 시간 — 이름은 이 PC 안에서만 쓴다.
    """

    goal_name: str
    minutes: int
    device_minutes: int
    target: int
    streak: int = 0
    target_minutes: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        numbers = (self.minutes, self.device_minutes, self.target, self.streak, *self.target_minutes.values())
        if any(n < 0 for n in numbers):
            raise ValueError("시간과 일수는 0 이상이어야 한다")


@dataclass(frozen=True)
class Report:
    """만든 보고서. `template_ids`는 보고서 칸(`daily_report_goals`)에 남겨 다음 날의 문장 돌리기에 쓴다."""

    tier: str
    rate: int | None
    title: str
    numbers: str
    sentence: str
    template_ids: tuple[str, ...]
    note: str | None = None


def compose_notice(bank: Bank, facts: DayFacts, *, goal_id: int, day: date, history: Iterable[tuple[date, Iterable[str]]] = ()) -> Report:
    """알림(토스트)에 띄울 보고서. 값은 이 PC 기준이라 `facts.minutes`는 `facts.device_minutes`와 같아야 한다.

    history는 이 목표의 보낸 기록 (보고서 날짜, 쓴 템플릿 id들) — 보고서 날짜보다 앞선 날만 본다.
    """
    if facts.minutes != facts.device_minutes:
        raise ValueError("알림은 이 PC 값만 쓴다")
    tier = classify(facts.minutes, facts.target, bank.thresholds)
    rate = floor_rate(facts.minutes, facts.target)
    layout = bank.layouts["notice"]
    values = _layout_values(facts, rate)
    off_day = tier == OFF_DAY
    title = layout["title_off_day" if off_day else "title"].format_map(values)
    numbers = layout["numbers_off_day" if off_day else "numbers"].format_map(values)
    sentence, ids = _sentence(bank, facts, facts.minutes, tier, goal_id=goal_id, day=day, history=history)
    return Report(tier=tier, rate=rate, title=title, numbers=numbers, sentence=sentence, template_ids=ids)


def compose_app(
    bank: Bank,
    facts: DayFacts,
    *,
    goal_id: int,
    day: date,
    total_state: str,
    history: Iterable[tuple[date, Iterable[str]]] = (),
) -> Report:
    """앱의 "어제 보고서". 숫자 줄은 전체와 이 PC를 함께 보인다.

    전체가 확정이 아니면(`TOTAL_INCOMPLETE`·`TOTAL_LOCAL`) 단계와 문장은 이 PC 값으로 고르고 그 사실을 `note`로 적는다 — 모자랄 수 있는 합계로
    "달성 못 함"이라고 말하지 않게.
    """
    if total_state not in TOTAL_STATES:
        raise ValueError(f"모르는 전체 상태: {total_state!r}")
    judged = facts.minutes if total_state == TOTAL_SYNCED else facts.device_minutes
    tier = classify(judged, facts.target, bank.thresholds)
    layout = bank.layouts["app"]
    values = _layout_values(facts, floor_rate(facts.minutes, facts.target))
    numbers = layout["numbers_off_day" if tier == OFF_DAY else "numbers"].format_map(values)
    note = {TOTAL_SYNCED: None, TOTAL_INCOMPLETE: layout["note_incomplete"], TOTAL_LOCAL: layout["note_local"]}[total_state]
    sentence, ids = _sentence(bank, facts, judged, tier, goal_id=goal_id, day=day, history=history)
    return Report(
        tier=tier,
        rate=floor_rate(judged, facts.target),
        title=layout["heading"],
        numbers=numbers,
        sentence=sentence,
        template_ids=ids,
        note=note,
    )


def pick(templates: tuple[Template, ...], values: Mapping[str, str | None], *, max_len: int, key: str, last_used: Mapping[str, date]) -> Template:
    """문장 하나를 고른다: 채울 수 있고 채워도 max_len 안인 것 중, 가장 오래 안 쓴(한 번도 안 쓴 것이 먼저) 것들에서 key의 해시로.

    남는 것이 없으면 첫 문장(슬롯 없는 기본 문장 — 문장 은행 검사가 길이를 보장한다).
    """
    fits = [template for template in templates if _fits(template, values, max_len)]
    if not fits:
        return templates[0]
    oldest = min(last_used.get(template.id, date.min) for template in fits)
    pool = [template for template in fits if last_used.get(template.id, date.min) == oldest]
    return pool[fnv1a32(key) % len(pool)]


def _fits(template: Template, values: Mapping[str, str | None], max_len: int) -> bool:
    if any(values.get(slot) is None for slot in template.slots):
        return False
    return len(template.text.format_map(values)) <= max_len


def _layout_values(facts: DayFacts, rate: int | None) -> dict[str, str]:
    return {
        "goal": facts.goal_name,
        "minutes": format_minutes(facts.minutes),
        "device": format_minutes(facts.device_minutes),
        "target": format_minutes(facts.target),
        "rate": "" if rate is None else str(rate),
    }


def _sentence(
    bank: Bank,
    facts: DayFacts,
    minutes: int,
    tier: str,
    *,
    goal_id: int,
    day: date,
    history: Iterable[tuple[date, Iterable[str]]],
) -> tuple[str, tuple[str, ...]]:
    last_used = _last_used_before(day, history)
    key = f"{goal_id}:{day.isoformat()}"
    rate = floor_rate(minutes, facts.target)
    values: dict[str, str | None] = {
        "minutes": format_minutes(minutes),
        "target": format_minutes(facts.target),
        "rate": None if rate is None else str(rate),
        "remain": format_minutes(facts.target - minutes) if minutes < facts.target else None,
        "over": format_minutes(minutes - facts.target) if minutes > facts.target else None,
    }
    main = pick(bank.main[tier], values, max_len=bank.max_len["main"], key=key, last_used=last_used)
    parts, ids = [main.text.format_map(values)], [main.id]
    sub = _sub(bank, facts, tier, key=key, last_used=last_used)
    if sub is not None:
        template, sub_values = sub
        parts.append(template.text.format_map(sub_values))
        ids.append(template.id)
    return " ".join(parts), tuple(ids)


def _sub(bank: Bank, facts: DayFacts, tier: str, *, key: str, last_used: Mapping[str, date]) -> tuple[Template, Mapping[str, str]] | None:
    """보조 문장(최대 하나): 연속 달성이 기준 일수와 같은 날 > 한 연결이 이 PC 시간의 절반 이상. 쉬는 날·기록 없는 날에는 붙이지 않는다."""
    if tier in (NONE, OFF_DAY):
        return None
    max_len = bank.max_len["sub"]
    sub_key = f"{key}:sub"
    if tier in MET_TIERS and facts.streak in bank.streaks:
        values = {"streak": str(facts.streak)}
        return pick(bank.sub["streak"], values, max_len=max_len, key=sub_key, last_used=last_used), values
    top = _top_target(facts.target_minutes, facts.device_minutes)
    if top is None:
        return None
    name, minutes = top
    values = {"top_target": name, "top_minutes": format_minutes(minutes)}
    fits = [template for template in bank.sub["top_target"] if _fits(template, values, max_len)]
    if not fits:
        return None  # 이름이 너무 길면 붙이지 않는다(보조 문장에는 기본 문장으로 물러서지 않는다 — 기본 문장도 이름을 쓴다)
    return pick(tuple(fits), values, max_len=max_len, key=sub_key, last_used=last_used), values


def _top_target(target_minutes: Mapping[str, int], device_minutes: int) -> tuple[str, int] | None:
    """가장 오래 쓴 연결 — 시간이 있는 연결이 둘 이상이고 그 하나가 이 PC 시간의 절반 이상일 때만(하나뿐이면 말할 거리가 없다)."""
    used = [(name, minutes) for name, minutes in target_minutes.items() if minutes > 0]
    if len(used) < 2:
        return None
    name, minutes = min(used, key=lambda item: (-item[1], item[0]))
    if minutes * 2 < device_minutes:
        return None
    return name, minutes


def _last_used_before(day: date, history: Iterable[tuple[date, Iterable[str]]]) -> dict[str, date]:
    last: dict[str, date] = {}
    for sent_day, template_ids in history:
        if sent_day >= day:
            continue
        for template_id in template_ids:
            if last.get(template_id, date.min) < sent_day:
                last[template_id] = sent_day
    return last
