"""문장에 넣는 값의 표기와, 문장을 고를 때 쓰는 해시."""


def format_minutes(total: int) -> str:
    """분을 "45분" / "2시간" / "3시간 20분"으로. 서버 메일의 `formatMinutes`(apps/server/src/mail/report.ts)와 같은 출력이라
    같은 사용자가 메일과 알림에서 같은 표기를 본다(시험이 서버 코드를 실행해 비교한다)."""
    if total < 0:
        raise ValueError("시간은 0 이상이어야 한다")
    hours, minutes = divmod(total, 60)
    if hours == 0:
        return f"{minutes}분"
    return f"{hours}시간" if minutes == 0 else f"{hours}시간 {minutes}분"


def fnv1a32(text: str) -> int:
    """FNV-1a 32비트 해시(UTF-8 바이트). 같은 입력에 늘 같은 값이라, 같은 (목표, 날)에는 같은 문장이 나와 시험할 수 있다."""
    value = 0x811C9DC5
    for byte in text.encode("utf-8"):
        value ^= byte
        value = (value * 0x01000193) & 0xFFFFFFFF
    return value
