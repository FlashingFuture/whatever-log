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
| `PUT /progress`, `POST /progress/remove`, `GET /progress?from&to` | 이 기기의 날짜별 달성 줄 쓰기(50개씩)·지우기, 구간(최대 400일) 합산. 쓰기는 기기도 적는다(아래 "기기") |
| `GET /devices`, `PUT·PATCH·DELETE /devices/{id}` | 동기화하는 기기들 / 기기 알리기(`{kind}`) · 이름(`{name}`, null이면 지움) · 지우기 — 아래 "기기" |
| `GET·PUT·PATCH·DELETE /mail/subscription` | 보고서 메일 구독(사용자당 하나, `user_id` UNIQUE) |
| `POST /mail/test` | 로그인한 본인 주소로만 시험 메일 |
| `GET /mail/unsubscribe`, `POST /mail/webhooks/resend` | 원클릭 수신 거부(서명된 링크) / 반송·신고 웹훅 |

토큰이 필요한 요청은 `Authorization: Bearer`(없거나 만료면 401), 응답은 `Cache-Control: no-store`, 오류 형식은 hub와 같다. 요청 로그에는
`메서드 경로 상태 시간`만 남긴다(쿼리·헤더·본문·이메일 없음).

## 기기

- `devices` 테이블(0008): 무작위 기기 ID, 종류, 사용자가 붙인 이름, 처음·마지막으로 동기화한 시각, 지운 시각, 지운 뒤 다시 동기화한 시각(`reappeared_at`).
  그 전에는 달성 줄의 `device_id`를 모아 목록을 만들었다 — 0008이 그 기기들을 옮긴다(종류·이름 없이).
- **알리기**(`PUT /devices/{id}` `{kind}`): 에이전트가 주기마다 부른다. 마지막 동기화 시각과 종류를 적고, 처음 보는 기기는 자리가 있을 때만 더하며, **지운 기기면
  되살리고 `reappeared_at`을 적는다**(막지 않는다 — 화면이 "다시 나타남"으로 보인다). 달성 줄 쓰기(`PUT /progress`)도 같은 일을 한다(종류를 모르는 옛 앱).
- 종류는 목록을 닫지 않는다(소문자·숫자·`-`, 1~20자) — 새 앱이 서버보다 먼저 새 종류를 보낼 수 있다. 이름은 목표 이름과 같은 규칙(NFC·제어 문자·앞뒤 공백 없음)으로 1~30자.
- **기기는 사용자당 10대**(지우지 않은 기기). 자리 확인과 쓰기가 한 문장(`INSERT … SELECT … WHERE COUNT < 10`)이라 동시에 마지막 자리를 노려도 넘지 않는다.
- **지우기**: 그 기기의 달성 줄을 지우고, 기기 줄은 이름을 비운 채 지운 표시만 남긴다. 그사이 지운 기기의 달성 줄은 받지 않는다.

## 메일

서버의 나머지는 `MailPort`만 안다. 서비스 어댑터(`resend.ts`)와 `factory.ts`·`config.ts`만 서비스별이다. 실패는 예외가 아니라 분류(`unauthorized`·`rejected`·
`rate_limited`·`unavailable`)로 돌려준다. 발신 도메인은 `wrangler.toml`의 `MAIL_FROM_DOMAIN`(비면 샌드박스). 날짜 검사·변환은 `src/days.ts` 한 곳.

### 구독

- 사용자당 하나(`user_id` UNIQUE, `INSERT … ON CONFLICT`). 다른 목표에 신청하면 막지 않고 "옮길까요?"를 확인한다. 서버와 동기화된 목표만 신청할 수 있다.
- 상태: `active`(발송 중) / `paused`(사용자가 끔) / `ended`(목표 종료·삭제·동기화 해제로 자동 종료).
- 주기는 매일(전날 하루)·매주(지난 월~일, 요일)·매월(지난달, 1~28일)이고 보낼 시각과 시간대(IANA)를 함께 저장한다. 고칠 때는 지금 구독의 시간대를 그대로 둔다.
  **매일은 무료 요금제에서 구독자 50명까지**만 연다(`LIMITS.dailySubscribers` — 서버 전체 하루 상한의 대부분을 쓰므로 그 뒤로는 매주·매월만).
- 첫 신청 때 사용자당 한 번 확인 메일(`welcomed_at`, 영구 — 신청·해지를 반복해 메일을 쏟지 못하게). 메일마다 원클릭 수신 거부 링크(서명), 반송·스팸 신고된
  주소(`mail_suppressions`)에는 보내지 않는다.

### 보고서 발송

- Cron이 10분마다 돌며 보낼 구독을 고른다(무료 플랜의 Cron 개수 제한 때문에 하나로). 한 실행은 D1 쿼리 예산(`LIMITS.queriesPerRun`) 안에서만 보내고 남은 것은 다음 실행이 보낸다.
- **보고서 구간**: 매일 = 전날 하루, 매주 = 지난 월~일, 매월 = 지난달(구독의 시간대 기준 날짜). 목표가 끝나면 마지막 보고서를 보내고 구독을 끝낸다.
- 내용은 목표 이름·구간·달성(모든 기기의 합)과 달성률(매주·매월은 날짜별 줄)이고 프로세스·사이트는 없다. 달성은 PC가 올린 값이라 "마지막 동기화 시각 기준"을 적는다.
  그 위에 고정 안내 한 줄 — "기기별로 무엇을 했는지는 각 PC의 whatever.log 앱에서 볼 수 있어요."(`DEVICE_DETAIL_NOTE`, 기기별 내용과 하루 보고서는 각 PC의 앱에만 있다).

