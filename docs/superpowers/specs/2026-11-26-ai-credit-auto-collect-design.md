# AI 크레딧 자동 수집 설계 메모

- 작성: 2026-11-26
- 이슈: Cassiiopeia/suh-project-control#237
- 승인: 소유자가 "해결책을 제시해서 가능하도록" 위임. 방식은 실측 결과로 작업자가 정함
- 앞 문서: [AI 크레딧 장부](2026-11-26-ai-credit-ledger-design.md) (#236)

## 1. 왜

- 장부(#236)는 사람이 적어야 해서 적지 않으면 값이 낡는다.
- OpenAI, Claude 모두 남은 크레딧을 돌려주는 공식 API가 없고, 결제 화면은 Google 계정 로그인(패스키, 휴대폰 승인) 뒤에 있다.

## 2. 실측으로 확인한 것 (2026-11-26)

| 확인 | 결과 |
|---|---|
| Google 로그인은 언제 필요한가 | 처음 들어갈 때만. 그 뒤 OpenAI, Claude 는 자기 도메인 쿠키로 세션을 유지 |
| 그 쿠키만 다른 컴퓨터로 옮겨도 되는가 | Mac 에서 로그인한 세션을 Windows 서버의 화면 없는 Chromium 에 넣어 두 서비스 모두 읽음 |
| Claude 잔액 | `GET /api/organizations/{조직}/prepaid/credits` > `amount` (센트). 조직 목록은 `/api/organizations`, 선불 조직은 `billing_type: prepaid` |
| OpenAI 잔액 | 결제 화면 진입 > 로그인 화면의 "기억된 계정" 버튼 > `POST /v1/dashboard/onboarding/login` 응답에 세션 키와 조직 목록 > 조직별 `GET /v1/dashboard/billing/credit_grants` 의 `total_available` |
| Cloudflare | 헤드리스 셸은 OpenAI 재진입에서 확인 화면에 막힘. 전체 Chromium 의 새 헤드리스(`channel='chromium'`)는 통과 |

## 3. 검토한 방식

| 방식 | 판단 | 이유 |
|---|---|---|
| 서버가 Google 로그인까지 직접 | 채택 안 함 | 패스키, 휴대폰 승인이 필요해 무인 실행 불가 |
| 공식 비용 API 로 잔액 추정 | 채택 안 함 | 실제 잔액이 아니고 프로모션 크레딧, 만료를 반영하지 못함 |
| **로그인된 세션을 서버에 올려 재사용** | **채택** | 실측 성공. Google 쿠키는 서버에 두지 않음 |

## 4. 하는 것 / 하지 않는 것

| 구분 | 내용 |
|---|---|
| 세션 보관 | 제공자별 1개, 허용 도메인 쿠키만 남겨 AES-256-GCM 으로 암호화해 `ai_credit_collector_session` 에 저장. 응답, 로그, 감사에는 쿠키 개수만 |
| 수집 | 기동 3분 뒤 첫 수집, 이후 6시간마다. 관리 화면 "지금 수집". 동시에 한 번만 실행 |
| 세션 갱신 | 수집할 때마다 브라우저가 갱신한 쿠키를 다시 저장 |
| 장부 반영 | 조직 id(`external_account_id`)로 항목 연결. 직접 기록하던 항목이 1개면 그 항목에 연결, 아니면 새 항목. 금액이 바뀐 경우에만 이력 추가, 같으면 확인 시각만 갱신 |
| 건너뜀 | 크레딧을 받은 적 없는 조직(OpenAI 무료 체험 조직 등), Claude 구독 조직 |
| 상태 | `never` 수집 전, `ok`, `login_required` 세션 만료, `failed` 그 외 실패(예외 종류만 기록) |
| 감사 | 세션 올리기, 세션 삭제, 지금 수집 |
| 하지 않음 | Google AI Studio (Google 계정 세션 전체를 서버에 둬야 함), 세션 만료 시 서버가 스스로 재로그인, 잔액 알림 발송, 크레딧 만료일 수집 |

## 5. 작업자 판단

- 계층: `router/ai_credit_collector_router.py` > `service/ai_credit_collector_service.py` > `service/ai_credit_collector_browser_client.py`(읽기), `service/ai_credit_collector_session_repository.py`(저장). 장부 반영 규칙은 `service/ai_credit_service.py` 의 `record_collected_balance`
- 수집 대상의 원본은 `config/ai_credit_collector_config.py` `COLLECTOR_COOKIE_DOMAINS`. 읽기 함수 표(`BALANCE_READERS`), 장부 제공자와 키가 같은지 테스트가 검사
- 암호화 비밀 문구는 `AI_CREDIT_SESSION_SECRET`, 없으면 이미 서버에 있는 `CLAUDE_LOGIN_ACCOUNT_SECRET` 를 같이 씀 (배포 때 `.env` 를 바꾸지 않아도 동작)
- 내부 조회 주소는 공개 계약이 아니라 바뀔 수 있음. 응답 모양이 다르면 `failed` 로 남기고 장부 값은 건드리지 않음

## 6. 세션이 만료됐을 때

1. 관리 화면 자동 수집 카드에 "다시 로그인 필요"가 뜬다.
2. 로그인된 브라우저에서 세션(Playwright storage state)을 내보낸다. Google 로그인이 풀렸으면 휴대폰 승인 1회가 필요하다.
3. `PUT /ai-credit/collector/sessions/{anthropic|openai}` 또는 화면의 "세션 올리기"로 올린 뒤 "지금 수집"으로 확인한다.

## 7. 검증

- 단위: 쿠키 도메인 걸러 내기, 암호화 저장, 수집 실패 상태 기록, 장부 연결 규칙, 내부 응답 변환, API 오류 코드와 감사 기록
- 로컬 실측: 실제 PostgreSQL, 실제 세션으로 올리기 > 지금 수집 > 장부에 OpenAI, Claude 잔액 기록, 갱신된 세션으로 재수집, 화면 라이트, 다크
- 서버 실측(스파이크): Windows 서버 SSH 세션에서 같은 읽기 흐름 성공. 서비스 계정으로 도는 Flask 안에서의 동작은 배포 후 확인
