# 베타 개발 기록 (1.0.0-beta.1 ~ 1.0.0-beta.4 개발 중)

이 폴더는 베타 기간에 쓴 설계 문서의 **원본**이다(2026-12-07에 옮겼다). 결론이 바뀐 논의와 폐기한 대안도 그대로 남아 있으니 **지금 상태의 기준으로 쓰지 않는다** —
지금 상태는 [최상위 문서](../../README.md)가 기준이다. 이 폴더의 파일은 고치지 않는다.

## 베타에서 만든 것

| 묶음 | 내용 | 주로 다룬 문서 |
| --- | --- | --- |
| 기록 | 15초 틱(활성 창·창 목록·입력), SQLite 저장, 백그라운드 상시 실행과 supervisor, 유휴 기준 90초, exe 경로·아이콘, 확장 없는 브라우저 사이트 기록 | `recorder-sqlite-design.md`, `2026-10-idle-threshold.md`, `2026-10-hub-architecture.md` |
| 조회 | hub(로컬 API)와 화면(Vite + pywebview), 일·주·월 구간 탐색, 프로세스 상세, 세로 막대 차트 | `2026-10-hub-architecture.md`, `2026-10-desktop-ui-framework.md` |
| 공통 | 오류 처리 원칙과 공통 계약(종료 코드, API 에러 형식) | `2026-10-error-handling.md` |
| 목표 | 목표·연결(프로세스·사이트)·엄격한 검증, 목표 개요, 캐러셀, 기간, 하루 스냅샷 | `goals-design.md`, `goal-management.md` |
| 알림 | 알림 규칙과 알림 에이전트(Windows 토스트, 박동 감시), 홈 "오늘의 알림" | `goal-management.md`, `home-alerts-and-launch.md` |
| 계정·동기화 | Google 로그인(서버 코드 교환), 목표·기기별 달성 동기화, 상태 칩, 기기 관리(숨김), 계정 삭제 | `auth-design.md`, `sync-design.md`, `sync-client.md` |
| 서버 | Cloudflare Workers + D1, 배포 워크플로와 규칙, 메일(Resend) 구독·보고서 발송, 발신 도메인 | `deploy.md`, `mail-design.md`, `domain-decision.md` |
| 화면 상태 | 상태 전략(진실은 hub, 브라우저 저장소 미사용, 단계·reduce), 로그인 상태 | `ui-state.md` |
| 설치·배포 | `whatever-log` 명령, 릴리스 번들(임베더블 파이썬), 데이터 폴더, 버전, 새 버전 알림 | `packaging.md`, `updates.md` |
| 성능 | 메모리 줄이기(작업 집합, WebView2 `--disable-gpu`) | `memory.md` |
| 개발 환경 | Node·pnpm 버전 올리기 | `2026-10-nodejs-pnpm-version-upgrade.md` |
| 바로 실행 | 화면에서 기록된 프로그램 실행(규칙, 포커스 시험 결과) | `home-alerts-and-launch.md` |

출시: `v1.0.0-beta.1`(배포된 `install.cmd`의 줄바꿈 문제로 Release를 내림), `v1.0.0-beta.2`, `v1.0.0-beta.3`. 1.0.0-beta.4는 개발 중이며
그 뒤의 목표와 개발 목록은 [../1.0.0-beta.4.md](../1.0.0-beta.4.md)에 있다.

## 베타에서 굳힌 원칙 (최상위 문서에 이어진다)

- 기록·집계·목표·알림은 로그인 없이 이 PC 안에서 돈다. 서버로는 목표와 날짜별 달성 분만 간다.
- 규칙의 원본은 한 곳(목표·알림은 `packages/goals`, 집계 정의는 `packages/aggregation`)이고 화면은 보여 주기만 한다.
- 감독(재시작·포기·박동)은 supervisor 한 곳, 경로는 `common.paths` 한 곳.
- 서버는 워크플로로만 배포하고, 마이그레이션은 추가만 하며, 서버를 먼저 앱은 그다음.