### 한도와 비용 가드

- 사용자당 하루 시험 메일 3통·보고서 2통·확인 메일 1통, 서버 전체 하루 80통(UTC 날짜, `config.ts`의 `LIMITS`) — Resend 무료 한도(하루 100통, 월 3,000통)보다 낮게
  잡아 청구가 늘기 전에 코드가 먼저 멈춘다. 확인과 자리 잡기는 한 SQL 문으로 한다(동시에 몰려도 넘지 않는다).
- 발송 기록(`mail_sends`)에는 사용자 키(Google `sub`의 SHA-256)·종류·날짜·접수 번호만 있고 주소·제목·본문은 없다. 계정을 지워도 남아 한도를 초기화하지 못한다(이틀 뒤 정리).
- 무료 구성은 한도에 닿으면 청구가 아니라 멈춘다. 유료로 올리기 전에 `LIMITS`를 먼저 본다.

### 지켜야 할 것

하나만 깨져도 중복 메일이 가거나 발송이 밀린다.

1. **자리(한도)는 접수되지 않았음이 확실한 실패(키 오류·거절·한도)에서만 돌려준다.** 결과를 모르는 실패(5xx·네트워크·시간 초과·접수 번호 없음)는 이미 접수됐을 수
   있어 자리를 유지한다 — 돌려주면 재시도가 새 멱등 키로 같은 메일을 한 번 더 보낸다.
2. **보고서는 (구독, 보낼 날)마다 한 번**: `mail_reports` 기본 키에 먼저 넣은 실행만 보낸다(Cron이 겹쳐도). 멱등 키는 `report-<구독 id>-<보낼 날>`, 확인 메일은 `welcome-<구독 id>`.
3. **결과를 모르면 `unknown`**: 그 구간은 멱등 키가 살아 있는 동안(**첫 시도부터 23시간** — Resend는 24시간 기억한다)만 같은 키로 다시 보내고, 그 뒤로는 다시 보내지
   않는다. 다시 보내던 구간이 요청 전에 막히면 행을 지우지 않고 `unknown`으로 되돌려 첫 시도 시각을 지킨다. 도중에 죽은 실행이 남긴 `sending`은 30분 뒤(멱등 키 기간 안에서만) 다시 잡는다.
4. **같은 키로 다시 보낼 때 한도를 다시 잡지 않는다** — 첫 시도의 자리(`mail_reports.send_token`)를 쓴다. 장애가 이어져도 다른 발송을 막지 않는다. 요청 **전**의 실패(한도,
   보고서 계산 오류)는 자리와 한도를 모두 돌려준다. 거절된 구간은 `failed`로 두고 다시 보내지 않는다.
5. **시험 메일은 로그인한 본인 주소로만** 간다(요청 본문의 주소를 읽지 않는다 — 스팸 중계가 되지 않게).
6. **구독을 바꾸는 요청은 "확인한 로그인"이 지금 로그인과 같을 때만**: 화면이 구독을 읽을 때 받은 `email`·`session`을 함께 보내고, 다르면 hub가 서버를 부르지 않고
   거절한다(폼을 연 사이 계정이 바뀌었을 때 다른 사람의 구독을 바꾸지 않게 — 기기 삭제·계정 삭제와 같은 규칙). 이 둘은 서버로 보내지 않는다.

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

### 처음 설정 (저장소 관리자가 한 번)

- Cloudflare API 토큰은 **`Account / Workers Scripts / Edit`와 `Account / D1 / Edit`만**, 이 계정 하나에만, 만료일을 두고 만든다.
- GitHub `production` 환경: **Required reviewers**(배포 승인자)를 둔다. 토큰과 계정 ID는 저장소 비밀이 아니라 **환경 비밀**(`CLOUDFLARE_API_TOKEN`·`CLOUDFLARE_ACCOUNT_ID`)로 — 승인된 배포만 읽는다.
- 협업자가 생기면 배포 가능 브랜치를 `main`과 보호된 패턴으로 좁히고 "Prevent self-review"를 켠다.

되돌리기: 코드는 Cloudflare에서 이전 Worker로(규칙 1 덕에 새 DB에서 돈다). DB는 앞으로만 가고, 데이터 사고는 D1 Time Travel(최근 30일)이 마지막 수단이다.
운영 비밀(`GOOGLE_CLIENT_SECRET`·`RESEND_API_KEY`·`MAIL_LINK_SECRET`·`RESEND_WEBHOOK_SECRET`)은 `wrangler secret put`으로 Cloudflare에만 둔다.

## 로컬 시험

`docker compose up server`가 Worker + 로컬 D1을 `127.0.0.1:8790`에 띄운다. 앱은 `WHATEVER_LOG_SERVER_URL=http://127.0.0.1:8790`으로 그 서버를 쓴다.

## 주요 이슈

- 요청 속도 제한이 없다.
- API 번호가 같은 채로 코드만 뒤로 가는 배포는 막지 못한다 — 브랜치를 먼저 배포했으면 그 PR을 먼저 병합한다.
- 무료 플랜 한도(Workers 요청, D1, Resend 하루 발송)는 사용자가 늘면 다시 따진다.
