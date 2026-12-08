"""하루 보고서의 문장 — 목표 한 칸의 단계·문장(`compose_goal`)과 "보고서가 준비됐다" 알림 문구(`compose_notice`).

모두 순수 함수다. 시간 재기(기록 DB)·보고서 저장(goals.db)은 부르는 쪽(`packages/reports`)이 맡고, 여기서는 그 값으로 단계를 정하고 문장을 고르고 채운다.
보고서 칸의 값은 모두 **이 PC**의 값이다(모든 기기 합계는 보고서 밖의 참고 줄이다).
문장 고르기: 그 단계의 문장 중 채울 수 있고 길이 안에 드는 것 → 이 목표에서 가장 오래 안 쓴 것들 → (목표, 날)의 해시로 하나. 같은 입력에는 같은 문장이
나오고, 같은 단계가 이어지면 문장이 차례로 돌아간다. 보고서 날짜 자신과 그 뒤의 기록은 보지 않는다.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date

from summary.bank import Bank, Template
from summary.text import fnv1a32, format_minutes
from summary.tiers import MET_TIERS, NONE, OFF_DAY, classify, floor_rate


@dataclass(frozen=True)
class GoalDay:
    """보고서 한 칸에 들어가는 그날의 값(이 PC). 시간은 모두 분이다(초는 `summary.tiers.to_minutes`로 한 번만 바꾼다).

    - minutes: 그날 이 PC의 수행 시간.
    - target: 그날의 목표량(0 = 목표 없는 요일).
    - streak: 이 PC 기록으로 그날까지 이어진 연속 달성 일수(0 = 없음).
    - link_minutes: 연결(프로세스·사이트)별 수행 시간 — 이름은 이 PC 안에서만 쓴다.
    """

    minutes: int
    target: int
    streak: int = 0
    link_minutes: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        numbers = (self.minutes, self.target, self.streak, *self.link_minutes.values())
        if any(n < 0 for n in numbers):
            raise ValueError("시간과 일수는 0 이상이어야 한다")


@dataclass(frozen=True)
class GoalSentence:
    """보고서 한 칸의 단계와 문장. `template_ids`는 보고서 칸에 남겨 다음 날의 문장 돌리기에 쓴다. rate는 보이는 %(내림, 목표 없는 날은 None)."""

    tier: str
    rate: int | None
    sentence: str
    template_ids: tuple[str, ...]


def compose_goal(
    bank: Bank, facts: GoalDay, *, goal_id: int, day: date, history: Iterable[tuple[date, Iterable[str]]] = ()
) -> GoalSentence:
    """보고서 한 칸의 단계를 정하고 문장(메인 + 보조 0~1)을 고른다.

    history는 이 목표의 지난 보고서 칸 (보고서 날짜, 쓴 템플릿 id들) — 보고서 날짜보다 앞선 날만 본다.
    """
    tier = classify(facts.minutes, facts.target, bank.thresholds)
    sentence, ids = _sentence(bank, facts, tier, goal_id=goal_id, day=day, history=history)
    return GoalSentence(tier=tier, rate=floor_rate(facts.minutes, facts.target), sentence=sentence, template_ids=ids)


def compose_notice(bank: Bank, *, goal_count: int) -> tuple[str, str]:
    """"보고서가 준비됐다" 알림의 (제목, 본문). 목표 이름·시간은 싣지 않는다(잠금 화면에 보이지 않게) — 목표 수만."""
    if goal_count < 1:
        raise ValueError("목표가 없는 보고서는 알리지 않는다")
    layout = bank.layouts["notice"]
    return layout["title"], layout["body"].format_map({"count": str(goal_count)})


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


def _sentence(
    bank: Bank,
    facts: GoalDay,
    tier: str,
    *,
    goal_id: int,
    day: date,
    history: Iterable[tuple[date, Iterable[str]]],
) -> tuple[str, tuple[str, ...]]:
    last_used = _last_used_before(day, history)
    key = f"{goal_id}:{day.isoformat()}"
    minutes = facts.minutes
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


def _sub(bank: Bank, facts: GoalDay, tier: str, *, key: str, last_used: Mapping[str, date]) -> tuple[Template, Mapping[str, str]] | None:
    """보조 문장(최대 하나): 연속 달성이 기준 일수와 같은 날 > 한 연결이 이 PC 시간의 절반 이상. 쉬는 날·기록 없는 날에는 붙이지 않는다."""
    if tier in (NONE, OFF_DAY):
        return None
    max_len = bank.max_len["sub"]
    sub_key = f"{key}:sub"
    if tier in MET_TIERS and facts.streak in bank.streaks:
        values = {"streak": str(facts.streak)}
        return pick(bank.sub["streak"], values, max_len=max_len, key=sub_key, last_used=last_used), values
    top = _top_target(facts.link_minutes, facts.minutes)
    if top is None:
        return None
    name, minutes = top
    values = {"top_target": name, "top_minutes": format_minutes(minutes)}
    fits = [template for template in bank.sub["top_target"] if _fits(template, values, max_len)]
    if not fits:
        return None  # 이름이 너무 길면 붙이지 않는다(보조 문장에는 기본 문장으로 물러서지 않는다 — 기본 문장도 이름을 쓴다)
    return pick(tuple(fits), values, max_len=max_len, key=sub_key, last_used=last_used), values


def _top_target(link_minutes: Mapping[str, int], minutes: int) -> tuple[str, int] | None:
    """가장 오래 쓴 연결 — 시간이 있는 연결이 둘 이상이고 그 하나가 이 PC 시간의 절반 이상일 때만(하나뿐이면 말할 거리가 없다)."""
    used = [(name, link) for name, link in link_minutes.items() if link > 0]
    if len(used) < 2:
        return None
    name, longest = min(used, key=lambda item: (-item[1], item[0]))
    if longest * 2 < minutes:
        return None
    return name, longest


def _last_used_before(day: date, history: Iterable[tuple[date, Iterable[str]]]) -> dict[str, date]:
    last: dict[str, date] = {}
    for sent_day, template_ids in history:
        if sent_day >= day:
            continue
        for template_id in template_ids:
            if last.get(template_id, date.min) < sent_day:
                last[template_id] = sent_day
    return last
