"""하루 결과를 단계(tier)로 나누고, 화면·알림에 보일 숫자를 만든다.

단계는 문장 은행에서 어느 묶음의 문장을 쓸지 정한다. 비교는 정수로 하고(반올림한 %로 비교하지 않는다), 보이는 %는 내림이다 —
그래야 "100%인데 달성 아님"이 생기지 않는다.
"""

from summary.bank import Thresholds

OFF_DAY = "off_day"
NONE = "none"
LOW = "low"
PARTIAL = "partial"
CLOSE = "close"
ACHIEVED = "achieved"
EXCEEDED = "exceeded"
# 달성으로 치는 단계(연속 달성 문장을 붙일 수 있다)
MET_TIERS = frozenset({ACHIEVED, EXCEEDED})


def to_minutes(seconds: float) -> int:
    """초 단위 수행 시간을 분으로 — 서버에 올리는 달성 분(`goalsync.daily`)과 같은 `round`라 이 PC 값과 서버 합계의 단위가 같다.

    파이썬 `round`는 0.5를 짝수 쪽으로 보내므로 30초는 0분, 31초는 1분이다. 경계를 따로 맞추지 않는 것이 규칙이다.
    """
    return max(0, round(seconds / 60))


def classify(minutes: int, target: int, thresholds: Thresholds) -> str:
    """하루의 단계. 목표량이 0이면 목표 없는 날(`off_day`), 수행 시간이 0이면 `none`, 아니면 비율로 나눈다(`minutes * 100 >= target * 경계`)."""
    if minutes < 0 or target < 0:
        raise ValueError("시간은 0 이상이어야 한다")
    if target == 0:
        return OFF_DAY
    if minutes == 0:
        return NONE
    scaled = minutes * 100
    if scaled >= target * thresholds.exceeded:
        return EXCEEDED
    if scaled >= target * thresholds.achieved:
        return ACHIEVED
    if scaled >= target * thresholds.close:
        return CLOSE
    if scaled >= target * thresholds.partial:
        return PARTIAL
    return LOW


def floor_rate(minutes: int, target: int) -> int | None:
    """목표 대비 %(내림). 목표량이 0이면 뜻이 없으므로 None."""
    if target <= 0:
        return None
    return minutes * 100 // target
