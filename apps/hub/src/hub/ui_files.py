"""빌드된 화면(`apps/ui/dist`)의 파일을 hub 주소(`http://127.0.0.1:8787/`)에서 내주기 위한 규칙: 요청 경로 → 파일, 형식, 캐시.

앱 창과 브라우저 탭이 같은 주소에서 같은 화면을 연다(docs/hub.md "화면 파일"). 화면 파일에는 기록이 들어 있지 않지만, 경로를 따라
dist 밖의 파일을 읽지 못하게 dist 안의 파일만 낸다.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from goals.validation import PROCESS_NAME_MAX_UTF16_UNITS

INDEX = "index.html"
#: Vite가 이름에 내용 해시를 붙여 내는 폴더. 내용이 바뀌면 이름이 바뀌므로 길게 캐시해도 옛 화면이 남지 않는다.
HASHED_PREFIX = "/assets/"
LONG_CACHE = "public, max-age=31536000, immutable"
#: 해시가 없는 파일(index.html 등)은 쓸 때마다 바뀌었는지 묻는다 — 업데이트 뒤 브라우저가 옛 화면을 들고 있지 않게.
NO_CACHE = "no-cache"

# 확장자 → Content-Type. 파이썬의 mimetypes는 Windows 레지스트리를 읽어 .js를 text/plain으로 줄 수 있어(그러면 모듈 스크립트가 거부된다) 직접 정한다.
_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".json": "application/json; charset=utf-8",
}


@dataclass(frozen=True)
class UiFile:
    """내줄 화면 파일 하나와 그 응답 헤더 값."""

    path: Path
    content_type: str
    cache_control: str


def find_ui_file(ui_dir: Path, url_path: str) -> UiFile | None:
    """요청 경로에 맞는 dist 안의 파일. `/`는 index.html. 없거나 dist 밖을 가리키면(`..`, 절대 경로 등) None."""
    relative = unquote(url_path).lstrip("/") or INDEX
    if "\\" in relative or "\x00" in relative:
        return None
    root = ui_dir.resolve()
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    content_type = _CONTENT_TYPES.get(candidate.suffix.lower(), "application/octet-stream")
    cache = LONG_CACHE if url_path.startswith(HASHED_PREFIX) else NO_CACHE
    return UiFile(candidate, content_type, cache)


# 화면 주소(해시)에서 `#/` 뒤의 가장 긴 것: 프로세스 상세(`process/<이름>`). 이름은 UTF-16 255자까지이고 encodeURIComponent는 한 자를
# 많아야 9글자(`%XX` 셋)로 늘린다(서로게이트 쌍은 두 자에 12글자라 더 짧다).
_ROUTE_MAX_LENGTH = len("process/") + 9 * PROCESS_NAME_MAX_UTF16_UNITS
# `#/` 다음에 주소에 그대로 쓸 수 있는 글자만(화면은 이름 같은 값을 encodeURIComponent로 싣는다).
_PAGE_ROUTE = re.compile(rf"#/[A-Za-z0-9\-._~%/!'()*]{{0,{_ROUTE_MAX_LENGTH}}}")


def page_url(port: int, route: str) -> str | None:
    """이 hub에서 그 화면을 여는 주소(`http://127.0.0.1:<port>/#/...`). 화면 주소 모양이 아니면 None."""
    if _PAGE_ROUTE.fullmatch(route) is None:
        return None
    return f"http://127.0.0.1:{port}/{route}"
