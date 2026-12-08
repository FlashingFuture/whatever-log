"""단계 나누기·분 바꾸기·보이는 %의 골든 표."""

import pytest

from summary.bank import Thresholds
from summary.tiers import classify, floor_rate, to_minutes

THRESHOLDS = Thresholds(partial=40, close=80, achieved=100, exceeded=120)


@pytest.mark.parametrize(
    ("minutes", "target", "tier"),
    [
        (0, 0, "off_day"),
        (90, 0, "off_day"),  # 목표 없는 요일은 시간이 있어도 평가하지 않는다
        (0, 100, "none"),
        (1, 100, "low"),
        (39, 100, "low"),
        (40, 100, "partial"),
        (79, 100, "partial"),
        (80, 100, "close"),
        (99, 100, "close"),
        (100, 100, "achieved"),
        (119, 100, "achieved"),
        (120, 100, "exceeded"),
        (1440, 100, "exceeded"),
        # 정수 비교: 반올림한 %로 비교하지 않는다(119/120 = 99.2% → close, 2/5 = 40% → partial)
        (119, 120, "close"),
        (2, 5, "partial"),
        (59, 150, "low"),  # 39.3%
        (60, 150, "partial"),
    ],
)
def test_classify(minutes, target, tier) -> None:
    assert classify(minutes, target, THRESHOLDS) == tier


def test_negative_values_are_refused() -> None:
    with pytest.raises(ValueError):
        classify(-1, 10, THRESHOLDS)


@pytest.mark.parametrize(("minutes", "target", "rate"), [(0, 100, 0), (1, 300, 0), (119, 120, 99), (120, 120, 100), (299, 100, 299), (5, 0, None)])
def test_the_shown_rate_is_floored(minutes, target, rate) -> None:
    assert floor_rate(minutes, target) == rate


@pytest.mark.parametrize(("seconds", "minutes"), [(0, 0), (29, 0), (30, 0), (31, 1), (89, 1), (90, 2), (150, 2), (3600, 60), (-5, 0)])
def test_seconds_become_minutes_like_the_uploaded_daily_minutes(seconds, minutes) -> None:
    # goalsync.daily와 같은 round(0.5는 짝수 쪽): 30초 = 0분, 90초 = 2분, 150초 = 2분
    assert to_minutes(seconds) == minutes
