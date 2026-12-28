"""화면의 TS 선언을 모양 원본에서 다시 만든다(개발용).

    uv run python -m hubapi            # 만든 내용을 보여 주기만 한다
    uv run python -m hubapi --write    # apps/ui/src/api/types.ts에 쓴다
"""

import argparse
import sys
from pathlib import Path

from hubapi.typescript import render

TYPES_TS = Path(__file__).resolve().parents[4] / "apps" / "ui" / "src" / "api" / "types.ts"


def main(argv: list[str] | None = None) -> int:
    """모양 원본(`shapes.py`)을 고친 뒤 화면의 선언을 맞추려고 부른다. 셸의 `>`는 쓰지 않는다(PowerShell은 UTF-16으로 쓴다)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help=f"{TYPES_TS}에 쓴다")
    args = parser.parse_args(argv)
    text = render()
    if args.write:
        TYPES_TS.write_text(text, encoding="utf-8", newline="\n")
        print(f"썼어요: {TYPES_TS}")
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
