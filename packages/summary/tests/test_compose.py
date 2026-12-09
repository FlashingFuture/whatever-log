"""보고서 한 칸 만들기(단계·문장·보조 문장·문장 돌리기)와 "준비됐다" 알림 문구."""

from datetime import date, timedelta

import pytest

from summary.bank import Template, load_bank
from summary.compose import GoalDay, compose_goal, compose_notice, pick

DAY = date(2026, 12, 7)
BANK = load_bank("ko")


def _day(minutes: int, target: int = 120, **kw) -> GoalDay:
    return GoalDay(minutes=minutes, target=target, **kw)


def _goal(facts: GoalDay, goal_id: int = 7, day: date = DAY, **kw):
    return compose_goal(BANK, facts, goal_id=goal_id, day=day, **kw)


def test_a_close_day_has_its_tier_rate_and_a_filled_sentence() -> None:
    result = _goal(_day(102))

    assert result.tier == "close" and result.rate == 85
    assert result.template_ids[0].startswith("main.close.")
    assert "{" not in result.sentence and "}" not in result.sentence


def test_an_off_day_has_no_rate_and_no_sub_sentence() -> None:
    result = _goal(_day(30, target=0))
    assert result.tier == "off_day" and result.rate is None
    assert len(result.template_ids) == 1


def test_the_notice_only_says_the_report_is_ready() -> None:
    assert compose_notice(BANK, goal_count=3) == (
        "어제 보고서가 준비됐어요",
        "목표 3개의 하루를 정리했어요. 눌러서 보고, 회고도 남겨 보세요.",
    )


def test_a_report_without_goals_is_not_announced() -> None:
    with pytest.raises(ValueError):
        compose_notice(BANK, goal_count=0)


def test_the_same_goal_and_day_give_the_same_sentence() -> None:
    assert _goal(_day(50)) == _goal(_day(50))


def test_the_days_own_record_does_not_change_its_sentence() -> None:
    earlier = [(DAY - timedelta(days=1), ("main.partial.03",))]
    first = _goal(_day(50), history=earlier)
    again = _goal(_day(50), history=[*earlier, (DAY, first.template_ids)])
    assert again.sentence == first.sentence


def test_a_run_of_the_same_tier_rotates_through_every_sentence_before_repeating() -> None:
    history: list[tuple[date, tuple[str, ...]]] = []
    seen: list[str] = []
    count = len(BANK.main["partial"])
    for offset in range(count):
        day = DAY + timedelta(days=offset)
        report = _goal(_day(50), day=day, history=history)
        seen.append(report.template_ids[0])
        history.append((day, report.template_ids))
    assert len(set(seen)) == count  # 문장 수만큼 이어져도 겹치지 않는다

    next_day = DAY + timedelta(days=count)
    again = _goal(_day(50), day=next_day, history=history)
    assert again.template_ids[0] == seen[0]  # 다 쓰면 가장 오래전에 쓴 것부터


def test_low_days_never_show_a_zero_percent_sentence() -> None:
    for minutes in (1, 2, 3):
        report = _goal(_day(minutes, target=600), goal_id=minutes)
        assert report.tier == "low" and "0%" not in report.sentence


@pytest.mark.parametrize(("streak", "attached"), [(3, True), (7, True), (100, True), (4, False), (101, False), (0, False)])
def test_a_streak_sentence_is_added_only_on_milestone_days(streak, attached) -> None:
    report = _goal(_day(130, streak=streak))
    assert any(i.startswith("sub.streak.") for i in report.template_ids) == attached
    if attached:
        assert f"{streak}일" in report.sentence and "이 PC" in report.sentence


def test_a_streak_needs_a_met_day() -> None:
    report = _goal(_day(100, streak=7))  # 100/120 = close
    assert not any(i.startswith("sub.streak.") for i in report.template_ids)


def test_the_top_target_is_mentioned_when_one_link_has_half_the_time() -> None:
    facts = _day(100, target=120, link_minutes={"code.exe": 70, "github.com": 30})
    report = _goal(facts)
    assert report.template_ids[1].startswith("sub.top_target.")
    assert "code.exe" in report.sentence and "1시간 10분" in report.sentence


@pytest.mark.parametrize(
    "links",
    [
        {"code.exe": 100},  # 하나뿐이면 말할 거리가 없다
        {"code.exe": 40, "github.com": 35, "docs.rs": 25},  # 절반이 안 된다
        {"code.exe": 100, "github.com": 0},
    ],
)
def test_the_top_target_is_left_out_otherwise(links) -> None:
    report = _goal(_day(100, target=120, link_minutes=links))
    assert len(report.template_ids) == 1


def test_a_streak_wins_over_the_top_target() -> None:
    facts = _day(130, streak=3, link_minutes={"code.exe": 100, "github.com": 30})
    assert _goal(facts).template_ids[1].startswith("sub.streak.")


def test_a_name_too_long_for_every_top_target_sentence_is_left_out() -> None:
    facts = _day(100, target=120, link_minutes={"x" * 60 + ".exe": 80, "github.com": 20})
    assert len(_goal(facts).template_ids) == 1


def test_the_default_sentence_is_used_when_nothing_else_fits() -> None:
    default = Template(id="main.close.00", text="거의 다 왔어요.", slots=frozenset())
    long_one = Template(id="main.close.01", text="어제는 {rate}%.", slots=frozenset({"rate"}))
    templates = (default, long_one)

    assert pick(templates, {"rate": "144000"}, max_len=10, key="1:2026-12-07", last_used={}) is default  # 채우면 너무 길다
    assert pick(templates, {"rate": None}, max_len=40, key="1:2026-12-07", last_used={}) is default  # 채울 수 없다
    assert pick(templates, {"rate": "85"}, max_len=40, key="1:2026-12-07", last_used={"main.close.00": DAY}) is long_one


def test_a_huge_rate_still_gives_a_sentence_within_the_limit() -> None:
    report = _goal(_day(1440, target=1))  # 144000%
    assert report.tier == "exceeded" and len(report.template_ids) == 1
    assert len(report.sentence) <= BANK.max_len["main"]  # 넘치는 문장은 후보에서 빠진다


def test_negative_values_are_refused() -> None:
    with pytest.raises(ValueError):
        GoalDay(minutes=-1, target=60)
    with pytest.raises(ValueError):
        GoalDay(minutes=0, target=60, link_minutes={"code.exe": -1})
