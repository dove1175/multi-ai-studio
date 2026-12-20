# multi-ai-studio

클라우드 엔지니어 취업 포트폴리오를 위한 멀티 AI 에이전트 플랫폼의 초기 구현입니다. 기본값은 외부 통신이나 API 키가 필요 없는 Mock AI이며, 설정을 바꾸면 Gemini와 Groq API를 에이전트별로 선택해 서로 다른 모델을 순서대로 실행할 수 있습니다. Provider와 대화 저장소를 인터페이스로 분리하고 PostgreSQL 영구 저장 및 FastAPI 백엔드를 구현했습니다. CLI와 API가 같은 대화 서비스를 재사용하며, React 프런트엔드에서 대화와 모델 협업을 실행할 수 있습니다.

## 현재 범위

- Python 3.12와 Conda 환경을 사용합니다.
- 기존 CLI와 FastAPI/Uvicorn 로컬 서버, Swagger 문서를 제공합니다.
- React + Vite + TypeScript UI로 대화방·이력·질문·에이전트별 모델 선택을 제공합니다.
- 기본 에이전트는 `planner`와 `reviewer`이며, 뒤에서 실행되는 에이전트는 앞선 응답을 문맥으로 받습니다.
- `STUDIO_STORAGE=memory|postgres`로 저장소를 선택하고, 저장된 대화 ID로 이어가거나 기록만 조회할 수 있습니다.
- Mock, 직접 연결 Gemini, Groq, 공식 ChatGPT 구독 OAuth와 가천대 Timely 학교 GPT·Claude·Gemini·Solar Provider를 제공합니다. 직접 연결 Gemini/Groq는 무료 등급 지원을 확인한 `gemini-3.1-flash-lite`와 `openai/gpt-oss-120b`만 허용하며, ChatGPT/Timely는 각 계정의 공식 모델 목록에서 직접 선택합니다.
- Planner와 Reviewer의 Provider를 각각 지정할 수 있으며, 응답마다 실제 Provider와 모델 정보를 출력·저장합니다.
- 조선 관직 10개의 Provider·모델·역할 프롬프트를 대화방별로 임명하고, 선택한 신하만 원하는 순서로 협업시킬 수 있습니다.
- HTTP 호출에는 `httpx`, 설정 파일 읽기에는 `python-dotenv`를 사용하며 테스트 도구는 기존 `unittest`를 유지합니다.
- Nginx 웹·FastAPI·PostgreSQL 16의 Docker Compose 3-Tier 환경과 대화 기록 영구 저장을 제공합니다. 호스트 개발의 기존 메모리 모드도 유지합니다.
- 근정전 내부를 모티브로 직접 그린 전체 화면 픽셀 궁궐, 어좌에 앉은 왕과 신하 10명, 선택형 관직 설정 및 별도 회의록 패널을 제공합니다. [화면 구성·검증 결과](docs/throne-room-ui.md), [도트 미술·애니메이션 구조](docs/pixel-art.md)를 참고하세요.
- 실제 회의 SSE 이벤트에 맞춘 걷기·문서 작성·보고·복귀 및 한도 초과 퇴청, 모션 감소 옵션을 제공합니다. [실행 상태와 검증 방법](docs/court-execution.md)을 참고하세요.
- 사관의 선택형 회의 요약·대화방별 실록과 대화 이름 변경·확인 후 삭제를 제공합니다. 자동 요약 기본값은 OFF입니다.
- Muse는 공식 연동 확인 전까지 구현하지 않습니다. AWS 배포, 유료 API, OpenClaw 및 Kubernetes 배포는 구현하지 않았습니다.

## CI (자동 배포 없음)

`.github/workflows/ci.yml`은 `main` push 및 Pull Request에서 다음 순서로 실행됩니다.

1. Python 3.12 의존성 설치·오프라인 회귀 테스트와 일회용 PostgreSQL 16 통합 테스트 / Node.js 24·`npm ci`·프런트엔드 테스트를 병렬 실행합니다.
2. **모든 테스트 성공 후** `npm run build`로 TypeScript 검사·Vite 빌드를 실행합니다.
3. Compose·모니터링 설정과 알림 규칙을 검증하고 백엔드·프런트엔드 Docker 이미지를 순서대로 빌드합니다. 격리된 Mock 스택에서 장애·복구 알림 전달도 검사하며 이미지 push·서버 배포는 하지 않습니다.

AI는 Mock 또는 가짜 HTTP 응답만 사용하며 실제 HTTP 전송을 차단합니다. DB는 작업 종료 시 폐기되는 서비스 컨테이너이며 운영 Compose·DB·볼륨을 사용하지 않습니다. 마이그레이션은 신규 초기화, v1/v2/v3 업그레이드, 데이터·설정 보존, 사용량 이관 및 재실행 멱등성을 검사합니다. DB 실행기 `python -m tests.run_ci_postgres`는 명시적인 `STUDIO_CI_POSTGRES_PORT`와 공개 테스트 계정만 사용하고, `.env`/`.env.db`가 있는 작업 폴더에서는 실행을 거부합니다.

GitHub에 변경 파일을 반영한 뒤 **Actions → CI**에서 확인하세요. Secrets·운영 API 키·클라우드 계정·레지스트리 로그인은 필요하지 않습니다. `contents: read`, checkout 인증정보 미보관, 외부 Action 커밋 SHA 고정, pip/npm·Docker 레이어 캐시, 중복 실행 취소·제한 시간을 적용합니다. 별도 유료 서비스는 생성하지 않지만 비공개 저장소는 GitHub Actions 무료 실행 시간·캐시 한도와 계정 예산을 확인하세요. 필요하면 `main` 보호 규칙에서 네 CI 작업을 필수 상태 검사로 지정하세요. 저장소 설정은 자동 변경하지 않습니다.

