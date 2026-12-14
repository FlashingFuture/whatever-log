# 코드 서명(setup·언인스톨러)

상태: 구상. 1.0.0-beta.5에서 조사했지만, 사용자가 적은 지금은 서명 없이 내기로 했다. 필요해지면(SmartScreen 경고로 설치를 포기하는 사용자가 생기거나,
winget 등 서명을 요구하는 배포 경로를 쓸 때) 버전에 넣는다. 그때 이 문서를 그 버전 문서로 옮긴다([docs/README.md](../../README.md) 규칙 2).

조사한 내용(2026-12 기준 — 다시 확인하고 쓴다):


**무엇에**: setup과 언인스톨러. 창·백그라운드의 `whatever-log.exe`는 이름만 바꾼 `pythonw.exe`라 python.org(PSF)의 서명이 그대로 있다. 번들의 파이썬·의존성
바이너리(`.pyd`·`.dll`)는 남이 만든 것이라 **우리 이름으로 서명하지 않는다**(SignPath 조건도 같다: 남의 바이너리는 서명 없이 설치 파일 안에 넣을 수 있다).
앱 소스(`.py`)는 서명 대상이 아니다.

**기대치**: 서명해도 SmartScreen 경고는 바로 사라지지 않는다 — 받은 횟수로 평판이 쌓인다(EV 인증서도 이제 바로 평판을 주지 않는다고 알려져 있다).
얻는 것은 "알 수 없는 게시자" 대신 이름이 보이는 것과 파일이 바뀌지 않았다는 보증이다. 2026-03부터 코드 서명 인증서는 최대 460일이라(CA/B Forum)
어느 쪽이든 해마다 갱신하고, 서명에는 타임스탬프를 붙여 인증서가 만료돼도 서명이 유효하게 한다.

**선택지** (2026-12 확인)

| | 비용 | 게시자 이름 | 이 프로젝트에 |
| --- | --- | --- | --- |
| **SignPath Foundation** | 무료 | SignPath Foundation(인증서는 법인에만 나온다) | **1순위.** 공개 저장소·MIT·GitHub Actions 빌드라 조건에 맞는다. 단 심사가 재량이고, 조건 문서가 아직 초안이다 |
| Certum 오픈소스 코드 서명(클라우드 SimplySign) | 약 €49/년 | 개인 이름 | 2순위. 비상업 오픈소스용 개인 인증서. CI에서 SimplySign으로 자동 서명할 수 있는지는 신청 전에 확인한다 |
| Azure Artifact Signing(옛 Trusted Signing) | 월 사용료 | 개인/법인 이름 | 쓸 수 없다 — 개인은 미국·캐나다만. 한국은 법인만 |
| 일반 OV 인증서 | 연 수십만 원~ | 개인/법인 이름 | 하드웨어 키(토큰·클라우드 HSM)가 필수라 CI 연결이 번거롭고 비싸다. 위 둘이 안 될 때만 |

**SignPath Foundation 조건과 우리가 맞추는 방법** ([signpath.org/terms](https://signpath.org/terms.html), 초안)

| 조건 | 우리 |
| --- | --- |
| OSI 라이선스, 상업 이중 라이선스·독점 코드 없음 | MIT, 독점 코드 없음 |
| 활발히 관리됨, **서명할 형태로 이미 출시됨** | setup은 1.0.0-beta.5에서 처음 냈다 — 그 뒤라면 조건에 맞는다 |
| 자기 프로젝트·자기 바이너리만 서명 | setup·언인스톨러만 서명(위 "무엇에") |
| 소스에서 검증 가능하게 빌드(빌드 스크립트·CI 설정도 소스) | `scripts/build_release.py` + `release.yml`(GitHub Actions)로만 만든다 |
| 릴리스마다 서명 수동 승인 | 태그 → 워크플로가 서명 요청 → SignPath에서 승인 |
| 팀 전원 MFA(SignPath, GitHub) | GitHub은 켜짐(2026-12-11 확인). SignPath 계정은 신청 때 MFA로 만든다 |
| 역할: 작성자·검토자(외부 기여는 검토)·승인자 | 1인 유지보수라 셋 다 유지보수자. 외부 PR은 검토 후 병합 |
| **서명 정책을 홈페이지·다운로드 페이지에 공개**("Code signing policy" — SignPath 표기, 역할, 개인정보 링크). 신청 양식도 "다운로드 페이지에 SignPath Foundation으로 서명한다는 언급"을 신청 시점에 요구한다 | 신청할 때 README 설치 절 아래에 "Code signing policy"(SignPath 표기 그대로 + 신청 중 상태 줄)를 두고 Release 본문에서 링크한다. 승인되면 상태 줄만 고친다. 1.0.0-beta.5에 한 번 넣었다가 신청을 미루면서 뺐다 |
| 개인정보: 정해진 곳 외로 보내는 수집은 개인정보 정책·설치 중 표시·끌 수 있음 | 정책은 [data-handling.md](../../data-handling.md). 로그인·동기화는 사용자가 켜야 동작하고, 업데이트 확인은 "알림 끄기"로 끈다. 설치 화면에 링크(1.0.0-beta.5 #2) |
| 시스템 설정을 바꾸면 알린다 | 설치 화면에 자동 시작·주소 등록을 알린다(1.0.0-beta.5 #2) |
| 설치가 있으면 제거도 있어야 한다 | `uninstall`과 "설정 → 앱" 제거(1.0.0-beta.5) |
| 서명할 파일의 제품 이름 = 프로젝트 이름, 버전은 빌드마다 같은 값 | setup 파일 정보: 제품 이름 `whatever.log`, 버전 `VERSION`(1.0.0-beta.5 #2) |
| 해킹 도구 아님 | 해당 없음 |

**신청 양식에 쓸 값**: 이름 `whatever.log`, 저장소·홈페이지 `https://github.com/FlashingFuture/whatever-log`, 다운로드 페이지는 README의 "Code signing policy" 절,
개인정보 정책은 `docs/data-handling.md`, 유지보수 형태 Individual, 빌드 GitHub Actions. 평판 칸은 숫자를 있는 그대로 적는다(작으면 거절될 수 있다 — 그때는 Certum).
