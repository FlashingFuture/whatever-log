"""시간 표기(서버 메일과 같은 출력)와 문장 고르기 해시.

시간 표기는 서버 코드(`apps/server/src/mail/report.ts`의 `formatMinutes`)를 실제로 실행해 비교한다 — `node`(22.6 이상, TypeScript 직접 실행)가
없으면 그 시험만 건너뛴다.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from summary.text import fnv1a32, format_minutes

ROOT = Path(__file__).resolve().parents[3]
SERVER_REPORT = ROOT / "apps" / "server" / "src" / "mail" / "report.ts"


@pytest.mark.parametrize(
    ("total", "text"),
    [(0, "0분"), (1, "1분"), (59, "59분"), (60, "1시간"), (61, "1시간 1분"), (120, "2시간"), (200, "3시간 20분"), (659, "10시간 59분"), (1440, "24시간")],
)
def test_format_minutes(total, text) -> None:
    assert format_minutes(total) == text


def test_negative_minutes_are_refused() -> None:
    with pytest.raises(ValueError):
        format_minutes(-1)


@pytest.mark.skipif(shutil.which("node") is None or not SERVER_REPORT.exists(), reason="node와 서버 소스가 있어야 한다")
def test_the_server_mail_formats_minutes_the_same_way() -> None:
    totals = list(range(0, 24 * 60 + 1))
    script = (
        f"import {{ formatMinutes }} from {json.dumps(SERVER_REPORT.as_uri())};"
        f"process.stdout.write(JSON.stringify({json.dumps(totals)}.map((t) => formatMinutes(t))));"
    )
    result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    # node가 있는데 서버 코드가 실패하면 건너뛰지 않고 실패로 본다 — 건너뛰면 서버 쪽 표기 회귀를 놓친다
    assert result.returncode == 0, f"node가 서버 코드를 실행하지 못했다: {result.stderr[:500]}"
    server = json.loads(result.stdout)
    assert [format_minutes(total) for total in totals] == server


@pytest.mark.parametrize(("text", "value"), [("", 0x811C9DC5), ("a", 0xE40C292C), ("foobar", 0xBF9CF968)])
def test_fnv1a32_matches_the_reference_values(text, value) -> None:
    assert fnv1a32(text) == value


def test_fnv1a32_hashes_utf8_bytes() -> None:
    assert fnv1a32("공부") == fnv1a32("공부") != fnv1a32("공부 ")
    assert 0 <= fnv1a32("7:2026-12-07") < 2**32
