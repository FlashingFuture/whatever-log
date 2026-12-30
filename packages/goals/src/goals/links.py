"""연결(목표에 이어 둔 프로세스·사이트)의 종류와 비교 키 — 모든 모듈이 여기서 가져다 쓴다.

연결 하나는 (종류, 이름)이다. 프로세스는 `이름.exe`, 사이트는 저장 모양 `브라우저/도메인`(둘 다 `/`를 가질 수 없어 모호하지 않다).
같은 연결인지는 대소문자를 무시하는 비교 키로 본다 — 검증·저장·시간 맞추기·연결 줄의 체크가 같은 키를 써야 어긋나지 않는다.
의존이 없는 모듈이라 models도 쓸 수 있다(validation은 models를 쓰므로 models가 validation을 쓰면 순환이 생긴다).
"""

KIND_PROCESS = "process"
KIND_SITE = "site"
# 연결 종류의 유일한 목록. 종류를 더하면 이 목록과 아래 키 함수를 고친다(종류별 표로 넓히는 것은 따로 미뤄 둔 결정이다).
LINK_KINDS = (KIND_PROCESS, KIND_SITE)
# 표의 `CHECK (kind IN (...))`에 넣는 같은 목록.
LINK_KINDS_SQL = ", ".join(f"'{kind}'" for kind in LINK_KINDS)


def process_key(name: str) -> str:
    """프로세스 이름의 비교 키. Windows 파일 이름은 대소문자를 구분하지 않으므로 casefold로 같게 본다.

    목표에 연결된 프로세스와 기록된 프로세스를 맞춰 볼 때, 그리고 한 프로세스가 두 목표에 연결되는
    것을 막을 때 모두 이 키를 쓴다.
    """
    return name.casefold()


def site_key(browser: str, domain: str) -> str:
    """사이트 연결의 비교 키: `브라우저 키/도메인`. 브라우저 이름과 도메인 모두 `/`를 가질 수 없어 모호하지 않다."""
    return f"{process_key(browser)}/{domain.casefold()}"


def site_link_name(browser: str, domain: str) -> str:
    """사이트 연결의 저장 이름 `브라우저/도메인`(연결 줄·체크·하루 분의 이름)."""
    return f"{browser}/{domain}"


def link_name_key(kind: str, name: str) -> str:
    """연결 하나(종류, 이름)의 비교 키. 사이트의 이름은 저장 모양 `브라우저/도메인`이다."""
    if kind == KIND_SITE:
        browser, _, domain = name.partition("/")
        return site_key(browser, domain)
    return process_key(name)
