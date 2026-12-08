"""보고서 한 통 만들기: 틀·문장·보조 문장·문장 돌리기·앱의 전체 상태."""

from datetime import date, timedelta

import pytest

from summary.bank import Template, load_bank
from summary.compose import (
    TOTAL_INCOMPLETE,
    TOTAL_LOCAL,
    TOTAL_SYNCED,
    DayFacts,
    compose_app,
    compose_notice,
    pick,
)

DAY = date(2026, 12, 7)
BANK = load_bank("ko")


def _notice(minutes: int, target: int = 120, **kw) -> DayFacts:
    return DayFacts(goal_name="공부", minutes=minutes, device_minutes=minutes, target=target, **kw)


def test_a_close_day_reads_like_the_planned_toast() -> None:
    report = compose_notice(BANK, _notice(102), goal_id=7, day=DAY)

    assert report.tier == "close" and report.rate == 85
    assert report.title == "'공부' 어제 85% (이 PC)"
    assert report.numbers == "이 PC 1시간 42분 · 목표 2시간"
    assert report.template_ids[0].startswith("main.close.")
    assert "{" not in report.sentence and "}" not in report.sentence


def test_an_off_day_has_no_percent_in_the_title() -> None:
    report = compose_notice(BANK, _notice(30, target=0), goal_id=7, day=DAY)

    assert report.tier == "off_day" and report.rate is None
    assert report.title == "'공부' 어제 30분 (이 PC)"
    assert report.numbers == "이 PC 30분 · 목표 없는 날"
    assert len(report.template_ids) == 1  # 쉬는 날에는 보조 문장이 없다


def test_a_goal_name_with_braces_is_shown_as_is() -> None:
    facts = DayFacts(goal_name="{rate} 공부", minutes=60, device_minutes=60, target=60)
    assert compose_notice(BANK, facts, goal_id=1, day=DAY).title == "'{rate} 공부' 어제 100% (이 PC)"


def test_the_notice_only_takes_this_pcs_values() -> None:
    with pytest.raises(ValueError):
        compose_notice(BANK, DayFacts(goal_name="공부", minutes=90, device_minutes=60, target=60), goal_id=1, day=DAY)


def test_the_same_goal_and_day_give_the_same_sentence() -> None:
    first = compose_notice(BANK, _notice(50), goal_id=7, day=DAY)
    again = compose_notice(BANK, _notice(50), goal_id=7, day=DAY)
    assert first == again


def test_redrawing_the_day_after_sending_gives_the_same_sentence() -> None:
    earlier = [(DAY - timedelta(days=1), ("main.partial.03",))]
    sent = compose_notice(BANK, _notice(50), goal_id=7, day=DAY, history=earlier)
    redrawn = compose_notice(BANK, _notice(50), goal_id=7, day=DAY, history=[*earlier, (DAY, sent.template_ids)])
    assert redrawn.sentence == sent.sentence


def test_a_run_of_the_same_tier_rotates_through_every_sentence_before_repeating() -> None:
    history: list[tuple[date, tuple[str, ...]]] = []
    seen: list[str] = []
    count = len(BANK.main["partial"])
    for offset in range(count):
        day = DAY + timedelta(days=offset)
        report = compose_notice(BANK, _notice(50), goal_id=7, day=day, history=history)
        seen.append(report.template_ids[0])
        history.append((day, report.template_ids))
    assert len(set(seen)) == count  # 문장 수만큼 이어져도 겹치지 않는다

    next_day = DAY + timedelta(days=count)
    again = compose_notice(BANK, _notice(50), goal_id=7, day=next_day, history=history)
    assert again.template_ids[0] == seen[0]  # 다 쓰면 가장 오래전에 쓴 것부터


def test_low_days_never_show_a_zero_percent_sentence() -> None:
    for minutes in (1, 2, 3):
        report = compose_notice(BANK, _notice(minutes, target=600), goal_id=minutes, day=DAY)
        assert report.tier == "low" and "0%" not in report.sentence


@pytest.mark.parametrize(("streak", "attached"), [(3, True), (7, True), (100, True), (4, False), (101, False), (0, False)])
def test_a_streak_sentence_is_added_only_on_milestone_days(streak, attached) -> None:
    report = compose_notice(BANK, _notice(130, streak=streak), goal_id=7, day=DAY)
    assert any(i.startswith("sub.streak.") for i in report.template_ids) == attached
    if attached:
        assert f"{streak}일" in report.sentence and "이 PC" in report.sentence


