# 서버 (apps/server)

Cloudflare Workers + D1(무료 플랜). 로그인(토큰 발급), 목표 동기화, 보고서 메일을 맡는다. 앱은 `packages/cloud`로만 부른다.
도메인은 `whateverlog.com`(Cloudflare Registrar + DNS), 메일은 Resend(무료 플랜)로 보낸다.

## API

| 요청 | 설명 |
| --- | --- |
| `GET /health`, `GET /version` | 살아 있는지 / `{"api": <API 번호>, "commit": <배포한 커밋>}` |
| `POST /auth/google` | 인증 코드 교환과 Google ID 토큰 검증(JWKS, `aud`·`exp`·`iss`·`email_verified`) → 자체 토큰 |
| `POST /auth/logout`, `DELETE /account` | 토큰 폐기 / 사용자와 모든 데이터 삭제 |
| `GET /goals`, `PUT·DELETE /goals/{id}` | 목표(최대 20). 수정은 `base_revision` 일치 필요(아니면 409). 기간 칸이 없는 수정은 서버의 기간을 그대로 둔다(이전 앱 호환) |
| `PUT /progress`, `POST /progress/remove`, `GET /progress?from&to` | 이 기기의 날짜별 달성 줄 쓰기(50개씩)·지우기, 구간(최대 400일) 합산. 기기는 사용자당 10대 |
| `GET /devices`, `DELETE /devices/{id}` | 달성을 보낸 기기들(이름 없음) / 그 기기의 줄 삭제 |
| `GET·PUT·PATCH·DELETE /mail/subscription` | 보고서 메일 구독(사용자당 하나, `user_id` UNIQUE) |
| `POST /mail/test` | 로그인한 본인 주소로만 시험 메일 |
| `GET /mail/unsubscribe`, `POST /mail/webhooks/resend` | 원클릭 수신 거부(서명된 링크) / 반송·신고 웹훅 |

토큰이 필요한 요청은 `Authorization: Bearer`(없거나 만료면 401), 응답은 `Cache-Control: no-store`, 오류 형식은 hub와 같다. 요청 로그에는
`메서드 경로 상태 시간`만 남긴다(쿼리·헤더·본문·이메일 없음).

## 메일

- 서버의 나머지는 `MailPort`만 안다. 서비스 어댑터(`resend.ts`)와 `factory.ts`·`config.ts`만 서비스별이다. 실패는 예외가 아니라 분류(`unauthorized`·`rejected`·
  `rate_limited`·`unavailable`)로 돌려준다. 발신 도메인은 `wrangler.toml`의 `MAIL_FROM_DOMAIN`(비면 샌드박스).
- **보고서 발송**: Cron이 10분마다 돌며 보낼 구독을 고른다. 주기는 매일(전날 하루)·매주(지난 월~일)·매월(지난달, 1~28일), 시각과 시간대(IANA)를 함께
  저장한다. (구독, 구간 키) 유일 제약으로 중복 발송을 막는다. 내용은 목표 이름·구간·달성(모든 기기의 합)과 달성률이고, 프로세스·사이트는 없다.
  "마지막 동기화 시각 기준"을 적는다. 목표가 끝나면 마지막 보고서를 보내고 구독을 끝낸다.
- 첫 신청 때 사용자당 한 번 확인 메일(`welcomed_at`). 반송·스팸 신고된 주소에는 보내지 않는다.
- **비용 가드**: 무료 구성은 한도에 닿으면 청구가 아니라 멈춘다. 사용자별·서버 전체 발송 한도(`config.ts`의 `LIMITS`)는 계정 삭제로 초기화되지 않는다.
- 날짜 검사·변환은 `src/days.ts` 한 곳(`parseDay`·`dayAt`).

## 배포

**GitHub Actions의 `deploy-server` 워크플로로만** 배포한다(main에 `apps/server/**` 또는 루트 의존성 변경이 들어오거나 직접 실행). `production` 환경의
승인이 필요하고, Cloudflare 토큰은 마이그레이션·배포 단계에만 준다. 배포 전에 운영 `/version`의 API 번호가 이 커밋보다 높으면 멈춘다(뒤로 가지 않기,
의도한 되돌리기는 `allow_downgrade`).

### 규칙

1. **마이그레이션은 추가만 한다.** 칸 삭제·이름 바꾸기·의미 바꾸기는 두 번의 배포로 나눈다. `scripts/tests/test_migrations.py`가 `DROP`·`RENAME`을 막는다.
   **원격에 적용한 마이그레이션 파일은 고치지 않는다**(D1은 파일 이름으로 적용 여부를 기억한다) — 새 파일을 더한다.
2. **서버를 먼저, 앱은 그다음.** 앱이 서버의 새 칸·주소에 기대면 서버 `API_VERSION`(`src/version.ts`)과 앱 `REQUIRED_SERVER_API`(`cloud/compat.py`)를 함께
   올린다(시험이 비교한다). 앱 출시(`release`)는 운영 서버가 그 값 이상인지 먼저 확인한다(`scripts/check_server_api.py`).
3. **이전 앱과의 호환.** 새 서버는 이전 버전 앱의 요청도 받는다(사용자가 앱을 바로 올리지 않는다).
4. **로컬에서 운영에 배포하지 않는다.** 로컬 `wrangler`는 `--local`·`wrangler dev`에만. 그래서 `package.json`에 `deploy` 스크립트가 없다.

되돌리기: 코드는 Cloudflare에서 이전 Worker로(규칙 1 덕에 새 DB에서 돈다). DB는 앞으로만 가고, 데이터 사고는 D1 Time Travel(최근 30일)이 마지막 수단이다.
운영 비밀(`GOOGLE_CLIENT_SECRET`·`RESEND_API_KEY`·`MAIL_LINK_SECRET`·`RESEND_WEBHOOK_SECRET`)은 `wrangler secret put`으로 Cloudflare에만 둔다.

## 로컬 시험

`docker compose up server`가 Worker + 로컬 D1을 `127.0.0.1:8790`에 띄운다. 앱은 `WHATEVER_LOG_SERVER_URL=http://127.0.0.1:8790`으로 그 서버를 쓴다.

## 주요 이슈

- 요청 속도 제한이 없다.
- 협업자가 생기면 `production` 환경의 배포 가능 브랜치를 좁히고 자기 승인을 막아야 한다(지금은 혼자라 열어 두었다).
- API 번호가 같은 채로 코드만 뒤로 가는 배포는 막지 못한다 — 브랜치를 먼저 배포했으면 그 PR을 먼저 병합한다.
- 무료 플랜 한도(Workers 요청, D1, Resend 하루 발송)는 사용자가 늘면 다시 따진다.