구현 기준: [GitHub PostgreSQL 서비스](https://docs.github.com/en/actions/tutorials/use-containerized-services/create-postgresql-service-containers), [setup-python 캐시](https://github.com/actions/setup-python#caching-packages-dependencies), [setup-node 캐시](https://github.com/actions/setup-node#caching-global-packages-data), [Docker 빌드 캐시](https://docs.docker.com/build/ci/github-actions/cache/).

## 선택형 모니터링

Prometheus·Grafana·Alertmanager와 API/Provider·Nginx·PostgreSQL·Linux 호스트/cgroup 수집기를 `compose.monitoring.yaml`로 추가할 수 있습니다. 기존 UI·DB/인증 볼륨은 유지하고, 지표에는 키·토큰·대화 내용·사용자 ID를 기록하지 않습니다. 자동 대시보드, 로컬 알림 수신함, 실행·보안 경계·Mock 장애/복구 테스트는 [모니터링 안내](monitoring/README.md)를 참고하세요. 기본 Compose 실행만으로는 모니터링 스택이 시작되지 않습니다.

## 조선 관직 기반 협업

왕은 **사용자이며 최종 의사결정자**입니다. 왕용 AI는 만들거나 호출하지 않습니다.

| 관직 ID | 관직 | 기본 역할 |
| --- | --- | --- |
| `yeonguijeong` | 영의정 | 총괄 기획 |
| `jwauijeong` | 좌의정 | 분석 및 검토 |
| `uuijeong` | 우의정 | 대안 제시 |
| `ijo` | 이조판서 | 인사 및 일정 관리 |
| `hojo` | 호조판서 | 경제 및 재무 분석 |
| `yejo` | 예조판서 | 교육 및 문서 작성 |
| `byeongjo` | 병조판서 | 보안 및 전략 |
| `hyeongjo` | 형조판서 | 규칙 및 리스크 검토 |
| `gongjo` | 공조판서 | 개발 및 인프라 구축 |
| `sagwan` | 사관 | 대화 기록 및 요약 |

### 화면에서 사용

1. 왼쪽 **새 대화**로 대화방을 만들거나 **대화방**에서 기존 기록을 선택합니다. 기본 화면은 근정전 조정이며 기본 임명은 모두 Mock(`mock-v1`), 기본 참여 순서는 영의정 → 좌의정입니다.
2. 궁궐의 신하를 클릭하면 해당 관직의 설정만 오른쪽에 열립니다. Provider·모델·역할 프롬프트를 임명합니다. 개인 계정과 학교 계정은 별도로 표시됩니다.
3. **이번 회의 참여**와 ↑/↓ 버튼으로 참여자·실행 순서를 정한 뒤 **임명 설정 저장**을 누릅니다. 최소 1명, 최대 10명이며 같은 관직을 중복 실행하지 않습니다. 저장 전에는 실행할 수 없습니다.
4. 패널을 닫고 하단 **왕의 명령**에 질문을 입력한 뒤 **회의 시작**을 누릅니다. 선택한 신하만 저장된 순서로 실행됩니다. 예상 생성 횟수는 하단에 표시되며 설정·계획 API는 기존과 동일합니다.
5. 답변은 왼쪽 **회의록**에서 Provider·모델·사용량·종료 사유와 함께 확인합니다. PostgreSQL 모드에서는 대화방과 임명·역할·순서가 재시작 후에도 복원됩니다. 메모리 모드는 서버 종료 시 사라집니다.

ChatGPT 연결은 **설정 → 계정 연결**에서 관리합니다. 기존 Planner/Reviewer 화면은 **설정 → 기존 2모델 협업 도구**에서 별도로 열 수 있습니다. 기본 궁궐에는 긴 설정 목록이나 중복 인물 카드를 표시하지 않습니다.

Mock·직접 Gemini·Groq는 기존 고정 모델만 사용합니다. ChatGPT는 기존 계정 연결·구독 설정과 공식 목록을 재사용합니다. Timely 4종은 관직별 **공식 모델 목록 조회**를 직접 눌러 선택합니다. 저장된 모델 ID는 원격 조회 없이 복원하고, 실제 실행 직전에 기존 Provider가 공식 목록으로 재검증합니다. Provider 선택·설정 저장·계획 확인만으로 원격 목록이나 AI 생성을 실행하지 않습니다. 모델 재조회는 같은 Provider를 쓰는 관직의 선택을 초기화합니다.

선택한 신하가 N명이면 생성 요청은 **정상 완료 기준 N회**, 재시도는 없습니다. Mock은 외부 HTTP 0회입니다. ChatGPT/Timely는 선택한 관직마다 생성 직전 목록 확인이 최소 1회 추가되며, Claude/Gemini 목록 페이지 수에 따라 더 늘어납니다. 인증 갱신·사용자의 수동 모델 조회는 회의 예상 HTTP 수에서 별도입니다. 이 수치는 금액·토큰·무료 사용을 보장하는 견적이 아닙니다.

각 신하는 자신의 역할 지침, 기존 최근 대화(`STUDIO_MAX_HISTORY_MESSAGES`, 기본 50개), 이번 질문과 **이번 회의에서 앞서 실행된 모든 답변**을 받습니다. 이번 회의의 선행 답변은 과거 기록 개수 제한으로 잘라내지 않습니다. 모든 신하가 성공해야 질문과 답변을 한 번에 저장하며, 실패하면 이후 신하는 실행하지 않습니다. 이미 소모한 외부 크레딧은 되돌릴 수 없습니다.

사관은 **이번 회의 참여** 또는 **회의 종료 시 자동 요약**을 선택하면 모든 신하의 보고 뒤에 **한 번만** 실행됩니다. 자동 요약 기본값은 OFF이며, 둘 다 선택해도 중복 호출하지 않습니다. 기존 Provider·모델 선택과 OAuth를 그대로 사용하며 사관 호출도 예상 횟수에 포함합니다. 궁궐의 이동·업무·보고·복귀는 기존 단일 POST SSE 실행 상태에 연결됩니다.

왼쪽 **실록**에서 선택한 대화방의 사관 요약, 각 신하의 의견, 미해결 쟁점, 후속 과제를 확인합니다. **왕의 최종 결정**은 AI가 추정하지 않고 사용자가 직접 입력·저장합니다. 사관 없는 회의는 기존 회의록에만 남습니다. 사관 응답이 JSON 형식이 아니거나 잘려도 원문을 보존하며 추가 보정 호출·재시도는 하지 않습니다.

대화 목록의 **⋯ → 이름 변경 / 삭제**로 관리합니다. 첫 질문을 공백 정리 후 최대 80자로 제목에 저장하며 별도 AI 호출은 없습니다. 수동 이름은 후속 회의에서 덮어쓰지 않습니다. 삭제 확인 전에는 삭제하지 않고, 확인하면 해당 대화의 메시지·관직 설정·실록을 하나의 트랜잭션으로 삭제합니다. 다른 대화방은 유지합니다. 이름·삭제 결과·실록은 PostgreSQL에서 재시작 후에도 유지되며 메모리 모드는 임시 저장입니다. [상세 동작·운영 적용·검증 결과](docs/annals.md)를 참고하세요.

### 관직 API

| 메서드와 경로 | 동작 |
| --- | --- |
| `GET /court/offices` | 왕과 관직 10개의 ID·명칭·역할 |
| `GET /conversations/{id}/court` | 임명·지침·참여 순서·설정 버전 조회 (미설정 대화는 Mock 기본값, 버전 0) |
| `PUT /conversations/{id}/court` | `appointments` 10개, `execution_order`, 현재 `version`, `auto_summary`(기본 false)로 전체 설정 저장 |
| `GET /conversations/{id}/court/plan` | AI 수·생성 호출·최소 목록/HTTP 호출 수, 설정 버전 조회. AI 호출 없음 |
| `POST /conversations/{id}/court/meetings` | `prompt`, `config_version`, 필요한 경우 `chatgpt_account_id`로 저장된 순서 실행 |

`appointments`의 항목은 `office_id`, `provider_id`, `model_name`, `system_prompt`입니다. `execution_order`에 나열한 신하를 순서대로 실행하되 사관은 항상 마지막입니다. `auto_summary=true`이면 사관을 실행 목록 마지막에 중복 없이 추가합니다. 설정 저장 시 예상 버전이 다르거나 실행 요청의 `config_version`이 오래되면 **409**, 알 수 없는 관직·Provider, 중복 참여/임명, 빈 지침·모델, 추가 필드는 **422**입니다. 자동 재시도하지 말고 설정을 다시 조회하세요. 회의 도중 설정을 바꾸더라도 이미 시작한 회의는 시작 시점의 불변 설정으로 진행합니다.

예를 들어 GET으로 받은 설정의 `execution_order`를 `["gongjo", "uuijeong", "jwauijeong"]`으로 수정해 PUT으로 저장한 뒤, 반환된 설정 버전을 사용합니다.

```json
{
  "prompt": "개발 계획을 세우고 대안을 제안한 뒤 검토해 줘",
  "config_version": 1
}
```

응답은 기존 `TurnResponse` 형태이며 각 답변에 `agent_id`(관직 ID), **당시 `office_name`**, 실제 `provider_id`·`model_name`을 저장합니다. 임명을 바꿔도 과거 출처는 변경하지 않습니다. 기존 Planner/Reviewer 메시지의 `office_name`은 `null`이며 임의의 관직으로 변환하지 않습니다. 기존 `/messages`, CLI 옵션·출력(기존 에이전트), 대화 ID와 데이터는 호환됩니다. 관직 실행은 신규 UI/API로 제공하며 CLI로 같은 기록을 조회하거나 기존 Planner/Reviewer 대화를 이어갈 수 있습니다.

### 데이터 보존형 마이그레이션과 안전한 검증

`002_court.sql`은 관직명 열과 관직 설정 테이블을, `003_annals.sql`은 대화 제목 열과 실록 테이블을 추가합니다. 대화·기존 메시지·볼륨을 삭제하거나 과거 발화자를 다시 매핑하지 않습니다. 초기화는 기존 advisory 트랜잭션 잠금 아래 v1 → v2 → v3를 멱등 적용하고, 설정 버전은 대화 메시지 버전과 별도로 관리합니다. **새 백엔드를 PostgreSQL에 연결해 시작하면 마이그레이션이 적용되므로, 운영 적용은 사용자가 백업·점검 후 별도로 진행해야 합니다.**

실제 환경 파일·운영 DB·AI에 접근하지 않는 회귀 검증:

```bash
python -m tests.run_offline
```

프런트엔드는 `frontend/`에서 `npm test`, `npm run build`로 검증합니다. `tests/test_court.py`는 10개 관직 전체 Mock 실행, 순서·문맥·역할 지침, 미선택 제외, 혼합 Provider 모의 응답, 호출 계획, 원자 실패, 복원·버전 충돌과 기존 API 호환성을 검증합니다. UI 테스트는 설정·참여자·순서·수동 모델 조회·계획·실행과 과거 관직 표시를 검증합니다.

`tests/test_court_postgres.py`는 **별도로 만든 일회용 PostgreSQL**의 임의 loopback 포트를 `STUDIO_COURT_TEST_PORT`로 지정할 때만 실행합니다. 공개된 테스트 전용 DB/사용자 `court_test`, 비밀번호 `court_test_only`를 사용합니다. `python -m tests.run_annals_postgres`로 실행하면 실제 환경 파일과 원격 AI HTTP 접근도 차단합니다. 운영 포트를 지정하지 마세요. v1/v2 보존·멱등 마이그레이션·설정/답변/실록/제목 복원·동시 저장·범위 삭제·오류 롤백을 검증합니다. 테스트 스키마는 일회용 컨테이너 제거 시 함께 사라집니다.

비밀 환경 파일을 읽거나 서비스를 재시작하지 않고 **이미지만** 재빌드:

```bash
docker build -f Dockerfile.backend -t multi-ai-studio-backend:local .
docker build -f frontend/Dockerfile -t multi-ai-studio-frontend:local frontend
```

위 빌드는 운영 컨테이너/DB를 재생성하지 않습니다. 기존 서비스에 새 버전을 적용하는 `compose up`은 이번 검증과 분리합니다.

## 가천대 Timely 학교 GPT — 공식 Responses API

기존 Provider 인터페이스와 Planner → Reviewer 실행·원자 저장 흐름에 Provider ID `timely`를 추가했습니다. Mock·Gemini·Groq·ChatGPT OAuth와 PostgreSQL·기존 대화 기록은 유지하며 기본값도 Mock입니다. 별도 OpenAI API 키나 ChatGPT OAuth 토큰을 Timely 인증에 사용하지 않습니다.

| 항목 | 설정/동작 |
| --- | --- |
| 공식 Base URL | `https://hello.timelyai.io/api/v2/chat/direct/openai/v1` (고정) |
| 인증 | 백엔드의 `TIMELY_API_KEY`, `Authorization: Bearer ...` |
| 모델 조회 | 사용자 클릭 시 백엔드 `GET /providers/timely/models` → 공식 `GET /models` |
| 생성 | 명시적으로 선택한 모델로 공식 `POST /responses` (Chat Completions 사용 안 함) |
| 모델 기본값 | 없음. 학교 키의 스페이스·그룹에서 허용한 목록만 사용 |
| CLI 설정 | `STUDIO_PROVIDER=timely`, `TIMELY_MODEL` 또는 `STUDIO_PLANNER_MODEL`/`STUDIO_REVIEWER_MODEL` |
| 제한 시간 | `TIMELY_TIMEOUT_SECONDS=120`, 유한한 양수(초), HTTP 네트워크 작업별 타임아웃 |

### 키 준비와 화면 사용

실제 `.env`·`.env.db`를 읽거나 수정하지 않고 새 키를 주입하려면 **사용자가 직접** 현재 PowerShell 세션에서 숨김 입력합니다. 실제 키를 명령행 리터럴·Git·브라우저에 넣지 마세요.

```powershell
$timelySecret = Read-Host "TIMELY_API_KEY" -AsSecureString
$env:TIMELY_API_KEY = [System.Net.NetworkCredential]::new("", $timelySecret).Password
Remove-Variable timelySecret
```

Compose는 `TIMELY_API_KEY`, `TIMELY_MODEL`, `TIMELY_TIMEOUT_SECONDS`를 **backend에만 런타임 환경 변수로 전달**합니다. frontend·postgres·빌드 인자·이미지에는 키를 전달하지 않습니다. 실행 중인 백엔드에 키를 반영하는 재생성은 사용자가 기존의 올바른 DB 설정으로 직접 진행해야 합니다. 키만 설정해도 실제 AI 호출이 발생하지는 않습니다.

1. Planner 또는 Reviewer의 Provider에서 **Timely · 가천대 학교 GPT**를 선택합니다.
2. **Timely 학교 모델 목록 조회**를 직접 누릅니다. 페이지 진입이나 Provider 선택만으로 조회하지 않습니다. 이 버튼은 원격 모델 조회이며 텍스트 생성을 실행하지 않습니다.
3. **Planner Timely 모델**·**Reviewer Timely 모델**에서 각각 목록의 ID를 직접 고릅니다. 두 에이전트에 서로 다른 학교 GPT 모델을 지정하거나 기존 Provider와 혼합할 수 있습니다.
4. 질문을 입력하고 **협업 실행**을 눌러야 생성합니다. 조회·선택만으로 생성하지 않습니다. 키 누락·목록 오류·빈 목록·미선택 상태에서는 Timely 생성을 진행할 수 없습니다.
5. 목록 재조회는 기존 선택을 초기화합니다. 생성 직전에도 서버가 같은 키의 공식 목록을 재확인하고, 허용되지 않은 ID는 생성 요청 없이 거부합니다. 각 Timely 에이전트 실행마다 목록 조회 1회와 생성 요청 최대 1회이며 실패한 요청은 재시도하지 않습니다.

`instructions`와 로컬 기록을 포함한 `input`, `store=false`, `stream=false`를 전송합니다. 다른 에이전트의 답변에는 에이전트·Provider·모델 출처를 붙여 사용자 문맥으로 전달하고, 자신의 이전 답변은 assistant 문맥으로 전달합니다. 내장 도구·background·priority/flex·다른 공급사·결제 fallback은 요청하지 않습니다. `status=completed`의 비어 있지 않은 텍스트만 성공 처리하고, 미완료·실패·거절·도구 응답·잘못된 JSON은 턴 전체를 저장하지 않습니다. 제공된 실제 모델명과 입력·출력·추론 토큰 사용량은 기존 메시지 메타데이터에 저장하며, 없는 사용량이나 출력 한도는 추정하지 않습니다. Gemini/Groq 출력 한도는 Timely에 적용하지 않습니다.

**Timely API는 학교 키에 연결된 스페이스 또는 유저 크레딧을 차감합니다. 무료·무제한 사용이나 학교 제공량만의 차감을 앱에서 보장할 수 없습니다.** 사용 전 학교 관리자에게 키의 권한·월 한도·크레딧 정책을 확인하세요. 앱은 크레딧 구매·충전·유료 결제 API를 구현하지 않으며, 한도 초과 시 자동 재시도·모델 전환·자동 이어 쓰기를 하지 않습니다. 앞선 에이전트가 이미 사용한 크레딧은 다음 에이전트 실패로 되돌려지지 않습니다.

인증/권한 실패(401·403)는 안전한 502, 호출 한도(429)는 429, 클라이언트 타임아웃 및 원격 408·504는 504, 연결 실패·기타 HTTP 오류(크레딧 부족 402 포함)·잘못되거나 미완료된 응답은 502로 변환합니다. 키 누락은 503입니다. 원격 오류 본문과 인증 헤더는 화면·로그에 출력하지 않습니다. 리다이렉트와 자동 재시도도 따르지 않습니다.

근거: Timely 공식 [OpenAI SDK/Responses](https://timely-hub.github.io/timely-manual/api/integrations/openai-sdk/), [계정별 모델 목록](https://timely-hub.github.io/timely-manual/api/getting-started/models/), [지원 범위](https://timely-hub.github.io/timely-manual/api/reference/support/), [요금·크레딧](https://timely-hub.github.io/timely-manual/api/reference/pricing/). 실제 학교 키·목록·생성 호출은 자동 검증하지 않았으며 테스트 모델 ID는 모두 모의 값입니다.

## 가천대 Timely 학교 Claude — 공식 Anthropic Messages API

Claude는 Provider ID **`timely_claude`**로 GPT(`timely`)와 구분합니다. **동일한 `TIMELY_API_KEY`**를 재사용하며 별도 `ANTHROPIC_API_KEY`·OpenAI 키·OAuth 연결은 필요하지 않습니다. GPT의 Responses API 구현과 기존 Provider·DB·OAuth는 그대로 유지합니다.

| 항목 | 설정/동작 |
| --- | --- |
| 공식 Base URL | `https://hello.timelyai.io/api/v2/chat/direct/anthropic` (끝에 `/v1` 없음) |
| 인증 | 백엔드의 `TIMELY_API_KEY` → `x-api-key`, `anthropic-version: 2023-06-01` |
| 모델 조회 | 백엔드 `GET /providers/timely_claude/models` → 공식 `GET /v1/models` |
| 생성 | 공식 `POST /v1/messages`, `system`, 전체 필요한 `messages`, `stream=false` |
| 모델 선택 | 기본값 없음. 공식 Claude 목록에서 직접 선택; 생성 직전 같은 키로 재검사 |
| 출력 한도 | 필수 `max_tokens` → `TIMELY_CLAUDE_MAX_TOKENS=2048`, 앱 허용 범위 정수 1~65,536 |
| CLI 설정 | `STUDIO_PROVIDER=timely_claude`, `TIMELY_CLAUDE_MODEL` 또는 에이전트별 모델 override |
| 제한 시간 | GPT와 공유하는 `TIMELY_TIMEOUT_SECONDS=120` |

1. Planner/Reviewer에서 **Timely · 가천대 학교 Claude**를 고릅니다.
2. **Timely Claude 학교 모델 목록 조회**를 직접 누르고, 각 에이전트의 **Timely Claude 모델**을 선택합니다. 자동 조회·자동 선택·자동 생성은 없습니다.
3. GPT와 Claude의 목록·조회 오류·선택은 분리됩니다. `GPT Planner + Claude Reviewer`, 반대 조합, 서로 다른 Claude 두 모델, 기존 Provider와의 혼합을 지원합니다. 새 대화의 기본값은 계속 Mock입니다.
4. 질문을 입력하고 **협업 실행**을 누릅니다. 실패·빈 목록·미선택 상태에서는 생성이 차단됩니다. Claude 목록 재조회는 Claude 선택만 초기화합니다.

모델 목록은 Anthropic `has_more`/`last_id`에 따라 페이지를 순차 조회합니다(최대 20페이지, 순환·비정상 페이지는 오류). 이는 실패 요청의 재시도가 아닙니다. 각 Claude 실행은 목록 조회 후 Messages 생성 **최대 1회**이며, 어떤 오류에도 재시도·다른 모델 전환·자동 이어 쓰기를 하지 않습니다.

이전 자신의 답변은 assistant, 다른 에이전트의 답변은 출처를 붙인 user 문맥으로 전달합니다. 연속된 같은 역할은 합치고, 잘린 기록 창이 자신의 답변부터 시작하면 첫 항목은 user 문맥으로 보냅니다. 현재 Planner 응답과 후속 질문까지 보존합니다. 텍스트 협업만 구현하며 도구·MCP·이미지·thinking·캐싱 설정은 요청하지 않습니다. 응답의 thinking/redacted_thinking은 본문이나 DB에 노출하지 않고 텍스트 블록만 사용합니다.

`end_turn`/`stop_sequence`의 텍스트는 정상 응답이며, `max_tokens`에 본문이 있으면 원본 종료 사유와 함께 저장하고 `is_truncated=true` 및 경고를 표시합니다. 빈 잘림 응답은 오류입니다. 거절·도구 사용·pause·잘못된 응답·다른 모델명은 턴 전체 미저장으로 처리합니다. 원본 `input_tokens`→`prompt_tokens`, `output_tokens`→`completion_tokens`를 저장하고 캐시 토큰을 임의 합산하지 않습니다. Anthropic의 `output_tokens`에는 thinking 사용량이 포함될 수 있으며 별도 추론 토큰 카운터를 가정하지 않아 `reasoning_tokens`는 `null`입니다. 없는 사용량도 `null`로 둡니다. 이 수치는 과금액 추정이 아닙니다.

**학교 크레딧 차감 및 무료·무제한을 보장하지 않는 주의사항은 GPT와 동일합니다.** 401/403·429·타임아웃·기타 응답 오류는 위 GPT와 같은 안전한 오류 정책을 사용합니다. Claude용 모델·한도 설정도 Compose의 backend 런타임에만 추가하고 키는 frontend·postgres·빌드에 전달하지 않습니다. 실제 환경 파일이나 DB 볼륨을 변경하지 않습니다.

근거: Timely 공식 [Anthropic SDK](https://timely-hub.github.io/timely-manual/api/integrations/anthropic-sdk/), Anthropic 공식 [모델 조회](https://platform.claude.com/docs/en/api/models/list)·[Messages](https://platform.claude.com/docs/en/api/messages/create). 실제 학교 Claude 모델 접근·생성은 자동 테스트하지 않았습니다.

## 가천대 Timely 학교 Gemini·Solar

학교 Gemini(`timely_gemini`)와 Solar(`timely_solar`)도 **기존 `TIMELY_API_KEY` 하나**를 재사용합니다. 직접 연결 Gemini(`gemini`, `GEMINI_API_KEY`)와는 별도 Provider이며 기존 무료 등급 제한을 바꾸지 않습니다. 별도 Google/Upstage 키나 OAuth 로그인을 요구하지 않습니다.

| 항목 | 학교 Gemini | 학교 Solar(Upstage) |
| --- | --- | --- |
| 고정 Base URL | `https://hello.timelyai.io/api/v2/chat/direct/google` | `https://hello.timelyai.io/api/v2/chat/direct/upstage/v1` |
| 인증 | `x-goog-api-key: TIMELY_API_KEY` | `Authorization: Bearer TIMELY_API_KEY` |
| 로컬 모델 조회 | `GET /providers/timely_gemini/models` | `GET /providers/timely_solar/models` |
| 원격 모델 조회 | `GET /v1beta/models` | `GET /models` |
| 원격 생성 | `POST /v1beta/models/{id}:generateContent` | `POST /chat/completions` |
| 기본 모델 설정 | `TIMELY_GEMINI_MODEL` (기본값 없음) | `TIMELY_SOLAR_MODEL` (기본값 없음) |
| 출력 예산 설정 | `TIMELY_GEMINI_MAX_OUTPUT_TOKENS=2048` | `TIMELY_SOLAR_MAX_TOKENS=2048` |

두 Provider 모두 `TIMELY_TIMEOUT_SECONDS=120`을 공유하고, 출력 예산의 **앱 검증 범위는 정수 1~65,536**입니다. 실제 모델별 최대 예산·권한·크레딧은 서버 정책이 결정합니다. 기존 `GEMINI_MAX_OUTPUT_TOKENS`·Groq·Claude 예산을 대신 사용하지 않습니다. 학교 Timely는 `school_quota`로 분류하며 **무료·무제한을 보장하지 않습니다. 스페이스·유저 크레딧이 차감될 수 있습니다.**

### 기존 화면에서 선택

1. Planner와 Reviewer의 기존 선택 상자에서 **Timely · 가천대 학교 Gemini** 또는 **Timely · 가천대 학교 Solar**를 고릅니다. 디자인·배치·CSS는 변경하지 않습니다.
2. 해당 **Timely Gemini/Solar 학교 모델 목록 조회** 버튼을 직접 누릅니다. 페이지 진입·Provider 선택만으로 원격 조회나 생성은 하지 않습니다.
3. 각 에이전트의 **Timely Gemini/Solar 모델**에서 ID를 직접 선택합니다. Gemini+Solar, 반대 순서, 같은 Provider의 서로 다른 모델, 기존 GPT·Claude·Mock 등과의 혼합을 지원합니다.
4. **협업 실행**으로 생성합니다. 목록 미조회·빈 목록·미선택이면 실행을 막고, 재조회는 해당 Provider의 두 모델 선택만 초기화합니다. 다른 Provider의 목록과 선택은 유지됩니다.

Gemini 네이티브 모델 이름 `models/<id>`는 화면과 요청에서 `<id>`로 정규화합니다. `supportedGenerationMethods`가 있으면 `generateContent` 지원 모델만 표시하며, `nextPageToken`을 따라 최대 20페이지를 순차 조회합니다. 순환·비정상 목록·페이지 한도 초과는 오류이며 실패 요청을 재시도하지 않습니다. 생성 직전에 같은 키의 해당 공식 목록으로 선택 ID를 재확인합니다. Solar도 목록 밖 ID는 생성하지 않습니다. 어느 Provider에도 하드코딩한 학교 모델 목록이나 자동 모델 선택은 없습니다.

Gemini는 `systemInstruction`·`contents`·`generationConfig.maxOutputTokens`, Solar는 `system` 메시지를 포함한 `messages`·`max_tokens`·`stream=false`를 사용합니다. 최근 대화, 자신의 이전 답변, 출처가 있는 다른 에이전트 답변 및 이번 Planner 응답을 전달합니다. 도구·이미지·파일·외부 검색·추론 설정은 요청하지 않는 텍스트 협업입니다. 원격 thinking/추론 본문·서명은 표시하거나 저장하지 않습니다.

Gemini의 `promptTokenCount`/`candidatesTokenCount`/`thoughtsTokenCount`를 기존 입력/출력/추론 토큰 필드에 저장합니다. Solar는 `prompt_tokens`/`completion_tokens`, 제공된 경우 `completion_tokens_details.reasoning_tokens`를 저장합니다. 미제공 카운터는 `null`이며 총량·캐시 토큰·과금액을 추정하지 않습니다. 검증된 실제 반환 모델명(Gemini는 동일 ID 또는 버전 접미사, Solar는 동일 ID 또는 공식 문서로 확인한 명시적 별칭), 종료 사유와 요청 예산을 보존합니다. `MAX_TOKENS`(Gemini)·`length`(Solar)에 본문이 있으면 기존 잘림 경고로 저장하며 빈 잘림은 오류입니다. 거절·안전 차단·도구 응답·잘못된 JSON·다른 모델은 턴 전체 미저장으로 처리합니다.

키 누락 503, 인증/권한 401·403→502, 한도 429→429, 타임아웃/408·504→504, 그 외 HTTP/연결/응답 오류→502의 기존 안전한 Timely 오류 정책을 유지합니다. 원격 오류 본문·인증 헤더는 노출하지 않습니다. 자동 재시도·이어 쓰기·Provider/모델 fallback은 없으며 앞선 에이전트가 이미 쓴 원격 크레딧은 실패 시에도 되돌릴 수 없습니다.

공식 근거: Timely [Gemini SDK](https://timely-hub.github.io/timely-manual/api/integrations/gemini-sdk/)·[Solar](https://timely-hub.github.io/timely-manual/api/integrations/solar/)·[키별 모델 목록](https://timely-hub.github.io/timely-manual/api/getting-started/models/). 실제 학교 키·모델 조회·생성은 자동 검증하지 않았습니다.

### Gemini·Solar 목록은 200인데 협업이 502인 경우

목록 조회와 생성은 별도 요청입니다. 목록이 200이어도 생성 HTTP 오류 또는 생성 응답 검증 실패가 있을 수 있습니다. 두 Provider는 실패할 때만 backend에 **`timely_provider_failure` JSON 로그 한 건**을 남깁니다. 기존 ChatGPT의 실패 로그처럼 응답 본문 대신 제한된 구조 정보만 기록하며 UI/API 오류 응답은 바꾸지 않습니다.

- `provider_id`, `model`: 실패한 Provider와 요청 모델. Gemini는 해당 가족의 제한된 ID 형식, Solar 생성은 문서 기반 모델명 로그 허용 목록을 적용합니다. 키가 포함되거나 허용 범위 밖이면 `redacted`, 미선택은 `missing`입니다.
- `operation`: `model_catalog`(생성 전 권한 재조회 포함) 또는 `generation`.
- `http_status`: 앱의 오류 상태. `upstream_http_status`: 실제 원격 응답 상태이며 응답 전 실패는 `null`입니다. **앱 502와 원격 200을 구분합니다.**
- `response_format`, `response_shape`: 허용된 MIME 유형 및 `candidates`/`choices`/`error`/`non_json` 등 고정된 분류. 원문·임의 필드 이름을 출력하지 않습니다.
- `stage`, `reason`: 모델 선택, 전송, HTTP, JSON, 모델명, 종료 사유, 본문, 사용량 검증 중 실패한 지점.
- `upstream_error_code`, `param`: 원격 오류에 있는 경우에도 미리 허용한 코드·파라미터 이름만 기록합니다.

| `stage` | 확인할 사항 |
| --- | --- |
| `transport` | 타임아웃/연결 오류. 원격 상태는 `null` |
| `http_response` | 원격 400/401/403/429/5xx 등. 제한된 오류 코드·파라미터 이름 확인 |
| `response_json` | HTML/SSE/배열/잘못된 JSON 또는 200의 오류 envelope |
| `response_model` | 모델 필드 누락·형식 오류·불일치. Solar는 아래 세부 사유와 공식 별칭 목록으로 구분 |
| `response_finish` | 지원하지 않는 종료 사유/안전 차단/도구 종료 또는 필드 누락 |
| `response_content` | 비텍스트/거절/도구/빈 응답. `empty_output_at_limit`는 빈 토큰 한도 종료 |
| `response_usage` | 사용량 객체·카운터 형식 검증 실패 |

**API 키·인증 토큰·토큰 사용량·대화/응답/추론 본문·헤더 원문·예외 원문은 로그에 기록하지 않습니다.** 로그 상태는 호출별로 분리하고 목록 재조회 실패도 중복 기록하지 않습니다. 다른 Provider의 HTTP·로그 정책은 그대로입니다.

Timely 공식 요청 규격과 현재 구현의 URL·인증·본문은 일치합니다. Google의 [`modelVersion` 명세](https://ai.google.dev/api/generate-content#GenerateContentResponse)는 실제 사용 버전이라고 설명하지만 요청 별칭과의 문자열 접두 관계를 보장하지는 않습니다. 이 검증이 실제 실패 지점인지는 로그가 필요하며, 확인 전에는 기존 모델 검사나 종료/본문 검증을 추측으로 완화하지 않습니다. 실제 API를 호출하지 않은 모의 검증만으로 운영 장애 해결을 단정하지 않습니다.

#### Solar `response_model` 진단과 공식 별칭

기존 Solar 검사는 모델명 누락을 요청 모델로 대체하고, 다른 모델명도 `요청 ID + "-"` 접두사만 있으면 허용했습니다. 이제 누락을 성공으로 추정하지 않으며 다음 사유를 구분합니다.

| `reason` | 의미 |
| --- | --- |
| `model_missing` | 응답에 `model` 필드 없음 |
| `model_invalid_type` | `null`·숫자·객체 등 문자열이 아닌 값 |
| `model_invalid_format` | 빈 문자열, 공백/개행, 경로 문자, 비허용 문자 또는 200자 초과 |
| `model_mismatch` | ID 형식은 유효하지만 요청 ID와 다르고 공식 별칭 관계도 확인되지 않음 |

Solar 생성 실패 로그는 `requested_model`(요청 ID), `returned_model`(반환 ID), `returned_model_state`(`not_received`/`missing`/`invalid`/`valid`), `model_match`(`not_checked`/`exact`/`documented_alias`/`mismatch`)를 포함합니다. 기존 `model` 필드는 요청 ID로 유지합니다. `valid`는 **문자열 형식만 유효**하다는 뜻이며 모델 일치 여부는 `model_match`로 확인합니다. 반환 필드가 없거나 형식이 잘못되면 `returned_model`은 `null`입니다. 형식이 유효해도 문서 기반 로그 허용 목록 밖이거나 키가 포함되면 `redacted`로 기록하고 원문은 남기지 않습니다. 뒤 단계에서 실패해도 검증한 두 모델 구분을 유지합니다.

2026-12-20 확인한 Upstage [Chat 명세·별칭 표](https://console.upstage.ai/docs/capabilities/generate/chat), [Mini 4 전환 안내](https://console.upstage.ai/docs/models/solar-mini-4), [Mini 4.5 버전](https://console.upstage.ai/docs/models/solar-mini-4-5)에 근거해 방향과 반환 ID를 코드에 명시합니다.

- `solar-mini4`·`solar-mini-4`·`solar-mini-4-5-preview` → `solar-mini-4-5` 또는 `solar-mini-4-5-261203` (2026-12-03 전환). `solar-mini-4-5` → `solar-mini-4-5-261203`.
- `solar-pro4`·`solar-pro-4` 및 `260806` 스냅샷의 문서화된 이전/현재 이름 관계, 두 별칭의 해당 스냅샷 연결.
- `solar-pro-4-contributor` → `solar-pro-4-260806-contributor`. 일반 Pro와 contributor 간 전환은 허용하지 않습니다.

임의 버전 접미사·하이픈 제거 추론·스냅샷에서 별칭으로의 역방향 확장은 허용하지 않습니다. 학교 모델 목록에 있는 **요청 ID**만 사용하며 반환 ID로 요청을 바꾸거나 재시도하지 않습니다. 검증된 실제 반환 ID는 기존 `model_name`에 보존합니다. 별칭으로 성공한 경우에만 `timely_solar_model_resolved` INFO 이벤트에 두 모델 ID를 안전하게 기록합니다(로그 레벨이 INFO를 허용할 때 표시). 모델이 정확히 일치하면 추가 성공 로그는 없습니다.

운영 로그의 `model_mismatch_or_invalid`는 기존 검사가 반환 모델 단계에서 실패했다는 사실만 입증합니다. `solar-mini4`의 공식 별칭 전환은 확인했지만, 당시 실제 반환 ID가 없으므로 해당 운영 장애의 구체적인 반환값이나 해결 여부는 아직 확정하지 않습니다. Gemini와 다른 Provider의 검증·요청 로직은 변경하지 않습니다.

## ChatGPT 구독 계정 연결 — 공식 OAuth

공식 [오픈소스·로컬 앱 문서](https://developers.openai.com/siwc/token-sharing-open-source)에 따라 Sign in with ChatGPT를 구현했습니다. 첫 등록은 `dynamic_agent_client`를 사용하고 콜백으로 받은 실제 client ID를 재사용합니다. 별도 OpenAI API 키·client secret·파트너 API 키는 사용하지 않습니다. 원격 상용 서비스의 별도 가입 방식과는 범위가 다릅니다. 실제 계정·워크스페이스·지역에서의 이용 가능 여부와 모델은 OpenAI가 결정합니다.

**구독 한도 이후의 크레딧 사용 여부는 ChatGPT 설정에서 사용자가 직접 관리해야 합니다.** 이 앱은 그 설정을 공식 API로 조회·변경하지 않으며, 확인 체크만으로 OpenAI 측 설정 변경을 검증했다고 주장하지 않습니다. 계정 설정에서 이 앱의 크레딧 사용을 끈 뒤에만 앱의 구독 이용 확인을 완료하세요. 이 앱에는 크레딧 구매·추가 결제·자동 충전·API 키 결제 경로와 유료 fallback이 없습니다. Plus의 이용 한도는 다른 앱과 공유되며 앱 전용 추가 할당량을 만들지 않습니다. [공식 계정·사용량 설명](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions)

### 사용자가 직접 로그인하는 순서

```bash
cd /c/Users/KSG/Desktop/portfolio-project/multi-ai-studio
docker compose --env-file .env --env-file .env.db up -d --build --wait
```

1. [127.0.0.1:18080](http://127.0.0.1:18080)에서 **ChatGPT 계정 → Continue with ChatGPT**를 누릅니다. 인증은 `localhost` 대신 `127.0.0.1` 주소에서 시작합니다.
2. 새로 열린 OpenAI 공식 로그인 화면에서 **사용자가 직접** 로그인·워크스페이스 선택·구독 이용 동의를 진행합니다. 팝업이 차단됐으면 앱의 **공식 로그인 화면 열기** 링크를 직접 누릅니다. 앱은 비밀번호 입력·브라우저 자동화·ChatGPT 세션 쿠키 추출을 하지 않습니다.
3. `http://127.0.0.1:18080/auth/callback`으로 돌아온 후 결과 창을 닫습니다. 원래 창에서 연결 상태가 갱신되며 필요하면 **계정 상태 새로고침**을 누릅니다.
4. 처음 연결할 때 나오는 구독 이용 안내를 확인합니다. [ChatGPT 사용량 설정](https://chatgpt.com/settings/usage)에서 해당 앱의 크레딧 사용을 끄고, 앱의 확인 체크와 **구독 이용 설정 확인**을 직접 완료합니다. 확인 전에는 생성 요청을 차단합니다.
5. Planner 또는 Reviewer에서 **ChatGPT · 구독 계정**을 선택하고, 해당 에이전트의 **공식 모델 목록**에서 모델을 직접 고릅니다. 모델이나 계정 선택만으로 AI를 실행하지 않습니다. 모델 이름을 고정하거나 목록에 없는 모델로 바꾸지 않습니다.
6. **협업 실행**을 누르면 선택한 ChatGPT 모델을 사용합니다. 다른 에이전트는 기존 Mock·Gemini·GPT-OSS로 유지할 수 있고 두 ChatGPT 에이전트에 서로 다른 모델도 지정할 수 있습니다.
7. **계정 연결 해제**는 공식 revocation endpoint로 갱신 세션 폐기를 시도한 뒤 로컬 토큰을 지웁니다. 원격 폐기를 확인하지 못한 경우 화면 안내에 따라 ChatGPT 설정에서도 앱 연결을 해제하세요. 등록 client ID·불투명 계정 식별자·host ID와 기존 대화 기록은 유지합니다.

로그인이 유효해도 `chatgpt.tokens.use.direct` 권한이 없으면 구독 생성은 막고 **구독 이용 권한 다시 요청**으로 명시적인 재동의를 진행합니다. 저장된 계정·워크스페이스 등록은 각각 분리하며, 검증이 끝나기 전에는 활성 계정을 바꾸지 않습니다. 화면에는 실명·이메일 대신 등록 순서에 따른 계정 라벨을 표시합니다. 다른 브라우저에서 저장된 계정을 사용하려면 그 브라우저에서도 OAuth 인증을 진행해야 합니다.

### 모델 조회·추론·한도 처리

같은 계정의 OAuth access token으로 공식 `GET https://api.openai.com/v1/models`를 호출하고 `models` 중 `visibility=list`만 서버 순서대로 표시합니다. 화면에는 `display_name`, 요청에는 `slug`를 사용합니다. 계정 변경 시 이전 모델 선택을 초기화합니다. 실제 모델 목록은 로그인 전에는 조회할 수 없으며 테스트에 쓰인 `test-plan-*`는 모의 모델입니다. [공식 모델·추론 규격](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference)

생성은 OAuth Bearer token으로 공식 `POST /v1/responses`만 사용하며 `store=false`, `stream=true`, 전체 필요한 문맥의 `input` 배열과 `instructions`를 보냅니다. SSE의 `response.completed`를 받은 경우에만 성공으로 처리해 기존 서비스가 턴 전체를 원자 저장합니다. 늦게 도착한 `response.failed`, `response.incomplete`, 끊긴 스트림은 부분 본문을 저장하거나 자동 이어 쓰지 않습니다. 공개된 지원 경로만 사용하며 ChatGPT 웹의 비공식 backend API에는 연결하지 않습니다.

현재 프리뷰는 `max_output_tokens`, `temperature`, `previous_response_id` 등 여러 필드를 지원하지 않으므로 보내지 않습니다. ChatGPT에는 기존 Gemini/Groq의 출력 한도 환경 변수를 적용하지 않으며 한도 메타데이터는 미제공으로 표시합니다. 원격 대화 저장을 사용하지 않고 이 앱의 PostgreSQL/메모리 기록을 문맥으로 전달합니다. 원래 ChatGPT 웹 대화 기록을 가져오는 권한은 없습니다. [공식 프리뷰 제한](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations)

한도 오류 `subscription_sharing_usage_limit_exceeded`는 새 생성을 중지하고 ChatGPT 사용량 설정으로 안내합니다. 사용자가 확인 후 **한도 확인 후 요청 다시 허용**을 눌러야 해제됩니다. 초기 HTTP 실패와 스트리밍 중 실패의 안전한 코드·HTTP 상태·request ID·응답 형태를 구분하고 원문 오류·토큰은 노출하지 않습니다. 잠정 장애로 토큰을 삭제하지 않으며, 갱신 토큰이 폐기된 것이 확인된 경우에만 재로그인을 요청합니다. 자동 AI 재호출·OAuth 재로그인 반복·모델/결제 경로 전환은 없습니다. [공식 오류·복구 문서](https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery)

### 인증 저장과 로컬 개발

- Windows 로컬 API/CLI: `%LOCALAPPDATA%/multi-ai-studio/chatgpt-auth/credentials.bin`. 현재 Windows 사용자에 묶인 DPAPI로 암호화합니다.
- Docker/Linux: `/var/lib/multi-ai-studio/chatgpt-auth/credentials.bin`. 디렉터리 0700·파일 0600과 비루트 소유권으로 보호하며, **별도의 파일 암호화는 하지 않습니다**. Docker 호스트 관리자·볼륨 접근 권한자는 읽을 수 있는 로컬 런타임 저장소입니다.
- Compose의 `multi-ai-studio_chatgpt_auth` Named Volume은 backend에만 연결합니다. frontend·PostgreSQL·이미지·Git에는 토큰을 넣지 않습니다. 기존 `multi-ai-studio_postgres_data` 볼륨과 DB 스키마는 그대로 유지합니다.
- 파일은 원자 교체하고 파일 잠금으로 같은 세션의 회전 refresh token 갱신을 직렬화합니다. 연결 해제 후에도 stable host ID와 검증된 계정/client 매핑은 재사용합니다.
- 브라우저에는 OpenAI access/refresh/ID token을 전달하지 않습니다. 앱 자체의 HttpOnly 쿠키는 로그인 시도·해당 계정에 대한 앱 세션용이며 ChatGPT 웹의 세션 쿠키가 아닙니다. 쿠키 없이 해당 계정의 모델·생성·연결 해제 API를 사용할 수 없습니다.
- 콜백 query에는 일시적인 OAuth code/state가 있으므로 Nginx·Uvicorn 로그에서 제외하고, 완료 후 민감한 query가 없는 결과 경로로 이동합니다. 토큰을 로그·URL·브라우저 저장소에 넣지 않습니다.
- 기존 `.env`, `.env.db`는 수정하지 않습니다. 인증 디렉터리는 프로젝트 밖에 두어야 하며 `.env.example`의 ChatGPT 항목은 비밀 토큰을 받지 않는 런타임 설정뿐입니다.

Conda 로컬 개발에서도 기존 API/Vite 실행 방법을 유지합니다. 기본 callback은 `http://127.0.0.1:8000/auth/callback`입니다. 로컬 API 포트를 바꾸면 기본 callback도 해당 포트를 사용하며 필요 시 현재 셸의 `CHATGPT_REDIRECT_URI`로 정확한 127.0.0.1 callback을 지정합니다. Docker는 웹 포트에 맞춘 값을 별도로 설정합니다. 로컬 런타임과 Docker는 서로 다른 host ID·저장소를 사용하므로 각각 사용자 로그인이 필요합니다. 인증 시도는 단일 API worker 메모리에 10분간 유지하며 서버 재시작 중이던 로그인은 다시 시작해야 합니다.

일반 CLI에서 사용하려면 같은 로컬 런타임의 웹 로그인·구독 설정 확인을 먼저 완료하고, 공식 목록의 slug를 `CHATGPT_MODEL` 또는 `STUDIO_PLANNER_MODEL`/`STUDIO_REVIEWER_MODEL`에 지정합니다. `STUDIO_PROVIDER=chatgpt`도 지원하지만 기본값은 계속 Mock이며 모델을 자동 선택하지 않습니다. 토큰을 환경 변수나 명령행으로 복사하지 마세요.

인증 구현은 [등록·로그인](https://developers.openai.com/siwc/token-sharing-open-source/sign-in), [계정·세션](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions), [토큰 참조](https://developers.openai.com/siwc/token-sharing-open-source/token-reference), [UI 지침](https://developers.openai.com/siwc/ui-ux-guidelines)에 근거합니다. 실제 사용자 로그인과 실제 구독 추론은 이번 자동 검증에서 수행하지 않으며 계정별 지원 여부의 마지막 확인은 사용자가 직접 진행합니다.

## Docker Compose 전체 실행 — Git Bash

Docker Desktop의 Linux 엔진이 켜져 있고 기존 `.env`, `.env.db`가 준비되어 있다면, 프로젝트 루트에서 **아래 Compose 명령 하나**로 세 서비스를 빌드·실행합니다. 호스트에 Python/Conda나 Node를 별도로 실행할 필요는 없습니다.

```bash
cd /c/Users/KSG/Desktop/portfolio-project/multi-ai-studio
docker compose --env-file .env --env-file .env.db up -d --build --wait
```

- 웹 화면: [http://127.0.0.1:18080](http://127.0.0.1:18080)
- API·DB 상태: [http://127.0.0.1:18080/api/health](http://127.0.0.1:18080/api/health)
- Swagger: [http://127.0.0.1:18080/api/docs](http://127.0.0.1:18080/api/docs)

Compose의 백엔드 기본 Provider와 UI의 두 모델 선택은 Mock입니다. 페이지에서 새 대화방을 만들고 질문을 전송하면 외부 AI API 없이 Planner → Reviewer → PostgreSQL 저장 흐름을 확인할 수 있습니다. 기존 Gemini·Groq Provider도 유지하며, 사용자가 실제 모델을 선택해 전송할 때만 백엔드의 키를 사용합니다. 유료 전환·질문 자동 재시도·자동 이어 쓰기는 없습니다.

### 서비스와 네트워크

| 계층 | 이미지/동작 | 접속 |
| --- | --- | --- |
| 웹 | Node 24에서 React를 빌드한 뒤 Nginx 공식 stable-alpine에 정적 결과만 복사 | 호스트 `127.0.0.1:18080` → 컨테이너 `frontend:8080` |
| API | 공식 Python 3.12 이미지, 비루트 FastAPI/Uvicorn | `backend:8000`, 호스트 포트 공개 없음 |
| DB | 공식 `postgres:16`, 기존 영구 저장소 | `postgres:5432`; 기존 로컬 개발용 `127.0.0.1:5432` 유지 |

`web` bridge 네트워크에는 frontend/backend, `data` bridge 네트워크에는 backend/postgres만 연결됩니다. 서비스 간에는 Docker DNS 이름을 사용하며 호스트의 localhost를 경유하지 않습니다. 두 네트워크는 서비스 경계를 나누는 Docker bridge이며 인터넷 송신을 차단하는 `internal: true` 네트워크는 아닙니다. 무료 AI API로의 송신은 백엔드가 담당합니다. 모든 호스트 포트는 127.0.0.1에만 바인딩합니다.

PostgreSQL Healthcheck 통과 → backend Healthcheck 통과 → frontend 시작 순서로 준비합니다. backend의 `/health`는 DB 연결을 검사하며, frontend의 Healthcheck는 Nginx `/healthz`와 프록시 `/api/health`를 함께 확인합니다. `--wait`는 세 서비스가 모두 healthy가 될 때까지 기다립니다. 시작 의존성은 실행 중 DB 장애를 복구하는 기능이 아니며, unhealthy 상태 자체가 컨테이너 자동 재시작을 뜻하지는 않습니다.

Nginx는 `/api/`를 제거해 FastAPI로 전달하고 나머지는 React 정적 파일/SPA 경로로 처리합니다. Host의 포트와 Origin을 보존하고 전달 신원 헤더는 제거합니다. 컨테이너 전용 Python 진입점만 Docker DNS의 `frontend`와 일치하는 실제 peer를 허용하며, 기존 로컬 Host/동일 출처 검사와 `proxy_headers=False`는 유지합니다. Uvicorn의 `root_path=/api`로 Swagger 요청 경로도 맞춥니다. Nginx는 Docker DNS로 backend 주소 변경을 갱신하지만 실패한 API 요청을 자동 재전송하지 않습니다.

### 환경 파일·이미지·기존 데이터

Compose의 두 `--env-file`은 호스트에서 변수 치환에만 사용합니다. 뒤의 `.env.db`가 앞 파일의 동명 값을 덮으며 운영체제 환경 변수가 우선합니다. 서비스에는 명시한 변수만 전달합니다.

- frontend: API 키·DB 설정을 전달하지 않습니다.
- backend: AI 설정과 키, DB 접속 정보를 실행 시 환경 변수로 전달합니다.
- postgres: DB 이름·사용자·비밀번호 세 항목만 전달합니다.

비밀값은 Dockerfile ARG/ENV나 이미지 빌드 인자로 넣지 않습니다. 루트와 frontend의 `.dockerignore`에서 `.env`, `.env.db`, 하위 환경 파일과 개발 생성물을 제외하고, Dockerfile은 필요한 파일만 명시적으로 복사합니다. 프런트엔드 최종 이미지에는 Node/node_modules/원본 소스가 없으며 빌드 결과와 Nginx 설정만 추가합니다. frontend/backend는 비루트 사용자, 읽기 전용 루트 파일시스템과 임시 `/tmp`로 실행합니다. 환경 파일은 수정하지 않습니다.

기존 `multi-ai-studio_postgres_data` Named Volume 이름과 마운트 경로를 고정했습니다. 기존 DB 컨테이너가 재생성돼도 같은 볼륨을 사용하고 스키마 초기화는 기존의 추가 방식만 수행합니다. 데이터 유지에는 `down -v`, `docker volume rm`, 볼륨 정리 명령을 사용하지 마세요.

`STUDIO_WEB_PORT` 기본값은 18080입니다. 현재 Windows에서는 8080/8081 바인딩이 거부되어 사용 가능한 18080으로 검증했습니다. 포트가 사용 중이면 기존 파일 변경 없이 현재 Git Bash에서 `export STUDIO_WEB_PORT=18081`처럼 지정하고 같은 Compose 명령을 실행합니다. 컨테이너 내부 API/DB 포트는 8000/5432로 고정되며 호스트 개발의 `STUDIO_API_PORT` 설정과 독립적입니다.

### 상태 확인·중지·재실행

```bash
# 비밀값이 포함된 전체 config/inspect 출력 대신 아래 명령 사용
docker compose --env-file .env --env-file .env.db config --quiet
docker compose --env-file .env --env-file .env.db ps

# 데이터와 컨테이너를 유지한 채 중지
docker compose --env-file .env --env-file .env.db stop

# 기존 볼륨으로 전체 서비스 재실행
docker compose --env-file .env --env-file .env.db up -d --wait

# 컨테이너·네트워크만 제거, Named Volume은 유지
docker compose --env-file .env --env-file .env.db down
```

기존 Conda CLI·로컬 FastAPI·Vite 실행은 아래 절의 명령을 그대로 사용합니다. 로컬 API는 127.0.0.1:8000, Vite는 127.0.0.1:5173이며 Compose 웹 포트와 충돌하지 않습니다. DB만 필요하면 기존 `docker compose --env-file .env.db up -d --wait postgres`를 사용해도 됩니다.

### Mock 전체 통합 테스트

세 서비스가 healthy인 상태에서 호스트의 Python 3.12 Conda 환경으로 실행합니다.

```bash
conda activate multi-ai-studio
STUDIO_RUN_POSTGRES_TESTS=1 STUDIO_RUN_COMPOSE_TESTS=1 python -m unittest discover -s tests -v

cd frontend
npm test
npm run build
```

Compose 통합 테스트는 기본 비활성화이며 활성화하면 Nginx의 정적 파일·API 프록시·Swagger·출처/Host 차단·검증 오류와 Mock 두 턴의 실제 PostgreSQL 저장·조회·문맥 이어가기를 확인합니다. Mock 요청의 Provider를 명시하며 실제 AI API는 호출하지 않습니다. 생성한 확인용 대화는 DB에 남기고 기존 데이터는 삭제하지 않습니다. 일반 PostgreSQL 통합 테스트는 기존처럼 자신이 생성한 임시 스키마만 정리합니다.

구성 근거: Docker 공식 [멀티스테이지 빌드](https://docs.docker.com/build/building/multi-stage/), [네트워크](https://docs.docker.com/compose/how-tos/networking/), [Healthcheck 시작 순서](https://docs.docker.com/compose/how-tos/startup-order/), Nginx 공식 [proxy_pass](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_pass), FastAPI 공식 [프록시 경로](https://fastapi.tiangolo.com/advanced/behind-a-proxy/).

## 실행 환경 준비

프로젝트 루트에서 PowerShell 또는 Miniconda Prompt를 사용합니다.

새 환경이 필요한 경우 한 번 실행합니다.

```powershell
conda env create -f environment.yml
```

`multi-ai-studio` Conda 환경이 이미 있으면 생성 명령은 생략하고 다음 명령부터 실행합니다.

```powershell
conda activate multi-ai-studio
python --version
python -m pip install -r requirements.txt
```

Python 버전은 `3.12.x`여야 합니다. `requirements.txt`와 `pyproject.toml`에는 같은 런타임 의존성(`httpx`, `python-dotenv`, `psycopg[binary]`, `fastapi`, `uvicorn`, `pydantic`)을 선언합니다. Groq도 기존 `httpx`로 공식 REST API를 호출하므로 별도 SDK나 자동 재시도 라이브러리는 추가하지 않습니다. Conda 환경에는 Python과 `pip`, 패키지 빌드용 `setuptools`를 명시합니다. `conda`를 찾을 수 없다는 오류가 나오면 Miniconda Prompt에서 프로젝트 폴더로 이동한 후 실행합니다.

설정 파일이 바뀌어 기존 환경을 갱신해야 할 때만 다음 명령을 사용합니다.

```powershell
conda env update -f environment.yml
```

패키지는 프로젝트 루트에 있으므로 아래 명령은 별도 패키지 설치 없이 실행됩니다. 다른 작업 폴더에서도 import하려면 활성화된 Conda 환경에서 `python -m pip install -e .`로 설치할 수 있습니다.

## FastAPI 로컬 서버 실행 — Git Bash

기존 CLI와 같은 서비스·저장소를 사용하는 백엔드입니다. React 프런트엔드 실행 방법은 다음 절에 있습니다. 아래 명령은 Git Bash 기준이며 기존 `.env`와 `.env.db`를 수정하지 않습니다.

```bash
cd /c/Users/KSG/Desktop/portfolio-project/multi-ai-studio

# Git Bash에서 conda activate가 초기화되지 않은 경우
source "$HOME/miniconda3/etc/profile.d/conda.sh"
conda activate multi-ai-studio
python -m pip install -r requirements.txt

# 기존 로컬 DB 준비
docker compose --env-file .env.db up -d --wait postgres

export STUDIO_STORAGE=postgres
export STUDIO_PROVIDER=mock
export STUDIO_PLANNER_PROVIDER=mock
export STUDIO_REVIEWER_PROVIDER=mock
python -m multi_ai_studio.api
```

서버 실행 후 [상태 확인](http://127.0.0.1:8000/health), [Swagger 문서](http://127.0.0.1:8000/docs), [OpenAPI JSON](http://127.0.0.1:8000/openapi.json)을 사용할 수 있습니다. 중지는 실행 터미널에서 `Ctrl+C`입니다. 포트를 바꾸려면 실행 전에 `export STUDIO_API_PORT=8001`처럼 설정합니다. `STUDIO_STORAGE=memory`도 지원하며 같은 서버의 요청들은 하나의 메모리 저장소를 공유하지만 서버를 종료하면 사라집니다.

진입점은 Uvicorn을 `127.0.0.1`, 단일 worker, `proxy_headers=False`로 실행합니다. 앱에서도 loopback 클라이언트와 로컬 Host를 검사하며 다른 Origin의 브라우저 요청을 거부합니다. 임의의 호스트 바인딩·프록시 신뢰·CORS 허용 설정은 제공하지 않습니다. 로컬 개발용 API이며 외부 배포·공유 인증은 이번 범위에 포함하지 않습니다. React 개발 화면은 아래 Vite 프록시를 통해 같은 출처로 연결합니다.

### API 목록

| 메서드와 경로 | 동작 |
| --- | --- |
| `GET /health` | 저장소 연결까지 확인. 정상 200, DB 연결 실패 503 |
| `POST /conversations` | 빈 대화방 생성. 본문 생략 또는 `{}`, 성공 201 |
| `GET /conversations?limit=20&offset=0` | 생성 시각 내림차순의 대화 목록과 메시지 개수. 최대 limit 100 |
| `GET /conversations/{conversation_id}` | 전체 질문·답변과 Provider·모델·토큰·UTC 시각 조회 |
| `POST /conversations/{conversation_id}/messages` | 새 질문 실행 또는 기존 대화의 문맥으로 이어가기 |
| `GET /docs`, `GET /openapi.json` | Swagger와 API 규격 |

대화방은 UUID로 식별합니다. 목록은 본문을 제외한 요약이며 `items`, `limit`, `offset`을 반환합니다. 실행 응답에는 이번 AI 답변들, 대화 ID·버전, 잘림 경고가 포함됩니다. 질문을 포함한 전체 기록은 대화 조회 API에서 확인합니다.

두 번째 Git Bash 터미널에서 실제 AI API를 호출하지 않는 Mock 검증을 할 수 있습니다.

```bash
base=http://127.0.0.1:8000
curl -fsS "$base/health"

conversation_id=$(curl -fsS -X POST "$base/conversations" \
  | python -c 'import json,sys; print(json.load(sys.stdin)["conversation_id"])')

curl -fsS -X POST "$base/conversations/$conversation_id/messages" \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"클라우드 포트폴리오 계획을 제안하고 검토해 줘","provider":"mock"}'

curl -fsS -X POST "$base/conversations/$conversation_id/messages" \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"이전 계획을 이어서 개선해 줘","provider":"mock"}'

curl -fsS "$base/conversations/$conversation_id"
curl -fsS "$base/conversations?limit=20&offset=0"
```

### 요청별 Provider 선택

질문 본문의 `provider`, `planner_provider`, `reviewer_provider`는 `mock|gemini|groq|chatgpt|timely|timely_claude|timely_gemini|timely_solar` 중 하나입니다. 선택 우선순위는 **요청의 개별 Provider → 요청의 provider → 서버의 개별 환경 설정 → 서버의 STUDIO_PROVIDER**입니다. 요청 설정은 해당 실행에만 적용하며 서버 전역 설정이나 기존 메시지의 출처를 변경하지 않습니다.

```json
{
  "prompt": "앞선 대화를 바탕으로 계획을 제안하고 검토해 줘",
  "planner_provider": "gemini",
  "reviewer_provider": "groq",
  "mode": "collaboration"
}
```

위 예시는 실제 API 사용을 원하는 사용자가 직접 실행하는 설정입니다. 키는 서버의 기존 환경 설정에서만 읽고 HTTP 요청에 넣지 않습니다. 요청 본문에 키·비밀번호·임의 추가 필드를 보내면 422로 거부합니다. ChatGPT/Timely는 계정 목록에서 고른 모델 ID를 `planner_model`/`reviewer_model`로 받으며, 다른 Provider에는 모델 override를 허용하지 않습니다. Gemini/Groq는 기존 무료 등급 허용 목록을 유지하며 유료 모델 전환이나 자동 재시도를 하지 않습니다.

기본 `mode=collaboration`은 Planner → Reviewer를 실행합니다. `mode=single`은 Planner 하나만 실행하며 사용하지 않는 Reviewer의 API 키는 요구하지 않습니다. single에 `reviewer_provider`를 함께 보내면 422입니다. 서버 기동·대화 생성·목록·기록 조회는 AI Provider를 호출하지 않습니다.

요청은 최대 16,000자의 비어 있지 않은 prompt를 검증합니다. 검증 오류는 원본 입력값을 반사하지 않는 422 응답으로 처리합니다. API 응답과 OpenAPI 모델에는 설정 객체·API 키·DB 비밀번호·접속 문자열을 포함하지 않습니다.

| HTTP 상태 | 의미 |
| --- | --- |
| 400 / 403 / 422 | 잘못된 Host·값, 로컬 접근 제한, 요청 검증 오류 |
| 404 | 없는 대화 또는 API 경로 |
| 409 | 다른 요청이 먼저 대화를 변경한 버전 충돌 |
| 429 | AI Provider 호출 한도 초과 |
| 502 / 504 | AI 인증·연결·응답 오류 또는 타임아웃 |
| 503 | 선택한 Provider의 서버 설정 또는 DB 연결·트랜잭션 오류 |
| 500 | 원본 예외를 숨긴 내부 오류 |

오류 형태는 `{"error":{"code":"...","message":"..."}}`이며 검증 오류에는 안전한 필드 위치·오류 종류를 추가합니다. AI·DB의 원본 오류나 요청 원문을 출력하지 않습니다. 일부 본문이 있는 토큰 잘림은 기존처럼 200과 `is_truncated=true`, `warnings`로 표시하며 자동 이어 쓰기를 하지 않습니다.

PostgreSQL 모드에서 API와 CLI는 동일한 DB와 스키마를 사용합니다. API에서 만든 ID를 기존 CLI의 `--conversation-id`·`--show-history`로 조회하거나 이어갈 수 있으며, 서버 재실행 후에도 같은 ID가 유지됩니다.

구현은 [FastAPI 동기 처리 문서](https://fastapi.tiangolo.com/async/), [TestClient 문서](https://fastapi.tiangolo.com/reference/testclient/), [Uvicorn 설정](https://uvicorn.dev/settings/)을 참고했습니다.

## React 프런트엔드 실행 — Git Bash

`frontend/`는 React + Vite + TypeScript로 구성한 전체 화면 조선 조정 UI입니다. Node.js는 `22.12+`(22.x), `24.x` 또는 `26+`와 npm이 필요합니다. 설치된 버전은 `node --version`, `npm --version`으로 확인합니다. Python은 기존 Conda 환경을 계속 사용합니다.

위 FastAPI 실행 명령으로 **첫 번째 터미널**에서 백엔드를 실행한 뒤, **두 번째 Git Bash 터미널**에서 실행합니다.

```bash
cd /c/Users/KSG/Desktop/portfolio-project/multi-ai-studio/frontend

# 최초 설치 또는 lockfile 변경 후
npm ci
npm run dev
```

[프런트엔드 열기](http://127.0.0.1:5173) → 왼쪽 **새 대화** → 하단 질문 입력 → **회의 시작** 순서로 사용합니다. 새 대화의 신하 10명은 모두 Mock이며 기본 참여자는 영의정·좌의정입니다. 기존 대화는 왼쪽 **대화방**에서 선택하고 같은 대화에 질문을 계속 보낼 수 있습니다. 목록은 20개씩 추가 조회합니다. 선택한 대화 ID는 주소의 `?conversation=...`에 남아 페이지 새로고침 후 복원됩니다. PostgreSQL 모드는 백엔드 재시작 후에도 복원되며, 메모리 모드는 서버 종료 시 초기화됩니다. 화면 예시와 검증 결과는 [근정전 UI 문서](docs/throne-room-ui.md)를 참고하세요.

신하별 설정과 기존 Planner/Reviewer 도구에서는 Mock(`mock-v1`), 직접 연결 Gemini(`gemini-3.1-flash-lite`), GPT-OSS(`openai/gpt-oss-120b`, Provider ID `groq`), ChatGPT 구독, Timely 학교 GPT·Claude·Gemini·Solar를 선택할 수 있습니다. 선택은 다음 질문에 적용되며, 저장된 답변에는 서버가 반환한 실제 에이전트·Provider·모델명을 표시합니다. 실제 모델 선택 후 전송하면 해당 API를 호출하므로, API를 호출하지 않는 검증은 두 선택을 Mock으로 유지합니다. 프런트엔드 테스트의 AI 응답은 모두 모의 응답입니다.

화면은 로딩·요청 오류·토큰 한도에 따른 응답 잘림을 표시하고, 펼칠 수 있는 응답 메타데이터에서 종료 사유·토큰 한도·제공된 사용량을 확인할 수 있습니다. 미제공 사용량을 0으로 추정하지 않습니다. 전송 중에는 중복 실행을 막으며 자동 재요청·자동 이어 쓰기·유료 모델 전환은 없습니다. 오류 시 입력을 보존합니다. 전송 오류 뒤에는 **기록 새로고침**으로 저장 여부를 확인한 후 다시 실행하세요. 서버 저장 후 후속 조회만 실패한 경우에도 반환된 답변은 화면에 남습니다.

### 연결과 비밀값 경계

브라우저는 같은 출처의 `/api/...`만 호출합니다. Vite가 이를 `http://127.0.0.1:8000/...`으로 프록시하며 Host와 Origin을 보존하므로, 기존 FastAPI의 로컬·동일 출처 검사와 CORS 제한을 유지합니다. 개발 서버는 `127.0.0.1:5173`, 빌드 미리보기는 `127.0.0.1:4173`에만 바인딩합니다. 두 포트 모두 사용 중이면 다른 포트로 자동 변경하지 않고 종료합니다.

기본 백엔드 포트는 8000입니다. 포트를 변경하면 **두 터미널 모두** 실행 전에 `export STUDIO_API_PORT=8001`처럼 같은 값을 지정합니다. Vite 설정의 서버 측 코드에서만 읽으며 브라우저 번들에 환경 변수를 주입하지 않습니다.

프런트엔드용 `.env`나 API 키 입력은 필요하지 않습니다. 기존 루트 `.env`, `.env.db`는 백엔드만 사용합니다. Vite에서 상위 폴더의 환경 파일을 읽지 않으며 브라우저의 요청 본문·저장소에는 인증 정보나 DB 설정을 넣지 않습니다. 비밀값에 `VITE_` 접두사를 붙이거나 프런트엔드 소스에 복사하지 마세요.

Markdown 답변은 `react-markdown` + `remark-gfm` + `rehype-sanitize`로 렌더링합니다. 원시 HTML을 건너뛰고 위험한 URL을 제거하며, 외부 링크에는 `noopener noreferrer`를 적용합니다. 외부 이미지는 설명 텍스트로 표시해 자동 요청을 막습니다. 구현 근거는 [Vite 프록시 문서](https://vite.dev/config/server-options.html#server-proxy), [react-markdown 보안 문서](https://github.com/remarkjs/react-markdown#security), [rehype-sanitize 문서](https://github.com/rehypejs/rehype-sanitize)입니다.

### 프런트엔드 테스트·빌드

```bash
cd /c/Users/KSG/Desktop/portfolio-project/multi-ai-studio/frontend
npm test
npm run build

# 빌드 결과를 로컬에서 확인할 때만 실행 (백엔드도 실행 필요)
npm run preview
```

`npm test`는 Vitest + Testing Library로 대화 생성·이력 및 URL 복원·기존 ID 이어가기·모델 선택·중복 전송 방지·인증/429/타임아웃 오류·응답 잘림·Markdown 보안을 모의 검증합니다. 실제 AI API를 호출하지 않습니다. `npm run build`는 TypeScript 검사 후 `frontend/dist/`를 생성합니다. `npm run preview`는 [로컬 빌드 미리보기](http://127.0.0.1:4173)이며 운영 배포 서버가 아닙니다.

`frontend/package-lock.json`은 재현 가능한 설치를 위해 관리하고 `node_modules/`, `dist/`, `coverage/`, Vite 캐시는 Git과 Docker 빌드 문맥에서 제외합니다. 서버 종료는 각 터미널에서 `Ctrl+C`입니다. 삼국지 디자인·캐릭터 애니메이션·외부 배포는 이후 단계입니다.

## 로컬 PostgreSQL 16 실행 환경

Docker Compose로 실행하는 기존 PostgreSQL에 대화 기록 저장을 연동했습니다. 저장소는 설정으로 선택하며, 메모리 모드를 기본값으로 유지합니다. AWS나 외부 유료 서비스는 사용하지 않습니다.

`compose.yaml`은 [PostgreSQL 16 공식 이미지](https://hub.docker.com/_/postgres)를 사용합니다. 호스트 포트는 `127.0.0.1`에만 바인딩하고, 데이터는 `multi-ai-studio_postgres_data` Named Volume의 `/var/lib/postgresql/data`에 보관합니다. `pg_isready` Healthcheck가 준비 상태를 확인합니다.

| 변수 | 기본값/예시 | 용도 |
| --- | --- | --- |
| `POSTGRES_HOST` | `127.0.0.1` | 호스트의 DB 클라이언트 접속 주소. Compose 포트 바인딩은 항상 127.0.0.1 |
| `POSTGRES_PORT` | `5432` | 호스트에 공개할 로컬 포트 |
| `POSTGRES_DB` | `multi_ai_studio` | 최초 생성할 데이터베이스 |
| `POSTGRES_USER` | `studio` | 로컬 개발용 초기 DB 사용자 |
| `POSTGRES_PASSWORD` | 필수, 기본값 없음 | 초기 DB 비밀번호. Git·로그에 기록하지 않음 |

기존 AI용 `.env`는 수정하지 않습니다. 로컬 DB 설정은 별도 `.env.db`에 보관하며 기존 `.gitignore`와 `.dockerignore`의 `.env.*` 규칙으로 제외됩니다. 현재 로컬 작업 환경에는 DB 설정과 무작위 비밀번호를 담은 `.env.db`를 생성했습니다. 비밀번호는 화면에 출력하지 않습니다.

새로 복제한 프로젝트에서만, 프로젝트 루트의 Conda Python으로 아래 명령을 실행해 DB 설정을 생성할 수 있습니다. 기존 `.env.db`가 있으면 그대로 보존합니다.

```powershell
@'
from pathlib import Path
import secrets

path = Path(".env.db")
if path.exists():
    print("기존 .env.db를 유지합니다.")
else:
    settings = (
        "POSTGRES_HOST=127.0.0.1\n"
        "POSTGRES_PORT=5432\n"
        "POSTGRES_DB=multi_ai_studio\n"
        "POSTGRES_USER=studio\n"
        f"POSTGRES_PASSWORD={secrets.token_hex(32)}\n"
    )
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(settings)
    print(".env.db를 생성했습니다. 비밀번호는 출력하지 않습니다.")
'@ | python -
```

Docker Desktop의 Linux 컨테이너 엔진을 실행한 상태에서 아래 명령을 사용합니다. `docker` 명령을 찾지 못하면 새 PowerShell 창에서 실행하세요.

```powershell
# 설정 확인: 비밀번호를 출력하지 않는 quiet 모드
docker compose --env-file .env.db config --quiet

# 시작 및 Healthcheck 대기
docker compose --env-file .env.db up -d --wait --wait-timeout 120 postgres

# 상태와 공개된 로컬 포트 확인
docker compose --env-file .env.db ps
docker compose --env-file .env.db port postgres 5432
```

`--env-file .env.db`는 Compose의 변수 치환에 사용할 파일을 지정합니다. 컨테이너에 전달하는 환경 변수는 `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` 세 개로 명시합니다. 서비스의 `env_file:`로 AI용 파일을 통째로 주입하지 않으며, `GEMINI_API_KEY`나 `GROQ_API_KEY`는 DB 컨테이너에 전달하지 않습니다. 운영체제의 `POSTGRES_*` 환경 변수가 있으면 파일 값보다 우선하므로 접속 설정을 바꿀 때 확인하세요.

비밀번호가 포함될 수 있는 `docker compose config` 전체 출력이나 전체 `docker inspect` 결과를 공유하지 마세요. 설정 확인은 위의 `--quiet` 옵션을 사용합니다.

### DB 접속

호스트에 별도 PostgreSQL 클라이언트를 설치하지 않아도 컨테이너의 `psql`을 실행할 수 있습니다. 설정한 사용자와 DB를 컨테이너 환경 변수에서 읽습니다.

```powershell
docker compose --env-file .env.db exec postgres sh -c 'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

`psql` 안에서 `SELECT current_database(), current_user;` 또는 `SELECT version();`로 연결을 확인하고 `\q`로 종료합니다.

호스트의 `psql` 또는 GUI DB 클라이언트에서는 `127.0.0.1:5432`, DB `multi_ai_studio`, 사용자 `studio`로 접속합니다. 비밀번호는 로컬 `.env.db`의 `POSTGRES_PASSWORD`를 사용합니다. 포트·사용자·DB 설정을 바꿨다면 실제 설정값을 사용하세요.

```powershell
psql -h 127.0.0.1 -p 5432 -U studio -d multi_ai_studio -W
```

### 중지·재시작과 데이터 보존

```powershell
# 컨테이너만 중지
docker compose --env-file .env.db stop postgres

# 다시 시작하고 준비 상태 확인
docker compose --env-file .env.db up -d --wait postgres

# 컨테이너와 Compose 네트워크 제거, Named Volume과 데이터는 유지
docker compose --env-file .env.db down
```

`down` 뒤에도 `up`으로 기존 데이터를 다시 사용할 수 있습니다. `down -v` 또는 볼륨 삭제는 데이터를 제거하므로 일반 중지 명령에 사용하지 않습니다. DB 비밀번호·사용자·DB 이름은 최초 빈 볼륨 초기화 때 적용되며, 이미 초기화된 볼륨에서는 환경 변수 수정만으로 기존 계정이나 데이터가 바뀌지 않습니다. 포트 충돌 시에는 `POSTGRES_PORT`를 다른 로컬 포트로 설정할 수 있으며 바인딩 주소는 127.0.0.1로 유지됩니다.

## 대화 기록 저장과 재실행 후 이어가기

`STUDIO_STORAGE=memory`가 기본값이며 기존 메모리 저장소를 유지합니다. `postgres`를 선택하면 기존 `.env.db` 접속 정보를 사용해 대화를 PostgreSQL에 저장합니다. 파일을 복사하거나 덮어쓰지 않습니다.

- 앱 설정 우선순위: 운영체제 환경 변수 → 프로젝트 `.env` → 기본값
- DB 접속 설정 우선순위: 운영체제의 `POSTGRES_*` → 프로젝트 `.env.db` → 기본값
- 기본 DB 스키마는 `studio`, 연결 제한 시간은 5초이며 `POSTGRES_SCHEMA`, `POSTGRES_CONNECT_TIMEOUT`으로 지정할 수 있습니다.
- `memory`에서는 DB 파일과 연결을 사용하지 않습니다. `postgres` 연결 실패 시 메모리로 자동 전환하지 않습니다.

DB가 실행 중인 상태에서 프로젝트 루트의 Python 3.12 Conda 환경을 사용합니다.

```powershell
python -m pip install -r requirements.txt
$env:STUDIO_STORAGE = "postgres"

# 기존 데이터를 삭제하지 않고 스키마만 준비. AI API 호출 없음.
python -X utf8 -m multi_ai_studio --init-db

# 실제 AI API 없이 Mock으로 새 대화 저장
$env:STUDIO_PROVIDER = "mock"
$env:STUDIO_PLANNER_PROVIDER = "mock"
$env:STUDIO_REVIEWER_PROVIDER = "mock"
python -X utf8 -m multi_ai_studio --prompt "클라우드 포트폴리오 계획을 만들어 줘"
```

출력된 `conversation_id`를 복사합니다. 아래 명령은 각각 별도 프로그램 실행이며, 같은 ID로 이전 기록을 복원합니다.

```powershell
$conversationId = "위에서 출력된 conversation_id"

# 이전 문맥을 읽어 새 질문과 함께 Planner·Reviewer에 전달
python -X utf8 -m multi_ai_studio --conversation-id $conversationId --prompt "이전 계획을 이어서 검토해 줘"

# 저장된 질문·답변·Provider·모델·토큰·UTC 생성 시간만 조회
python -X utf8 -m multi_ai_studio --conversation-id $conversationId --show-history
```

`--show-history`는 새 질문을 저장하거나 AI API를 호출하지 않으며 AI 키도 요구하지 않습니다. `--init-db`도 AI Provider를 생성하지 않습니다. 존재하지 않는 대화 ID는 오류로 처리하고 새 대화로 대체하지 않습니다. 메모리 모드는 프로세스 종료 시 기록이 사라지므로 프로그램 재실행 후 이어가기는 PostgreSQL 모드에서 사용합니다.

같은 대화 ID에서 에이전트별 Provider 설정을 바꾸면, 복원한 최근 대화와 이번 Planner 답변을 새로 선택한 모델에 전달합니다. 저장돼 있던 Provider·모델 정보는 변경하지 않습니다. 전체 기록은 DB에 유지하며, 모델에 전달하는 과거 메시지 개수는 기존 `STUDIO_MAX_HISTORY_MESSAGES` 설정을 따릅니다.

### 저장 구조와 오류 처리

`multi_ai_studio/repositories/sql/001_init.sql`부터 `003_annals.sql`까지와 `PostgresConversationRepository.initialize_schema()`가 초기화를 담당합니다. 최초 PostgreSQL 선택 시에도 자동 초기화하며, 반복 실행은 기존 데이터를 보존합니다. 마이그레이션은 테이블·행·볼륨을 삭제하지 않습니다. 별도의 사용자 확인을 거친 대화 삭제 API만 지정한 대화의 관련 행을 트랜잭션으로 삭제합니다.

| 테이블 | 저장 내용 |
| --- | --- |
| `studio.schema_migrations` | 적용된 초기 스키마 버전과 적용 시각 |
| `studio.conversations` | 대화 ID, 제목, 버전, UTC 생성 시각 |
| `studio.messages` | 대화·메시지 ID, 순서, 턴 버전, 역할, 질문/답변 본문, 에이전트, Provider, 모델, 종료 사유, 출력 한도, 토큰 사용량, UTC 생성 시각 |
| `studio.court_configs` | 대화별 관직 임명·역할·참여·순서·자동 요약 설정과 독립 버전 |
| `studio.annals` | 대화별 사관 요약·신하 의견·미해결 쟁점·후속 과제·사용자 결정·출처 |

질문은 `role=user`, 답변은 `role=assistant`로 저장합니다. 토큰 필드는 `prompt_tokens`, `completion_tokens`, `reasoning_tokens`이며, API에서 제공하지 않는 값과 Mock 사용량은 SQL `NULL`로 남깁니다. Groq와 Gemini의 원본 토큰 카운터는 제공하는 API의 의미 그대로 기록하며, 과금액이나 통합 토큰 합계를 추정하지 않습니다. `created_at`은 생성 시각이며 생성에 걸린 시간은 아닙니다.

한 턴의 질문과 AI 답변은 하나의 트랜잭션으로 저장합니다. 저장 직전에 대화 행을 잠그고 예상 버전을 검사하며, 충돌 시 `ConversationConflictError`를 반환합니다. 조회도 헤더·버전·메시지가 일관되도록 읽습니다. AI 응답을 기다리는 동안에는 DB 트랜잭션을 열어두지 않습니다.

DB 접속·인증 실패는 `StorageConnectionError`, SQL·커밋 처리 실패는 `StorageTransactionError`로 변환하며 비밀번호·DSN·원본 드라이버 오류를 출력하지 않습니다. 실패한 트랜잭션은 롤백하고 연결을 닫습니다. 커밋 도중 연결이 끊기면 저장 여부가 불확실할 수 있으므로 기록을 확인한 뒤 직접 판단해야 합니다. DB 오류나 버전 충돌에 대한 자동 재시도와 AI 재호출은 하지 않습니다.

연결과 트랜잭션 처리는 [Psycopg 공식 문서](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)를, 행 잠금은 [PostgreSQL 16 문서](https://www.postgresql.org/docs/16/explicit-locking.html)를 참고했습니다.

## Mock AI 실행

```powershell
$env:STUDIO_PROVIDER = "mock"
$env:STUDIO_PLANNER_PROVIDER = ""
$env:STUDIO_REVIEWER_PROVIDER = ""
python -X utf8 -m multi_ai_studio --prompt "클라우드 엔지니어 포트폴리오 구조를 제안해 줘" --rounds 2
```

외부 API를 호출하지 않고 두 에이전트가 순서대로 응답합니다. Mock 응답은 테스트와 문맥 전달 확인을 위한 결정적 문자열이며 실제 모델의 추론 결과가 아닙니다.

Windows 터미널이나 로그에서 한글이 깨지면 `python -X utf8 -m multi_ai_studio`처럼 UTF-8 모드로 실행할 수 있습니다.

## 설정과 API 키 관리

| 환경 변수 | 기본값 | 역할 |
| --- | --- | --- |
| `STUDIO_PROVIDER` | `mock` | 전역 기본값: `mock`, `gemini`, `groq`, `chatgpt`, `timely`, `timely_claude`, `timely_gemini`, `timely_solar` |
| `STUDIO_STORAGE` | `memory` | `memory` 또는 `postgres`. DB 접속은 기존 `.env.db` 사용 |
| `STUDIO_API_PORT` | `8000` | 로컬 FastAPI 포트. 호스트는 127.0.0.1로 고정 |
| `STUDIO_PLANNER_PROVIDER` | 미지정 | Planner Provider. 미지정·빈 값이면 전역 값 사용 |
| `STUDIO_REVIEWER_PROVIDER` | 미지정 | Reviewer Provider. 미지정·빈 값이면 전역 값 사용 |
| `STUDIO_MAX_HISTORY_MESSAGES` | `50` | AI 요청에 포함할 이전 대화 메시지의 최대 개수 |
| `GEMINI_API_KEY` | 빈 값 | Gemini 인증 키. Mock에서는 불필요 |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | 무료 등급 검증 모델. 현재 이 값만 허용 |
| `GEMINI_TIMEOUT_SECONDS` | `30` | Gemini HTTP 네트워크 작업별 타임아웃(초) |
| `GEMINI_MAX_OUTPUT_TOKENS` | `2048` | Gemini 요청의 출력 토큰 한도. 정수 1~65,536 |
| `GROQ_API_KEY` | 빈 값 | Groq 인증 키. Groq를 선택한 에이전트가 있을 때 필요 |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | 무료 등급 검증 모델. 현재 이 값만 허용 |
| `GROQ_TIMEOUT_SECONDS` | `30` | Groq HTTP 네트워크 작업별 타임아웃(초) |
| `GROQ_MAX_COMPLETION_TOKENS` | `2048` | Groq 요청의 completion 토큰 한도. 정수 1~65,536 |
| `TIMELY_API_KEY` | 빈 값 | 학교 Timely 키. 선택한 경우에만 필요, backend 전용 |
| `TIMELY_MODEL` | 미지정 | CLI용 학교 계정 모델 ID. 공식 목록에서 직접 선택 |
| `TIMELY_TIMEOUT_SECONDS` | `120` | Timely HTTP 네트워크 작업별 타임아웃(초), 유한한 양수 |
| `TIMELY_CLAUDE_MODEL` | 미지정 | Claude 공식 목록의 모델 ID. GPT 기본 모델과 분리 |
| `TIMELY_CLAUDE_MAX_TOKENS` | `2048` | Claude Messages 필수 출력 예산. 앱 범위 정수 1~65,536, 실제 모델별 허용량은 서버가 검증 |
| `TIMELY_GEMINI_MODEL` | 미지정 | 학교 Gemini 공식 목록에서 고른 모델 ID, 직접 연결 `GEMINI_MODEL`과 분리 |
| `TIMELY_GEMINI_MAX_OUTPUT_TOKENS` | `2048` | 학교 Gemini `maxOutputTokens`, 앱 범위 정수 1~65,536 |
| `TIMELY_SOLAR_MODEL` | 미지정 | 학교 Solar 공식 목록에서 고른 모델 ID |
| `TIMELY_SOLAR_MAX_TOKENS` | `2048` | 학교 Solar `max_tokens`, 앱 범위 정수 1~65,536 |

시작 시 프로젝트 루트의 `.env`를 자동으로 읽습니다. 우선순위는 **운영체제 환경 변수 → `.env` → 기본값**입니다. 상위 폴더의 다른 `.env`는 검색하지 않으며, 파일을 생성·수정하거나 `os.environ`에 값을 추가하지 않습니다. 값은 직접 읽으며 `${...}` 변수 확장은 하지 않습니다.

에이전트별 선택은 **개별 Provider 설정 → 전역 `STUDIO_PROVIDER`** 순서로 결정합니다. 키 검사는 실제 선택된 Provider에 대해서만 수행하며, 사용하지 않는 전역 Provider의 키는 요구하지 않습니다. 잘못된 Provider·모델이나 누락된 키가 있으면 외부 호출 전에 종료합니다.

기존 `.env`는 보존합니다. 새 설정은 아래처럼 현재 세션의 환경 변수로 지정할 수 있습니다. 새 프로젝트에서 `.env` 자체가 없는 경우에만 다음 명령으로 템플릿을 복사할 수 있습니다.

```powershell
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
```

현재 PowerShell 세션에서 설정을 바꾸려면 환경 변수를 지정합니다.

```powershell
$env:STUDIO_PROVIDER = "mock"
$env:STUDIO_PLANNER_PROVIDER = ""
$env:STUDIO_REVIEWER_PROVIDER = ""
$env:STUDIO_MAX_HISTORY_MESSAGES = "50"
python -m multi_ai_studio --prompt "대화 문맥 전달을 확인해 줘" --rounds 2
```

Mock에서는 API 키가 필요하지 않습니다. 키는 기존 `.env` 또는 운영체제의 `GEMINI_API_KEY`·`GROQ_API_KEY`에서 읽습니다. 기존 `.env`를 수정하지 않고 새 키를 사용하려면 현재 PowerShell 세션에서 숨김 입력할 수 있습니다.

```powershell
$taskGroqSecret = Read-Host "GROQ_API_KEY" -AsSecureString
$env:GROQ_API_KEY = [System.Net.NetworkCredential]::new("", $taskGroqSecret).Password
Remove-Variable taskGroqSecret
```

Gemini 키도 필요한 경우 같은 방식으로 `GEMINI_API_KEY`에 주입하세요. 실제 키를 코드, 테스트, README 또는 `.env.example`에 작성하지 않습니다. `.gitignore`와 `.dockerignore`는 실제 `.env`를 제외하며, 설정 객체의 `repr`과 오류 메시지에도 키를 포함하지 않습니다. 키는 URL 쿼리나 대화 본문에 넣지 않습니다. Gemini는 `x-goog-api-key`, Groq는 `Authorization: Bearer ...` 헤더로 전송합니다.

## Gemini 직접 실행

1. Google AI Studio에서 **Free Tier 프로젝트**의 API 키를 준비합니다.
2. 기존 `.env` 또는 환경 변수에 `GEMINI_API_KEY`가 준비되어 있어야 합니다. 모델은 `GEMINI_MODEL=gemini-3.1-flash-lite`를 사용합니다.
3. 프로젝트 루트의 활성화된 Conda 환경에서 아래 명령을 직접 실행합니다.

```powershell
$env:STUDIO_PROVIDER = "gemini"
$env:STUDIO_PLANNER_PROVIDER = ""
$env:STUDIO_REVIEWER_PROVIDER = ""
$env:GEMINI_MODEL = "gemini-3.1-flash-lite"
python -X utf8 -m multi_ai_studio --prompt "클라우드 엔지니어 포트폴리오 개선안을 제안해 줘" --rounds 1
```

기본 에이전트가 두 개이므로 한 턴에 최대 두 번의 API 요청을 보냅니다. 개발 중에는 실제 Gemini API를 호출하지 않았으며, 유효한 키·프로젝트 권한·실제 할당량은 위 명령으로 확인해야 합니다. 두 에이전트를 Mock으로 돌리려면 `STUDIO_PROVIDER=mock`과 함께 개별 Provider 환경 변수를 빈 문자열로 설정해 전역 값을 따르게 합니다.

[Google 공식 요금표](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)는 이 모델의 일반 텍스트 입출력에 무료 등급을 제공합니다. 다만 동일 모델도 유료 프로젝트의 키로 호출하면 청구될 수 있습니다. API 요청 자체에는 계정의 무료 등급을 강제하는 옵션이 없으므로 Free Tier 프로젝트의 키를 사용하세요. 코드는 다른 모델·Vertex AI·유료 경로로 자동 전환하지 않으며, 검색·캐시·도구·Batch 등 추가 기능을 요청하지 않습니다.

## Gemini Planner와 Groq Reviewer 협업

Google Free Tier 프로젝트의 `GEMINI_API_KEY`와 Groq Free Plan의 `GROQ_API_KEY`를 기존 `.env` 또는 현재 세션 환경 변수로 준비한 뒤 직접 실행합니다. 이 구현 작업에서는 실제 API를 호출하지 않았습니다.

```powershell
$env:STUDIO_PROVIDER = "mock"
$env:STUDIO_PLANNER_PROVIDER = "gemini"
$env:STUDIO_REVIEWER_PROVIDER = "groq"
$env:GEMINI_MODEL = "gemini-3.1-flash-lite"
$env:GROQ_MODEL = "openai/gpt-oss-120b"
python -X utf8 -m multi_ai_studio --prompt "클라우드 엔지니어 포트폴리오 개선안을 제안하고 검토해 줘" --rounds 1
```

Planner가 먼저 답변한 뒤 Reviewer는 사용자 요청, 최근 대화 기록과 이번 Planner의 전체 답변을 전달받습니다. 두 번째 턴부터는 두 Provider의 이전 답변도 전달합니다. Groq는 다른 에이전트의 답변을 발화 주체·Provider·모델 정보가 붙은 `user` 문맥으로 받고, 자기 이전 답변은 `assistant` 문맥으로 받습니다.

성공한 응답의 출력 형태는 다음과 같습니다.

```text
planner [provider=gemini model=gemini-3.1-flash-lite]: ...
reviewer [provider=groq model=openai/gpt-oss-120b]: ...
```

응답에 Gemini `modelVersion` 또는 Groq `model`이 있으면 해당 모델 정보를 검증해 저장하고 출력합니다. 응답에 없으면 실제 요청한 모델명을 사용합니다. Mock의 모델 표시는 `mock-v1`입니다. 모델·Provider 정보는 대화 메시지에도 남습니다.

Groq만 사용하려면 `STUDIO_PROVIDER=groq`로 지정하고 두 개별 Provider 환경 변수를 빈 문자열로 설정합니다. 같은 Provider를 선택한 두 에이전트는 하나의 어댑터를 공유합니다.

Groq는 공식 [Chat Completions](https://console.groq.com/docs/api-reference) 엔드포인트를 사용합니다. [서비스 등급 문서](https://console.groq.com/docs/service-tiers)에 따라 요청은 `on_demand`로 명시하며 `auto`, Flex, Performance 등급이나 다른 모델로 전환하지 않습니다. `on_demand`는 일반 서비스 등급이며 계정의 무료 요금을 강제하는 옵션은 아닙니다. 무료 사용에는 Groq Free Plan 계정을 사용하고 [공식 한도](https://console.groq.com/docs/rate-limits)를 확인하세요.

GPT-OSS 요청은 `include_reasoning=false`, `reasoning_effort=low`를 유지합니다. completion 한도는 기본 2,048이며 `GROQ_MAX_COMPLETION_TOKENS`로 관리합니다. 검색·도구·Batch 기능은 요청하지 않습니다. 모델이 지원하지 않는 `reasoning_format`은 보내지 않습니다. 근거는 [Groq 추론 모델 문서](https://console.groq.com/docs/reasoning)입니다.

## 응답 잘림 확인과 출력 토큰 설정

기존 Groq 구현은 `max_completion_tokens=2048`을 고정하고 `finish_reason=length`를 받아도 종료 사유를 버렸습니다. 이 때문에 토큰 한도로 잘린 본문도 일반 응답처럼 보였습니다. 과거 호출의 원본 응답은 저장하지 않았으므로 이미 발생한 잘림의 정확한 종료 사유는 확인할 수 없습니다. 개선 후에는 종료 사유와 한도를 함께 확인할 수 있습니다.

[Groq 공식 응답 스키마](https://github.com/groq/groq-python/blob/main/src/groq/types/chat/chat_completion.py)에 따라 `length`는 요청한 최대 토큰 수 도달, `stop`은 모델의 자연 종료 또는 지정된 중지 조건을 의미합니다. Gemini의 `MAX_TOKENS`도 [공식 종료 사유](https://aistudio.google.com/api-reference/generate-content#FinishReason)에 따라 토큰 한도 도달로 처리합니다. 종료 사유가 없으면 `unknown`으로 표시하며, 문장이 미완성이거나 사용량이 한도와 같다는 이유만으로 잘림을 추정하지 않습니다.

각 응답에는 Provider·모델 외에 `finish_reason`, `output_token_limit`를 출력합니다. Groq가 `usage.completion_tokens`와 `usage.completion_tokens_details.reasoning_tokens`를 제공하면 그 숫자도 표시·저장합니다. 없는 사용량은 추정하거나 0으로 채우지 않습니다. 추론 본문은 표시하지 않습니다. `include_reasoning=false`는 응답에서 추론을 숨기는 옵션이므로 추론 생성을 끄는 설정으로 해석하지 않습니다.

예를 들어 다음과 같이 표시됩니다. 아래 숫자는 실제 호출 결과가 아닌 설명용 예시입니다.

```text
reviewer [provider=groq model=openai/gpt-oss-120b]: 아직 끝나지 않은 문장...
  finish_reason=length output_token_limit=2048 completion_tokens=2048 reasoning_tokens=1400
  [응답 잘림] 토큰 한도로 응답이 잘렸습니다. GROQ_MAX_COMPLETION_TOKENS 설정을 확인하세요. 필요하면 직접 다시 실행하세요. 자동 재호출하지 않습니다.
```

종료 사유·한도·사용량은 대화 메시지에도 남으며, `is_truncated`는 종료 사유에서 계산합니다. 일부 본문이 있으면 그대로 저장하고 CLI는 경고와 함께 성공 코드 0을 반환합니다. 잘린 Planner 답변이나 이전 답변을 다른 AI에 전달할 때도 불완전한 응답이라는 표식을 붙입니다. 토큰 한도 소진으로 본문이 아예 없으면 `ProviderOutputLimitError`를 반환하고 해당 턴은 저장하지 않으며 CLI는 코드 1로 종료합니다.

기존 `.env`를 수정하지 않고 현재 PowerShell 세션에서만 한도를 바꿀 수 있습니다. 아래는 설정 예시이며 실행 자체가 API를 호출하지는 않습니다.

```powershell
$env:GROQ_MAX_COMPLETION_TOKENS = "4096"
$env:GEMINI_MAX_OUTPUT_TOKENS = "2048"
```

설정은 운영체제 환경 변수 → `.env` → 기본값 순서로 읽습니다. 기본값을 자동으로 높이지 않습니다. 두 모델의 현재 공식 최대 출력 한도는 65,536이며 이를 벗어나거나 정수가 아닌 설정은 호출 전에 거부합니다. 모델 최대 한도는 계정의 무료 할당량과 다릅니다. 한도를 늘리면 요청·토큰 한도 오류가 발생할 수 있으므로 Free Tier/Free Plan 사용과 기존 429 처리를 유지합니다. 모델·서비스 등급 전환, 자동 이어 쓰기, 자동 재호출은 수행하지 않습니다. 출력 한도는 글자 수나 답변 완결성을 보장하지 않습니다.

## API 오류 처리

| 상황 | 처리 |
| --- | --- |
| API 키 누락 | 호출 전에 설정 오류로 종료 |
| HTTP 429 | `ProviderRateLimitError`. 한도 복구 후 직접 재시도 |
| HTTP 401·403, Gemini의 구조화된 키 오류를 포함한 400 | `ProviderAuthenticationError`. 키와 프로젝트·계정 권한 확인 |
| 클라이언트 타임아웃, HTTP 408·504 | `ProviderTimeoutError` |
| 네트워크 연결 실패 | `ProviderConnectionError` |
| 토큰 한도 소진으로 응답 본문이 없는 경우 | `ProviderOutputLimitError`. 종료 사유·한도와 설정 이름 표시 |
| 다른 HTTP 오류·차단·빈 응답·잘못된 JSON | `ProviderResponseError` |

모든 오류는 원본 응답 본문이나 인증 헤더를 출력하지 않는 메시지로 변환합니다. 자동 재시도와 리다이렉트 추적을 하지 않으며, 오류가 발생한 턴은 저장하지 않습니다. 앞선 에이전트의 외부 요청이 이미 성공했다면 그 사용량까지 되돌리지는 않습니다.

## 테스트

실제 프로젝트 `.env`·`.env.db`를 열지 않고 외부 HTTP를 차단하는 오프라인 실행기는 다음과 같습니다. 임시 dotenv fixture는 유지하고 PostgreSQL/Compose 통합 테스트는 명시적으로 건너뜁니다.

```powershell
python -m tests.run_offline
```

`tests/test_timely.py`는 공식 고정 경로·Bearer 인증·계정별 목록·빈 목록·목록 밖 모델 차단·Responses 본문·사용량·문맥 전달·학교 제공량 Registry 등록·두 모델 선택·원자 저장·인증/429/타임아웃/연결/응답 오류·비밀값 비노출·자동 재시도 금지를 모의 검증합니다. React 테스트도 수동 조회·에이전트별 선택·미선택 차단·오류 후 선택 초기화를 확인합니다. 실제 학교 API나 결제는 호출하지 않습니다.

`tests/test_timely_claude.py`는 Anthropic 고정 경로·헤더·모델 페이지·필수 출력 예산·원본 종료 사유·thinking 비노출·사용량·잘림·GPT↔Claude 양방향 협업·후속 문맥·실패 시 턴 미저장을 MockTransport로 검증합니다. UI/API 테스트는 별도 목록·각 에이전트 모델 선택·가족 전환 시 잘못된 ID 전송 방지·오류 후 선택 초기화·토큰 표시를 포함합니다.

`tests/test_timely_gemini_solar.py`는 학교 Gemini·Solar의 공식 경로/헤더/본문, 모델 페이지·정규화·선택 검사, 예산·토큰 메타데이터·잘림·숨겨진 추론 본문 배제, 양방향 협업·후속 문맥·같은 Provider의 독립 모델, 인증/한도/타임아웃/연결 오류 및 재시도 금지를 모의 검증합니다. React 테스트는 기존 화면에서 수동 조회·빈 목록·오류 시 해당 목록만 초기화·중복 조회 차단·직접 Gemini와의 구분·모델별 전송·사용량 표시를 확인합니다.

### 사용자 실행: 실제 DB/Compose 통합 확인

이번 작업에서는 **DB/Compose 재생성 및 통합 테스트를 실행하지 않습니다.** 사용자가 기존의 올바른 런타임 설정으로 서비스를 준비한 뒤 아래를 직접 실행하세요. 빌드 전용 더미 설정을 사용하지 마세요.

DB가 이미 준비된 상태에서 앱 컨테이너만 새 이미지·런타임 설정으로 반영하려면 사용자가 아래 명령을 실행할 수 있습니다. 기존 환경 파일은 사용자가 관리하고 DB 컨테이너와 볼륨은 재생성/삭제하지 않습니다. 실제 학교 키는 backend 환경에만 전달하며 두 새 모델·예산 설정도 backend 전용입니다.

```bash
docker compose --env-file .env --env-file .env.db up -d --no-deps --wait backend frontend
```

```bash
# 실제 PostgreSQL: 독점 생성한 임시 스키마만 생성/정리, 외부 AI는 모의 HTTP
STUDIO_RUN_POSTGRES_TESTS=1 python -m unittest tests.test_timely_postgres -v

# 이미 준비된 Nginx → API → DB: 실제 AI 조회·생성 없음
STUDIO_RUN_COMPOSE_TESTS=1 python -m unittest tests.test_compose_integration -v
```

DB 테스트는 GPT+Claude 및 Gemini+Solar 저장 후 새 앱·새 저장소에서 ID·시각·전체 메타데이터 복원, 역방향 협업 이어가기, 각 Reviewer 실패 시 기존 턴 보존을 검사합니다. Compose 테스트는 기존 Mock 영구 저장 검사와 함께 네 Timely 모델 카탈로그 경로·Provider enum·UI 번들을 확인합니다. **실제 키가 있을 수 있으므로 Compose 테스트는 Timely 모델 조회·생성 경로를 호출하지 않습니다.** 실제 학교 계정의 모델 접근·생성은 사용자의 별도 수동 확인 대상입니다.

### OpenCode 안전 조회 권한

`opencode.json`은 `pwd`와 지정된 `git status`, `git diff --stat`, `git ls-files` 변형만 **명령 전체 정확 일치**로 자동 허용합니다. 인자·리다이렉트 추가, 본문 diff, 실행·테스트·Docker·commit·push 등 다른 셸 명령은 계속 승인이 필요합니다. `git diff *` 같은 넓은 허용 규칙은 없습니다. `.env*` 읽기·편집 거부와 `.env.example` 예외 및 기존 모델/Provider 설정을 유지합니다.

`tests/test_opencode_permissions.py`는 이 정적 규칙을 회귀 검사하며 OpenCode 셸 스캐너 자체를 검증하는 테스트는 아닙니다. 복합 명령은 추출된 각 명령을 따로 검사할 수 있습니다. 이전에 저장한 광범위한 **Allow always** 승인이나 전역/에이전트 규칙은 별도 영향을 줄 수 있으므로 함께 확인하세요. 설정은 저장 시 적용되며 필요하면 `/reload`로 다시 읽습니다. [OpenCode V2 권한 문서](https://opencode.ai/docs/permissions)

### 실제 환경 파일 없이 Docker 이미지만 재빌드

테스트 통과 후 아래 Git Bash 명령은 실제 환경 파일을 열지 않고 이미지만 빌드합니다. `POSTGRES_PASSWORD`는 Compose 구문 검증용 더미이며 빌드에 전달하거나 DB에 적용하지 않습니다. **실행용 `up`에 이 더미 설정을 재사용하지 마세요.** 컨테이너·기존 DB·인증 볼륨은 건드리지 않습니다.

```bash
POSTGRES_PASSWORD=build-only-not-a-runtime-secret COMPOSE_DISABLE_ENV_FILE=1 \
  docker compose --env-file /dev/null build backend frontend
```

Windows에서 `/dev/null` 경로 변환을 지원하지 않는 셸은 비밀값이 없는 별도의 빈 임시 파일을 `--env-file`로 지정하세요. 실제 운영 키 주입과 컨테이너 재생성은 사용자가 준비한 기존 DB 설정으로 별도 진행합니다.

ChatGPT 인증/Provider/API 테스트는 실제 계정 대신 시험용 서명 키·토큰·HTTPX MockTransport를 사용합니다. state·nonce·PKCE·OIDC·계정별 앱 세션·DPAPI/파일 권한·원자 교체·동시 refresh 회전·revocation·모델 목록·SSE 완료/미완료·늦은 한도 오류를 확인합니다. PostgreSQL 활성화 시 모의 ChatGPT 응답의 실제 DB 저장·재생성 후 복원도 검사합니다. React 테스트는 수동 로그인 링크·구독 설정 확인·모델/계정 전환·해제 후 요청 중지와 기존 Mock/Gemini/Groq UI를 확인합니다.

활성화된 Python 3.12 Conda 환경에서 실행합니다.

```powershell
python -m unittest discover -s tests -v
```

기존 테스트를 유지하고 저장소 설정·DB 오류·실제 PostgreSQL 통합 테스트를 추가했습니다. Gemini·Groq 테스트는 `httpx.MockTransport`로 HTTP 응답을 재현하고 실제 소켓 연결을 차단합니다. `.env` 테스트는 임시 파일을 사용하며 프로젝트의 실제 `.env`나 키를 읽지 않습니다. 무료 모델 제한, 요청 형식, 에이전트별 설정 우선순위, 서로 다른 Provider 간 문맥 전달, 모델 출처 표시, 429·인증·타임아웃·잘못된 응답, 비밀값 비노출과 실패 시 저장 취소를 검증합니다. 출력 한도 테스트는 설정 전달·유효성, 정상/잘림/종료 사유 누락, 사용량 표시, 부분 응답 저장, 빈 잘림 응답 오류와 자동 재호출 금지를 재현합니다.

PostgreSQL 통합 테스트는 기본적으로 건너뛰어 일반 테스트가 DB 없이 실행되도록 했습니다. 실제 DB가 실행 중일 때 아래처럼 활성화합니다. 실제 AI API는 사용하지 않습니다.

```powershell
$env:STUDIO_RUN_POSTGRES_TESTS = "1"
python -m unittest discover -s tests -v
Remove-Item Env:STUDIO_RUN_POSTGRES_TESTS
```

FastAPI 테스트는 loopback TestClient로 대화 생성·목록·협업·이어가기·단일 모델·요청 검증·오류 비노출·로컬 접근 제한을 확인합니다. Gemini·Groq 선택도 모의 HTTP로 검증하며 실제 AI API는 호출하지 않습니다. FastAPI/PostgreSQL 통합 테스트는 앱 재생성 뒤 저장 기록 복원과 목록 조회를 확인합니다.

통합 테스트는 새 UUID가 붙은 `studio_test_*` 또는 `studio_api_test_*` 스키마를 독점 생성하고, 그 테스트에서 만든 스키마만 종료 시 정리합니다. 기존 스키마와 데이터를 비우거나 삭제하지 않습니다. 모든 메시지 필드의 복원, 별도 CLI 프로세스 재실행, 복원 문맥의 다른 모델 전달(모의 HTTP), 동시 버전 충돌, 배치 저장 중 실제 DB 오류의 전체 롤백을 검증합니다.

## 파일별 역할

| 파일 또는 디렉터리 | 역할 |
| --- | --- |
| `frontend/package.json`, `frontend/package-lock.json` | React/Vite 런타임·테스트 의존성과 고정 설치 정보 |
| `frontend/vite.config.ts`, `frontend/tsconfig.json` | 로컬 서버·API 프록시·Vitest·엄격한 TypeScript 설정 |
| `frontend/index.html`, `frontend/src/main.tsx` | 한국어 문서와 React 진입점 |
| `frontend/src/App.tsx` | 전체 화면 조정, 대화방·회의록·계정 패널, 명령과 SSE 실행 연결 |
| `frontend/src/ClassicStudio.tsx` | 설정에서 여는 기존 Planner/Reviewer 협업 도구 |
| `frontend/src/hooks/useCourtRoom.ts` | 기존 관직 API·임명·실행 계획·단일 SSE 요청 관리 |
| `frontend/src/components/CourtDrawer.tsx` | 선택한 관직 하나의 Provider·모델·역할·참여·순서 편집 |
| `frontend/src/components/PalaceInterior.tsx`, `CourtFigure.tsx`, `PalaceScene.tsx` | 직접 작성한 궁궐 도트 아트, 왕·신하 렌더링과 실제 상태 기반 배치 |
| `frontend/src/api.ts`, `frontend/src/types.ts` | FastAPI 공개 DTO와 비밀값 없는 상대 경로 HTTP 클라이언트 |
| `frontend/src/components/MessageCard.tsx` | 발화 주체·실제 모델·종료 사유·사용량·잘림 표시 |
| `frontend/src/components/SafeMarkdown.tsx` | HTML·URL 정제와 외부 이미지 요청 차단 |
| `frontend/src/royal.css`, `styles.css` | 전체 화면 궁궐·선택 패널과 기존 공용 UI 스타일 |
| `frontend/src/**/*.test.*`, `frontend/src/test/` | 화면·HTTP·Markdown 보안 모의 테스트와 설정 |
| `Dockerfile.backend` | Python 3.12·런타임 의존성·비루트 FastAPI 이미지 |
| `frontend/Dockerfile` | Node 빌드 → Nginx 정적 배포 멀티스테이지 이미지 |
| `frontend/nginx.conf` | SPA 정적 파일·/api 프록시·Docker DNS·로컬 Host 검사 |
| `frontend/.dockerignore` | 프런트엔드 빌드 문맥의 비밀값·node_modules·dist 제외 |
| `multi_ai_studio/api/container.py` | 컨테이너 전용 바인딩·frontend peer 허용·/api root_path |
| `tests/test_container_api.py` | 프록시 peer·DNS 변경·실패·위조 헤더·로컬 경계 테스트 |
| `tests/test_compose_integration.py` | 실제 Nginx/API/DB를 잇는 선택적 Mock HTTP 통합 테스트 |
| `multi_ai_studio/chatgpt/` | 공식 OAuth/OIDC·계정별 세션·DPAPI/파일 권한 저장·회전 갱신 |
| `multi_ai_studio/providers/chatgpt.py` | 구독 전용 Responses SSE·공식 모델 카탈로그 검증·완료 확인 |
| `multi_ai_studio/api/chatgpt.py`, `api/logging.py` | 계정·모델 API·loopback callback·민감 query 로그 제거 |
| `frontend/src/components/ChatGPTConnectionPanel.tsx` | 수동 로그인·계정 선택/해제·구독 확인·한도 안내 |
| `tests/test_chatgpt_*.py`, `tests/chatgpt_fakes.py` | 모의 OAuth/서명·SSE·계정 경계·실제 DB 복원 테스트 |
| `compose.yaml` | Nginx·FastAPI·PostgreSQL, 두 네트워크, 시작 의존성·Healthcheck·기존 볼륨 |
| `.env.db` | 로컬 DB 전용 설정과 비밀번호. Git 제외, AI 키 없음 |
| `environment.yml` | Python 3.12 Conda 환경과 기본 패키지 정의 |
| `requirements.txt` | AI HTTP·환경 설정·PostgreSQL·FastAPI·Uvicorn 런타임 의존성 |
| `pyproject.toml` | 패키지 정보, Python 버전 조건, setuptools 빌드 설정 |
| `.env.example` | 비밀값 없는 환경 변수 템플릿 |
| `.gitignore` | 실제 환경 파일, Python 캐시와 빌드 생성물의 Git 포함 방지 |
| `.dockerignore` | 백엔드 이미지 빌드 문맥의 비밀값·개발 생성물·프런트엔드 소스 제외 |
| `multi_ai_studio/__init__.py` | 패키지 설명과 버전 정의 |
| `multi_ai_studio/__main__.py` | `python -m multi_ai_studio` 실행 진입점 |
| `multi_ai_studio/cli.py` | 기존 CLI: 새 대화·ID 이어가기·기록 조회·스키마 초기화 |
| `multi_ai_studio/api/app.py` | 앱 팩터리와 시작 시 저장소 공유 |
| `multi_ai_studio/api/routes.py` | 상태·대화 생성/목록/기록·AI 실행 API |
| `multi_ai_studio/api/schemas.py` | 비밀값 없는 공개 요청·응답 모델 |
| `multi_ai_studio/api/errors.py` | 원본 정보 없는 안전한 API 오류 변환 |
| `multi_ai_studio/api/middleware.py` | loopback·Host·Origin 검사와 내부 예외 비노출 |
| `multi_ai_studio/api/__main__.py` | 127.0.0.1 고정 Uvicorn 서버 진입점 |
| `multi_ai_studio/config.py` | AI 설정·저장소 선택과 `.env` 읽기 |
| `multi_ai_studio/database/config.py` | 기존 `.env.db` 읽기, 접속 검증, 비밀번호 비노출 |
| `multi_ai_studio/bootstrap.py` | 에이전트별 Provider 선택, 필요한 어댑터·저장소·서비스 조립 |
| `multi_ai_studio/domain/models.py` | 메시지·대화·생성 결과와 Provider·모델 출처 모델 |
| `multi_ai_studio/domain/ports.py` | AI Provider와 대화 저장소 인터페이스 |
| `multi_ai_studio/domain/exceptions.py` | Provider 거부, 생성 실패, 대화 조회 및 버전 충돌 오류 |
| `multi_ai_studio/providers/registry.py` | 무료 Provider 정책, 등록 및 조회 |
| `multi_ai_studio/providers/mock.py` | 외부 통신 없는 Mock AI 구현 |
| `multi_ai_studio/providers/gemini.py` | Gemini REST 호출, 모델 버전 확인, 문맥 변환과 오류 처리 |
| `multi_ai_studio/providers/groq.py` | Groq Chat Completions, 모델·등급 고정, 문맥 변환과 오류 처리 |
| `multi_ai_studio/repositories/memory.py` | 기존 메모리 대화 저장소 |
| `multi_ai_studio/repositories/postgres.py` | PostgreSQL 저장·일관된 조회·버전 검사·트랜잭션 처리 |
| `multi_ai_studio/repositories/sql/001_init.sql` | 삭제 없이 생성하는 초기 스키마. 패키지 배포에도 포함 |
| `multi_ai_studio/services/conversation.py` | 순차 AI 실행, 요청 문맥 구성, 턴 단위 저장 |
| `tests/test_providers.py` | 무료 정책과 Provider 등록·조회, 결정적 Mock 응답 테스트 |
| `tests/test_repository.py` | 기록 격리·불변성·버전 충돌 테스트 |
| `tests/test_conversation.py` | 순차 실행·문맥 전달·실패 시 전체 턴 저장 취소 테스트 |
| `tests/test_config_cli.py` | 환경 설정과 네트워크 없는 CLI 실행 테스트 |
| `tests/test_gemini.py` | Gemini 요청·응답·오류·서비스·CLI 모의 테스트 |
| `tests/test_dotenv.py` | `.env` 자동 로딩·우선순위·보존·비밀값 비노출 테스트 |
| `tests/test_groq.py` | Groq 요청·응답·인증·한도·타임아웃·전환 금지 모의 테스트 |
| `tests/test_collaboration.py` | 에이전트별 설정·Gemini→Groq 협업·출처 출력·실패 시 저장 취소 테스트 |
| `tests/test_output_limits.py` | 출력 한도·종료 사유·잘림 경고·사용량·부분 응답 전달·재호출 금지 테스트 |
| `tests/test_storage_config.py` | 저장소 선택·접속 설정·오류 비노출·기록 조회 테스트 |
| `tests/test_postgres_integration.py` | 실제 DB 저장·프로세스 재실행·문맥 복원·충돌·롤백 테스트 |
| `tests/test_api.py` | Mock·모의 AI HTTP를 이용한 API와 로컬 접근·오류 검증 |
| `tests/test_api_postgres.py` | 실제 PostgreSQL의 API 기록 저장·앱 재생성·목록·연결 오류 검증 |
| `tests/fakes.py` | 요청을 기록하거나 실패를 재현하는 테스트용 Provider |
| 하위 패키지의 `__init__.py` | 패키지 경계와 모듈 설명 정의 |
| `docs/architecture.md` | 의존성 경계, 저장 동작과 향후 확장 방향 |

## 무료·구독 Provider 추가 원칙

새 어댑터는 `AIProvider` 인터페이스를 구현하고, 명시적으로 무료인 메타데이터로 등록해야 합니다. 등록소는 유료 또는 요금이 확인되지 않은 API Provider를 거부합니다. 사용자 요청으로 추가한 공식 ChatGPT 구독 경로만 별도 `chatgpt_plan` 비용 분류로 허용하며 무료 API라고 표시하지 않습니다. 유료 API 전환 옵션은 제공하지 않습니다.

무료 메타데이터는 코드에서 선언하는 계약이므로 외부 서비스의 실제 청구 조건까지 검증하지는 못합니다. 어댑터를 추가하기 전에 해당 API의 공식 무료 조건과 할당량을 확인해야 합니다. 할당량을 소진하면 실패를 반환하고, 유료 모델이나 유료 경로로 자동 전환하지 않습니다. 무료 서비스와 요금 조건은 변경될 수 있으므로 실제 연동 시 다시 확인해야 합니다.

## 구조의 한계와 다음 단계

메모리 모드의 대화는 프로세스 종료 시 사라지며, PostgreSQL 모드는 프로세스 사이에 기록과 버전을 공유합니다. 현재는 전체 대화를 읽은 뒤 요청 문맥을 선택하므로 큰 기록에 대한 페이지 조회·보존 정책은 후속 작업입니다. 이전 문맥 제한은 메시지 개수 기준이며, 입력 문맥의 토큰 수 계산이나 요약 기능은 아직 없습니다. Gemini/Groq의 출력 한도는 Provider별 설정으로 관리합니다. ChatGPT 구독 프리뷰의 지원되지 않는 출력 제한 필드는 전송하지 않습니다.

Gemini 연결은 Google 공식 [모델 문서](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite), [generateContent REST 규격](https://aistudio.google.com/api-reference/generate-content/generate-content), [API 키 문서](https://aistudio.google.com/docs/api-key), [오류 코드 문서](https://aistudio.google.com/docs/api-errors)를 참고했습니다. Groq 연결은 공식 [Quickstart](https://console.groq.com/docs/quickstart), [모델 문서](https://console.groq.com/docs/model/openai/gpt-oss-120b), [오류 문서](https://console.groq.com/docs/errors)도 참고했습니다. 두 API 모두 SDK 대신 `httpx`로 구현해 요청 형식과 재시도·전환 여부를 직접 제어합니다.

현재 Provider와 저장소 인터페이스는 동기 방식이며 FastAPI의 동기 엔드포인트가 스레드풀에서 기존 서비스를 실행합니다. 큰 부하에 대한 비동기 어댑터·연결 풀·인증·요청 제한은 후속 작업입니다. Nginx·FastAPI·PostgreSQL은 Compose로 실행하며, Kubernetes 배포 구성은 후속 단계입니다. 세부 방향은 [아키텍처 문서](docs/architecture.md)에 정리했습니다.