def test_a_streak_needs_a_met_day() -> None:
    report = compose_notice(BANK, _notice(100, streak=7), goal_id=7, day=DAY)  # 100/120 = close
    assert not any(i.startswith("sub.streak.") for i in report.template_ids)


def test_the_top_target_is_mentioned_when_one_link_has_half_the_time() -> None:
    facts = _notice(100, target=120, target_minutes={"code.exe": 70, "github.com": 30})
    report = compose_notice(BANK, facts, goal_id=7, day=DAY)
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
    report = compose_notice(BANK, _notice(100, target=120, target_minutes=links), goal_id=7, day=DAY)
    assert len(report.template_ids) == 1


def test_a_streak_wins_over_the_top_target() -> None:
    facts = _notice(130, streak=3, target_minutes={"code.exe": 100, "github.com": 30})
    assert compose_notice(BANK, facts, goal_id=7, day=DAY).template_ids[1].startswith("sub.streak.")


def test_a_name_too_long_for_every_top_target_sentence_is_left_out() -> None:
    facts = _notice(100, target=120, target_minutes={"x" * 60 + ".exe": 80, "github.com": 20})
    assert len(compose_notice(BANK, facts, goal_id=7, day=DAY).template_ids) == 1


def test_the_default_sentence_is_used_when_nothing_else_fits() -> None:
    default = Template(id="main.close.00", text="거의 다 왔어요.", slots=frozenset())
    long_one = Template(id="main.close.01", text="어제는 {rate}%.", slots=frozenset({"rate"}))
    templates = (default, long_one)

    assert pick(templates, {"rate": "144000"}, max_len=10, key="1:2026-12-07", last_used={}) is default  # 채우면 너무 길다
    assert pick(templates, {"rate": None}, max_len=40, key="1:2026-12-07", last_used={}) is default  # 채울 수 없다
    assert pick(templates, {"rate": "85"}, max_len=40, key="1:2026-12-07", last_used={"main.close.00": DAY}) is long_one


def test_a_huge_rate_still_gives_a_sentence_within_the_limit() -> None:
    report = compose_notice(BANK, _notice(1440, target=1), goal_id=7, day=DAY)  # 144000%
    assert report.tier == "exceeded" and len(report.template_ids) == 1
    assert len(report.sentence) <= BANK.max_len["main"]  # 넘치는 문장은 후보에서 빠진다


# --- 앱의 어제 보고서 ---


def _app(total: int, device: int, target: int = 120) -> DayFacts:
    return DayFacts(goal_name="공부", minutes=total, device_minutes=device, target=target)


def test_the_app_report_judges_by_the_total_when_it_is_final() -> None:
    report = compose_app(BANK, _app(130, 60), goal_id=7, day=DAY, total_state=TOTAL_SYNCED)

    assert report.tier == "achieved" and report.rate == 108  # 이 PC만 보면 50%
    assert report.title == "어제 보고서"
    assert report.numbers == "전체 2시간 10분 · 이 PC 1시간 · 목표 2시간 (108%)"
    assert report.note is None


def test_an_incomplete_total_is_marked_and_the_sentence_uses_this_pc() -> None:
    report = compose_app(BANK, _app(130, 60), goal_id=7, day=DAY, total_state=TOTAL_INCOMPLETE)

    assert report.tier == "partial" and report.rate == 50  # 이 PC 60/120
    assert report.numbers.startswith("전체 2시간 10분")
    assert report.note == BANK.layouts["app"]["note_incomplete"]


def test_a_local_only_report_says_so() -> None:
    report = compose_app(BANK, _app(60, 60), goal_id=7, day=DAY, total_state=TOTAL_LOCAL)
    assert report.note == BANK.layouts["app"]["note_local"]


def test_the_app_and_the_notice_pick_the_same_sentence_for_the_same_values() -> None:
    notice = compose_notice(BANK, _notice(60), goal_id=7, day=DAY)
    app = compose_app(BANK, _app(60, 60), goal_id=7, day=DAY, total_state=TOTAL_SYNCED)
    assert notice.sentence == app.sentence and notice.template_ids == app.template_ids


def test_an_unknown_total_state_is_refused() -> None:
    with pytest.raises(ValueError):
        compose_app(BANK, _app(60, 60), goal_id=7, day=DAY, total_state="maybe")


def test_negative_values_are_refused() -> None:
    with pytest.raises(ValueError):
        DayFacts(goal_name="공부", minutes=-1, device_minutes=0, target=60)
