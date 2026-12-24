# 아키텍처

> **2026-12-22 기준 변경 요약.** 아래 본문은 기능별 설계 기록이며, 이후 추가된 구조는 다음과 같습니다.
>
> - **DB 연결:** API의 PostgreSQL 저장소는 프로세스당 최소 2개, 최대 10개의 연결 풀을 씁니다. CLI는 작업마다 연결합니다. ([측정](../loadtest/RESULTS.md))
> - **실행 원장(스키마 v5):** 요청 ID, 실행 상태, 실행권을 PostgreSQL에서 관리해 여러 서버의 중복 실행을 막습니다. ([설계](../loadtest/DISTRIBUTED.md))
> - **스키마 초기화:** 이미 최신이면 변경 작업을 건너뜁니다. 새 서버가 시작할 때 진행 중인 쓰기와 교착하지 않게 하기 위해서입니다.
> - **OAuth 공유:** PostgreSQL 암호화 저장은 선택 기능이며 기본값은 서버별 보호 파일입니다.
> - **Kubernetes:** 로컬 kind에서 다중 인스턴스, 프로브, HPA를 검증했습니다. ([구성](../k8s/README.md)) AWS·EKS는 구현하지 않았습니다.

## 설계 목표

핵심 서비스가 특정 웹 프레임워크, AI API, 데이터베이스에 의존하지 않도록 구성합니다. Mock, 직접 연결 Gemini, Groq, ChatGPT 구독, Timely 학교 GPT·Claude·Gemini·Solar Provider와 메모리·PostgreSQL 저장소를 제공하며, 이후 연결할 기술은 인터페이스를 통해 교체합니다.

```text
React UI → Vite /api 프록시 → FastAPI routes
CLI / FastAPI routes
 └─ bootstrap / config
     └─ ConversationService
         ├─ AIProvider 인터페이스 ← MockProvider / GeminiProvider / GroqProvider
         │                        ↑ ProviderRegistry의 무료 정책
         └─ ConversationRepository 인터페이스 ← InMemoryConversationRepository / PostgresConversationRepository

domain/models: 위 구성에서 공유하는 데이터 모델
```

의존성 조립은 `bootstrap.py`가 담당합니다. 핵심 서비스는 환경 변수 읽기, 콘솔 출력, HTTP 요청 처리, SQL 실행을 직접 맡지 않습니다.

## 도메인 모델과 인터페이스

모델은 불변 데이터 클래스로 정의합니다. 메시지는 역할, 본문, 에이전트 식별자, 메시지 식별자와 UTC 생성 시각을 가집니다. 대화는 식별자, 메시지 튜플, 버전과 생성 시각으로 표현합니다. 대화 기록에 에이전트 식별자와 실제 응답의 Provider·모델명을 남겨 발화 주체와 모델 출처를 구분합니다. 새 출처 필드는 선택 사항으로 추가해 기존 모델 생성 코드를 유지합니다. 실제 어댑터는 출처를 항상 채우고 이전 테스트용 어댑터는 생략할 수 있습니다.

`AgentConfig`는 에이전트 식별자, 시스템 지침과 Provider 식별자를 묶습니다. `GenerationRequest`는 에이전트 설정과 요청 메시지를, `GenerationResult`는 응답 본문과 Provider 식별자·모델 정보를 전달합니다. `TurnResult`는 저장된 턴의 대화 식별자, 메시지와 버전을 반환합니다.

두 외부 경계를 `domain/ports.py`의 Protocol로 정의합니다.

| 인터페이스 | 책임 |
| --- | --- |
| `AIProvider` | 메타데이터 제공과 생성 요청 처리 |
| `ConversationRepository` | 대화 생성, 조회, 예상 버전을 검사한 메시지 묶음 추가 |

도메인 모델은 요청 문맥을 수정 가능한 저장소 내부 목록과 공유하지 않습니다. 저장소 조회는 불변 스냅샷을 반환합니다.

## 조선 관직 협업 계층

`domain/court.py`는 왕(사용자)과 10개 AI 관직의 경계를 정의합니다. `Appointment`는 관직 ID·Provider·모델·지침이며, `CourtConfig`는 모든 관직 임명, 선택한 관직의 실행 순서, 별도 설정 버전, `auto_summary`(기본 false)를 갖는 불변 값입니다. 모든 관직은 정확히 한 번 임명하고 참여 목록은 비어 있지 않은 중복 없는 부분집합이어야 합니다. 기본값은 모든 관직 Mock, 영의정 → 좌의정 참여입니다. 사관은 명시적 참여 또는 자동 요약 선택 시 마지막에 한 번만 실행합니다. `selected()`와 실행 계획은 같은 유효 순서를 사용합니다.

```text
CourtPanel (임명/참여/순서/계획)
  → api/court (검증 및 저장된 설정 스냅샷 선택)
      ├─ repository.get_court / save_court (낙관적 설정 버전)
      ├─ domain/court.execution_plan (부작용 없는 호출 수 계산)
      └─ build_service(provider_ids=선택한 Provider만)
          → 기존 ConversationService.run_turn(선택한 관직의 AgentConfig 목록)
              → 기존 문맥 전달·순차 실행·턴 원자 저장
```

신규 `/court` API는 기존 Planner/Reviewer 선택을 덮어쓰거나 재해석하지 않습니다. 먼저 모든 선택 Provider의 키를 검증하고 ChatGPT를 선택했을 때만 기존 브라우저 인증을 확인합니다. 미선택 관직의 어댑터·자격 증명·모델 목록·생성을 준비하지 않습니다. 같은 Provider의 여러 관직은 어댑터를 공유하지만 `AgentConfig.model_name`으로 독립 모델을 사용합니다. 직접 Gemini/Groq는 기존 허용 고정 모델 정책을 유지합니다.

`execution_plan`은 선택 AI 수와 정상 완료 시 생성 수 N을 계산하며, Mock은 외부 HTTP에서 제외합니다. ChatGPT/Timely의 생성 전 목록 조회를 관직마다 최소 1회 가산하고 Claude/Gemini의 페이지 추가 가능성을 구분합니다. 수동 목록 조회와 OAuth 갱신은 별도입니다. 모델 목록을 조회해 견적을 만들거나 실제 요금·사용량을 추정하지 않습니다.

신규 API의 설정 `version`은 메시지 턴 `version`과 독립적입니다. PUT은 현재 설정 버전으로 CAS 저장하고, 회의 POST는 `config_version`이 읽은 설정과 일치할 때만 시작합니다. 이후 임명이 바뀌어도 실행 중 회의는 이미 선택한 불변 설정을 사용합니다. 대화 메시지가 동시에 변경되면 기존 턴 저장의 버전 검사로 충돌하며 자동 AI 재실행은 없습니다.

`AgentConfig.office_name`을 응답 시 `Message.office_name`에 복사합니다. 관직 ID는 기존 `agent_id`, 실제 반환 Provider·모델은 기존 출처 필드에 보관합니다. 과거 메시지를 현재 임명에서 조인해 표시하지 않으므로 재임명 후에도 당시 관직·출처가 남습니다. 기존 메시지의 관직명은 null로 두고 Planner/Reviewer 동작과 CLI 옵션을 유지합니다.

### v2 추가 마이그레이션

`002_court.sql`은 `messages.office_name TEXT NULL`과 `court_configs(conversation_id PK/FK, version, config JSONB)`를 추가합니다. JSON에는 임명 10개·실행 순서·선택형 자동 요약 설정을 저장하며 키·계정 토큰은 포함하지 않습니다. `003_annals.sql`은 `conversations.title`과 `annals`를 추가합니다. 기존 초기화의 advisory 트랜잭션 잠금 아래 v1/v2/v3 스크립트를 멱등 적용하고 지원 버전 3을 확인합니다. 실패 시 초기화 전체를 롤백합니다. 기존 행·테이블·볼륨 삭제나 Planner/Reviewer 관직 변환은 없습니다.

관직 설정 읽기는 대화 행 `FOR SHARE`, 저장은 `FOR UPDATE`로 직렬화해 첫 저장 경쟁까지 버전으로 감지합니다. 메시지 버전은 설정 저장으로 증가시키지 않습니다. 생성 도중 DB 트랜잭션·행 잠금을 잡아두지 않습니다. 메모리 구현은 같은 계약을 `RLock`과 불변 스냅샷으로 제공합니다.

검증은 오프라인 전체 테스트와 관직 Mock/UI 테스트, 별도 일회용 PostgreSQL 테스트로 나눕니다. 일회용 테스트는 환경 파일을 읽지 않고 v1 데이터 보존, 멱등 초기화, API/저장소 재생성 후 복원 및 동시 설정 저장을 확인합니다. 운영 DB 마이그레이션·컨테이너 재시작은 이미지 재빌드와 별개로 사용자가 적용해야 합니다.

### 실록 및 대화 관리

`domain/annals.py`의 순수 함수가 이번 턴의 사관 응답을 구조화하고 신하별 의견을 원문 그대로 귀속합니다. 사관 지침은 JSON 요약·미해결 쟁점·후속 과제를 요구하며 왕의 결정을 생성하지 않습니다. 잘못된 JSON/잘린 응답은 원문 요약으로 보관하고 보정 호출하지 않습니다. `MockProvider`는 사관에게만 결정적인 JSON 연습 요약을 반환합니다.

저장소 `append_messages`가 메시지·버전·최초 로컬 제목·실록을 한 트랜잭션에 반영하므로 저장 실패 시 전부 롤백합니다. 사관 실패도 기존 전체 턴 실패 정책을 따릅니다. `annals`는 `(conversation_id, annal_id)` 복합 키, 대화별 턴 버전 유일성, 생성 시각, 구조화 JSONB를 저장합니다. 왕의 결정 편집은 해당 대화+실록 ID로 범위를 제한한 별도 PATCH입니다. 실록 없는 과거 회의의 소급 요약은 하지 않습니다.

이름 변경은 메시지 버전과 독립적으로 제목만 갱신합니다. 첫 질문의 공백 정리·80자 자르기는 AI 없이 처리하고 수동 제목을 덮어쓰지 않습니다. 삭제는 부모 대화 행을 `FOR UPDATE`로 잠근 뒤 실록 → 설정 → 메시지 → 대화를 동일 ID 조건으로 삭제합니다. 어느 단계든 실패하면 전체 롤백하며 다른 대화방을 건드리지 않습니다. 삭제와 경쟁한 회의 저장은 존재 확인에서 실패하여 대화가 부활하지 않습니다. 메모리 저장소는 같은 작업을 `RLock` 안에서 수행합니다.

궁궐 UI의 `RoomActions`는 인라인 이름 폼과 명시적 삭제 확인을, `AnnalsPanel`은 대화별 조회와 사용자 결정 기록을 제공합니다. 서버 성공 후 로컬 목록·현재 방 제목/선택을 즉시 갱신하고 삭제된 현재 방의 URL도 제거합니다. Provider·OAuth·POST SSE 실행 엔진은 재사용하며 조회/관리로 AI를 호출하지 않습니다. 운영 적용 및 검증 결과는 [annals.md](annals.md)를 참고하세요.

## 무료 Provider 정책

Provider 메타데이터의 비용 상태는 `FREE`, `PAID`, `UNKNOWN`으로 구분합니다. 등록소는 `FREE`인 Provider만 등록하고 반환합니다. 비용 상태를 생략하거나 불명으로 남긴 새 구현이 우연히 사용되지 않도록 합니다. 기본 Mock Provider는 네트워크를 사용하지 않습니다. Gemini는 `gemini-3.1-flash-lite`, Groq는 `openai/gpt-oss-120b`만 허용합니다. 외부 Provider는 실제 선택된 경우에만 한 번 등록하며 Mock은 항상 유지합니다. Groq 요청은 `on_demand`를 명시하고 다른 등급으로 자동 전환하지 않습니다. `FREE` 메타데이터는 모델의 무료 등급 지원을 의미하며 계정의 실제 결제 등급을 검증했다는 뜻은 아닙니다.

이 정책은 애플리케이션의 허용 범위를 제한하지만 외부 사업자의 요금 정보를 자동 확인하지는 않습니다. 향후 실제 API 어댑터를 추가할 때에는 다음 계약을 유지합니다.

1. 공식 문서에서 무료 모델, 엔드포인트와 할당량을 확인합니다.
2. 키와 계정의 무료 사용 조건을 확인하고 비밀값은 외부에서 주입합니다.
3. 할당량 초과와 공급자 오류를 명확히 반환합니다.
4. 유료 경로로 자동 전환하거나 무료 정책을 해제하지 않습니다.

## 설정과 Gemini 어댑터

`Settings.from_env()`는 프로젝트 루트의 `.env`를 자동으로 읽고 운영체제 환경 변수를 우선 적용합니다. 읽기만 수행하며 파일과 `os.environ`은 수정하지 않습니다. 명시적 설정 매핑은 기본적으로 파일을 읽지 않아 테스트를 격리할 수 있습니다. 두 API 키 필드는 `repr`에서 제외합니다.

`STUDIO_PLANNER_PROVIDER`와 `STUDIO_REVIEWER_PROVIDER`가 있으면 해당 값을 쓰고, 미지정·빈 값이면 `STUDIO_PROVIDER`를 사용합니다. 유효한 선택을 모두 검증하고 실제 사용하는 Provider의 키만 요구합니다. `build_agents()`는 이 선택으로 에이전트를 구성하고 `build_service()`는 필요한 어댑터만 조립합니다. 두 에이전트가 같은 Provider를 사용하면 하나의 어댑터를 공유합니다.

Gemini 어댑터는 고정된 Google Developer API의 `generateContent` 엔드포인트에 텍스트만 전송합니다. 현재 에이전트의 지침은 `systemInstruction`으로 분리합니다. 사용자 발언과 다른 에이전트의 응답은 `user` 문맥, 현재 에이전트 자신의 이전 응답은 `model` 문맥으로 변환합니다. AI 응답에는 발화 주체를 표시하고 같은 역할의 연속 메시지는 여러 `parts`로 묶습니다. 이력 창이 모델 응답부터 시작하면 해당 응답은 제공된 사용자 문맥으로 표현합니다.

API 키는 `x-goog-api-key` 헤더에만 전달합니다. `GOOGLE_API_KEY`, Vertex AI 설정, 임의 API 주소를 사용하지 않습니다. 출력은 한 후보와 `GEMINI_MAX_OUTPUT_TOKENS`(기본 2,048)로 제한하고 검색·캐시·도구를 요청하지 않습니다. 연결은 호출마다 닫고, 네트워크 작업별 타임아웃을 적용합니다. 자동 재시도·리다이렉트·모델 fallback은 수행하지 않습니다.

429, 인증·권한 오류, 타임아웃과 연결 실패는 키나 원본 오류 본문을 포함하지 않는 `ProviderResponseError` 하위 타입으로 변환합니다. 서비스는 이 안전한 오류 타입을 보존하고, 예기치 않은 오류는 기존처럼 일반 오류로 감쌉니다. 차단·빈 응답·잘못된 JSON도 저장 전에 거부하며, 응답의 생각 부분은 반환 텍스트에 포함하지 않습니다.

외부 프로젝트의 청구 등급을 API 요청으로 강제할 수는 없습니다. 실행자는 Free Tier 프로젝트의 키를 사용해야 하며, 같은 모델에 대한 유료 프로젝트 호출은 청구될 수 있습니다.

## Groq 어댑터와 응답 출처

Groq는 고정된 `https://api.groq.com/openai/v1/chat/completions` 주소로 Bearer 인증 헤더, 허용된 모델과 대화 메시지를 전달합니다. 시스템 지침은 현재 에이전트의 것만 사용하며, 다른 AI의 응답은 발화 주체·Provider·모델 표식이 붙은 `user` 문맥으로, 자신의 과거 답변은 `assistant`로 변환합니다. 잘린 기록의 첫 답변은 제공된 사용자 문맥으로 표현합니다.

GPT-OSS의 공식 지원 옵션인 `include_reasoning=false`를 사용하며 추론 본문은 출력하지 않습니다. 요청은 `on_demand`, 한 후보, 비스트리밍이며 `GROQ_MAX_COMPLETION_TOKENS`(기본 2,048)로 completion 한도를 지정합니다. 도구·검색·자동 재시도·리다이렉트·모델 및 서비스 등급 전환은 사용하지 않습니다. Gemini와 동일한 애플리케이션 오류 타입으로 인증·429·타임아웃·연결·잘못된 응답을 변환합니다.

Provider 메타데이터는 요청 모델을, 생성 결과는 응답의 모델 정보를 전달합니다. Gemini의 `modelVersion`은 요청 모델 또는 그 버전인지 확인하고, Groq 응답의 `model`은 요청 모델과 일치해야 합니다. 응답에서 모델 필드가 빠지면 요청 모델로 보완합니다. 서비스는 Provider 식별자도 일치하는지 검사한 뒤 메시지에 출처를 저장하고 CLI가 이를 출력합니다. 모델 출처만 표시하며 키·헤더·원본 오류 응답은 출력하지 않습니다.

## 종료 사유와 생성 한도

`GenerationResult`와 저장되는 `Message`는 `finish_reason`, `output_token_limit`, 선택적 Groq 사용량(`completion_tokens`, `reasoning_tokens`)을 보존합니다. `is_truncated`는 `length` 또는 `MAX_TOKENS`인지로 결정하며 토큰 수나 문장 부호로 추측하지 않습니다. 없는 종료 사유와 사용량은 알 수 없는 값으로 남깁니다.

두 Provider는 설정된 토큰 한도를 요청과 결과 메타데이터에 동일하게 적용합니다. 현재 허용 모델의 공식 출력 최대값에 맞춰 설정과 어댑터 양쪽에서 정수 1~65,536을 검증합니다. 실제 사용량은 Groq 응답에 있을 때만 읽고, 추론 본문은 저장·출력하지 않습니다. 이 한도 검사는 계정별 무료 할당량을 확인하는 기능이 아닙니다.

부분 본문이 있으면 잘림 표시와 함께 턴을 원자 저장하고 CLI에서 경고합니다. 후속 Provider의 요청에는 이전 답변이 잘렸다는 문맥 표식을 넣습니다. `length`/`MAX_TOKENS`인데 본문이 전혀 없으면 안전한 `ProviderOutputLimitError`를 전달하고 기존 실패 원칙대로 이번 턴을 저장하지 않습니다. 정상·잘림 응답 어느 경우에도 자동 재시도·자동 이어 쓰기·다른 모델 전환은 하지 않습니다.

CLI는 종료 사유와 요청 한도를 항상 표시하고, API가 준 사용량은 선택적으로 표시합니다. 부분 응답은 성공 코드 0과 경고, 본문 없는 한도 오류는 코드 1을 반환합니다. 키·헤더·원본 오류 본문은 출력하지 않습니다.

## 한 턴의 처리와 문맥 전달

기본 에이전트는 `planner`, `reviewer` 순서로 실행됩니다. 서로 다른 Provider여도 같은 도메인 메시지 튜플을 사용하므로 Planner의 전체 응답과 이전 대화가 Reviewer에게 전달됩니다.

1. 저장소에서 대화 스냅샷과 현재 버전을 읽습니다.
2. 이번 사용자 메시지를 만들고, 설정한 개수만큼 최근 대화 기록을 선택합니다.
3. 첫 번째 에이전트의 시스템 지침, 최근 기록과 이번 사용자 메시지로 요청을 만듭니다.
4. 응답을 임시 목록에 추가합니다.
5. 다음 에이전트는 자신의 시스템 지침, 동일한 최근 기록, 이번 사용자 메시지와 앞선 에이전트 응답을 전달받습니다.
6. 모든 에이전트가 성공하면 이번 사용자 메시지와 응답들을 한 번에 저장합니다.

각 에이전트의 시스템 지침은 해당 요청에만 사용하고 대화 기록에는 저장하지 않습니다. 요청용 문맥 제한은 기본 50개인 과거 메시지에 적용하며, 저장된 전체 기록을 삭제하는 보존 정책은 아닙니다. 이번 사용자 메시지와 같은 턴의 선행 응답은 별도로 전달합니다. 에이전트 구성을 늘릴 때에는 별도의 입력 문맥 토큰 예산 정책이 필요합니다. 출력 생성 한도는 위 Provider별 설정에서 관리합니다.

## 실패와 동시성

생성 중 하나라도 실패하면 이번 턴의 사용자 메시지와 AI 응답은 저장하지 않습니다. 이전에 저장된 턴은 보존됩니다. 이는 로컬 기록 저장에 대한 원자성을 뜻하며, 이미 실행한 외부 AI 요청의 취소나 외부 서비스의 사용량 복구까지 보장하지 않습니다.

메모리 저장소는 `RLock`으로 자신의 상태 변경을 보호하고, `append_messages`에 전달한 예상 버전이 현재 버전과 일치할 때만 메시지 묶음을 저장합니다. 생성 중 다른 요청이 같은 대화를 먼저 변경했다면 오래된 결과를 덮어쓰지 않고 충돌로 처리합니다. 자동 재시도는 실제 AI 요청을 중복 실행할 수 있으므로 이후 별도로 정책을 정해야 합니다.

메모리 잠금은 한 프로세스의 상태만 보호합니다. PostgreSQL 모드는 공유 DB의 대화 행 잠금과 버전 검사를 사용하며 프로그램 재실행 후에도 기록을 복원합니다. 두 모드 모두 생성 실패 시 이번 턴을 저장하지 않으며 자동 AI 재호출은 하지 않습니다.

## FastAPI 로컬 백엔드

`api/app.py`는 앱 팩터리와 lifespan에서 저장소를 한 번 준비합니다. 메모리 저장소도 요청 간 공유하며 PostgreSQL 어댑터는 기존 연결·스키마 설정을 사용합니다. 서버 시작 시에는 AI 키를 요구하거나 Provider를 호출하지 않습니다. 동기 저장소 초기화는 스레드풀에서 수행하고, 동기 라우터는 FastAPI 스레드풀에서 기존 대화 서비스를 호출해 이벤트 루프를 막지 않습니다.

`api/schemas.py`의 공개 Pydantic 모델은 도메인·환경 설정 모델과 분리합니다. 요청의 개별 Provider, 요청 전역 Provider, 서버의 개별·전역 설정 순서로 불변 Settings 복사본을 구성하며 서비스·Provider만 요청별로 조립합니다. 저장소는 같은 앱 인스턴스를 계속 사용합니다. single 모드의 사용하지 않는 Reviewer는 설정·키 요구 대상에서 제외합니다.

라우터는 상태, 대화 생성·페이지 목록·전체 기록, 기존 ID에 질문/협업 실행을 제공합니다. 목록은 ConversationSummary로 본문 없이 생성 시각과 메시지 수를 반환합니다. PostgreSQL은 한 SQL 문장의 스냅샷에서 요약을 읽고 메모리 저장소는 RLock 아래 정렬·페이지 조회합니다. 기존 CLI 동작과 DB 스키마를 유지합니다.

진입점은 Uvicorn을 127.0.0.1과 단일 worker로 실행하고 proxy_headers를 끕니다. ASGI 미들웨어는 실제 loopback peer, 로컬 Host와 같은 Origin을 검사합니다. CORS·외부 호스트 설정·외부 배포용 인증은 제공하지 않는 로컬 개발 범위입니다. Swagger는 /docs, OpenAPI는 /openapi.json에 제공합니다.

API 오류는 404·409·422·429·502·503·504 등 명시한 상태와 고정 메시지로 변환합니다. 입력 검증에서 원문 입력값과 알 수 없는 필드명을 반사하지 않으며, 설정·API 키·비밀번호·접속 문자열·원본 예외를 응답에 넣지 않습니다. 예기치 않은 예외도 원본 로그나 traceback을 출력하지 않고 500으로 처리합니다. AI 호출과 트랜잭션 재시도는 하지 않습니다.

## React 프런트엔드

`frontend/`의 React/TypeScript 화면은 FastAPI의 공개 DTO만 사용합니다. API 키·DB 설정·대화 문맥 조립은 백엔드에 두고, 브라우저는 질문·명시적으로 선택한 두 Provider만 전송합니다. Planner/Reviewer 모두 새 페이지의 기본값은 Mock입니다. GPT-OSS 선택은 Groq Provider ID로 매핑합니다.

```text
브라우저 (127.0.0.1:5173)
  └─ /api/* → Vite loopback 프록시 (Host/Origin 보존)
       └─ FastAPI (127.0.0.1:8000) → 기존 서비스/Provider/저장소
```

프록시는 /api 접두사만 제거하고 같은 로컬 호스트로 연결합니다. changeOrigin은 false이며 FastAPI의 동일 출처 검사나 CORS를 완화하지 않습니다. 포트만 서버 측 STUDIO_API_PORT로 지정할 수 있고 외부 대상 URL 설정은 없습니다. Vite는 frontend를 파일 접근 경계로 사용하며 루트 .env를 불러오지 않습니다. 개발·미리보기 모두 loopback 주소와 고정 포트로 시작합니다.

대화 목록은 20개씩 읽고 선택한 ID를 URL에 남겨 새로고침 시 서버에서 복원합니다. 모델 선택은 과거 기록과 독립적입니다. 전송 중 UI와 동기 참조 잠금으로 중복 POST를 막습니다. 성공한 턴은 반환된 응답을 즉시 표시한 후 서버의 전체 기록으로 교체하므로, 후속 읽기 실패로 답변이 사라지지 않습니다. 오류 입력은 보존하며 자동 AI 재요청은 없습니다. 저장 여부가 불확실하면 읽기 전용 새로고침으로 확인합니다.

답변 본문은 react-markdown, GFM, rehype-sanitize로 렌더링하고 raw HTML을 허용하지 않습니다. HTTP(S)/문서 내 앵커 이외의 링크를 막고 외부 이미지는 텍스트로 대체합니다. 메타데이터·오류·사용자 질문은 React 텍스트로 출력합니다. 종료 사유에 따른 서버 is_truncated 값을 표시하고 없는 토큰 사용량은 미제공으로 유지합니다.

## PostgreSQL 실행 환경과 영구 저장

`compose.yaml`의 PostgreSQL 서비스는 공식 `postgres:16` 이미지를 사용하며 Nginx·FastAPI와 함께 실행하거나 단독 실행할 수 있습니다. 호스트 포트는 `127.0.0.1:${POSTGRES_PORT:-5432}`에 바인딩하고 `postgres_data` Named Volume을 `/var/lib/postgresql/data`에 연결합니다. 프로젝트 이름과 볼륨의 명시적 name을 고정해 실제 볼륨 이름은 `multi-ai-studio_postgres_data`로 유지합니다. Healthcheck는 컨테이너 환경 변수로 `pg_isready`를 실행합니다.

DB 전용 `.env.db`는 Compose 변수 치환에 사용하며 Git과 Docker 빌드 문맥에서 제외됩니다. 컨테이너 환경에는 DB·사용자·비밀번호만 명시적으로 전달하고 AI API 키나 AI용 `.env`는 주입하지 않습니다. 기존 `.env`와 `.env.db`는 읽기만 하며 수정하지 않습니다. DB 접속은 운영체제 `POSTGRES_*` 값이 `.env.db`보다 우선하고, 비밀번호는 설정 객체의 repr과 오류 메시지에서 제외합니다.

`STUDIO_STORAGE`에 따라 기존 메모리 또는 PostgreSQL 어댑터를 선택합니다. `psycopg[binary]`를 사용하며 CLI의 연결은 작업 단위로 생성하고 닫으며 API는 연결 풀을 사용합니다. `--conversation-id`는 저장된 대화를 복원한 뒤 기존 서비스에 전달하므로 에이전트별 Provider를 바꿔도 과거 문맥을 사용할 수 있습니다. `--show-history`와 `--init-db`는 AI Provider를 생성하지 않습니다.

`repositories/sql/001_init.sql`은 `schema_migrations`, `conversations`, `messages`를 생성합니다. 기본 네임스페이스는 `studio`이며 순서·턴 버전·질문/답변 역할·Provider·모델·종료 사유·토큰 수·UTC 생성 시각을 저장합니다. SQL은 값 바인딩과 Identifier 인용을 사용합니다. 초기화는 짧은 advisory 트랜잭션 잠금으로 직렬화하고 후속 v2/v3의 CREATE/ADD COLUMN IF NOT EXISTS와 버전 행 삽입을 함께 수행합니다. 마이그레이션은 기존 테이블·행·볼륨을 삭제하지 않습니다.

조회는 대화 행의 FOR SHARE 잠금 아래 버전과 정렬된 메시지를 읽어 일관된 스냅샷을 만듭니다. 저장은 FOR UPDATE 잠금 아래 예상 버전을 확인하고 이번 턴의 메시지를 모두 삽입한 뒤 버전을 증가시켜 한 번에 커밋합니다. 생성 중에는 DB 잠금을 보유하지 않습니다. 충돌은 ConversationConflictError, 연결 오류는 StorageConnectionError, SQL·트랜잭션 오류는 StorageTransactionError로 변환하며 원본 접속 문자열·SQL 오류를 출력하지 않습니다. 예외 시 롤백하고 자동 재시도는 하지 않습니다. 연결 유실로 커밋 상태가 불명확하면 기록을 다시 확인해야 합니다. 전체 기록 조회의 페이지 처리와 보존 기간은 후속 과제입니다.

## Docker Compose 3-Tier

```mermaid
flowchart LR
    Browser["브라우저 · 127.0.0.1:18080"] --> Web["frontend · Nginx :8080"]
    Web -->|"/api/* · web network"| API["backend · FastAPI :8000"]
    API -->|"data network"| DB["postgres · PostgreSQL 16 :5432"]
    DB --> Volume[("multi-ai-studio_postgres_data")]
    Local["기존 Conda CLI / 로컬 API"] -->|"127.0.0.1:5432"| DB
```

두 Docker bridge 네트워크로 웹/API와 API/DB 연결을 나눕니다. frontend는 web, postgres는 data, backend는 두 네트워크에 속합니다. backend의 호스트 포트는 게시하지 않고 웹·개발용 DB 포트만 127.0.0.1에 바인딩합니다. bridge는 서비스 간 이름 기반 통신을 제공하며 인터넷 송신 차단 네트워크는 아닙니다. 기존 localhost DB 개발 접속과 무료 AI API 송신을 유지합니다.

Dockerfile.backend는 Python 3.12 런타임과 명시적인 requirements/source 복사로 비루트 이미지를 만듭니다. frontend/Dockerfile은 Node 24에서 npm ci와 TypeScript/Vite 빌드를 수행한 뒤 Nginx 공식 이미지에 dist와 설정만 추가합니다. Node·node_modules·원본 React 소스는 최종 웹 이미지로 복사하지 않습니다. 앱 컨테이너는 읽기 전용 루트와 /tmp tmpfs로 실행합니다.

Nginx는 정적 파일과 SPA fallback을 제공하며 /api/ 접두사를 제거해 backend:8000으로 전달합니다. API 경로의 오류는 SPA HTML로 바꾸지 않습니다. Host/Origin은 그대로 유지하고 전달 신원 헤더는 제거하며 API 재시도는 끕니다. Docker 내장 DNS resolver와 upstream resolve로 backend 주소 변경을 반영합니다. 웹 Healthcheck는 자체 /healthz와 DB 연결을 포함한 /api/health를 모두 확인합니다.

api/container.py만 내부 0.0.0.0 바인딩과 명시적인 frontend proxy host를 선택합니다. 미들웨어는 loopback 또는 Docker DNS의 frontend 주소와 일치하는 실제 peer만 받으며, DNS 실패는 거부합니다. 사설 IP 대역 전체나 X-Forwarded-For를 신뢰하지 않습니다. Host와 Origin의 로컬·동일 출처 검사는 두 진입점 모두 동일하며 CORS를 완화하지 않습니다. Uvicorn root_path=/api로 Swagger 경로를 맞추고 proxy_headers는 끕니다. 기존 api.__main__은 127.0.0.1과 기본 미들웨어 설정을 그대로 유지합니다.

Compose는 호스트의 .env와 .env.db를 변수 치환에만 사용하고 서비스별 허용 변수만 주입합니다. AI 키는 backend에만, DB 접속 정보는 backend와 postgres에만 전달합니다. 빌드 인자·이미지 환경 변수에는 넣지 않습니다. 두 빌드 문맥의 .dockerignore와 명시적 COPY로 실제 환경 파일·Git·캐시를 제외합니다. 기존 환경 파일은 수정하지 않습니다.

postgres의 healthy 조건 뒤 backend를, backend의 healthy 조건 뒤 frontend를 시작합니다. DB는 기존 multi-ai-studio_postgres_data 볼륨을 같은 경로에 연결하고 추가 방식의 스키마 초기화만 수행합니다. 시작 의존성은 실행 중의 장애 복구 정책과 별개입니다. 기본 Provider는 Compose에서도 Mock이며 실제 모델은 명시적인 사용자 요청으로 선택합니다.

Kubernetes 구성은 [k8s/README.md](../k8s/README.md)에 있으며 외부 배포 인증·HTTPS는 후속 단계입니다. 현재 구성은 로컬 포트만 게시하는 개발·포트폴리오 범위입니다.

## ChatGPT 공식 구독 OAuth

`chatgpt/`는 공식 SIWC public-client 등록, 계정 세션, 보호된 파일 저장과 HTTP/OIDC 검증을 담당합니다. 첫 등록은 dynamic client로 시작하지만 발급된 client ID와 검증한 issuer/subject를 별도 계정 레코드에 저장합니다. UUID 기반 host ID를 첫 로그인 전에 생성해 로컬 런타임 수명 동안 재사용합니다. 기존 Provider에는 영향을 주지 않으며 ChatGPT만 별도 chatgpt_plan 비용 분류를 사용합니다.

```mermaid
sequenceDiagram
    participant U as 사용자 브라우저
    participant B as 로컬 FastAPI
    participant O as OpenAI OAuth/OIDC
    participant V as 백엔드 인증 저장소
    U->>B: 연결 시작
    B->>V: 안정적인 host ID 준비
    B-->>U: 일회성 로컬 authorize 경로·HttpOnly 시도 쿠키
    U->>O: 사용자가 직접 로그인·동의
    O-->>B: loopback callback의 code/state/client ID
    B->>O: PKCE 코드 교환·공식 JWKS 조회
    B->>B: 서명·issuer·audience·expiry·nonce·계정 일치 검증
    B->>V: 계정별 토큰 원자 저장
    B-->>U: OpenAI 토큰 없는 앱 세션·연결 상태
```

로그인 시도는 10분·일회성 state/nonce/PKCE와 앱의 pre-login 쿠키에 묶고 callback 오류·재사용·계정 혼합을 거부합니다. 서명은 PyJWT/cryptography로 OpenAI의 공개 JWKS와 RS256을 검증합니다. discovery와 토큰·모델·추론 URL은 공식 HTTPS 경로로 고정하며 리다이렉트·자동 HTTP 재시도·클라이언트 비밀값을 사용하지 않습니다. 보관한 ID token을 브라우저의 로그인 hint로 보내지 않는 공식 account-selector 경로를 선택했습니다.

검증된 계정에 대해서만 별도 앱 HttpOnly 세션을 만들고 서버에는 그 세션 값의 해시와 허용 계정 집합만 저장합니다. 이 쿠키는 ChatGPT 웹의 쿠키가 아닙니다. 웹의 모델 조회·생성·확인·전환·해제는 해당 브라우저가 인증한 계정으로 제한합니다. 기존 대화 API 전체를 다중 사용자 제품으로 바꾼 것은 아니며 로컬 단일 사용자 개발 범위를 유지합니다.

Windows의 토큰 파일은 현재 사용자 DPAPI로 암호화하고, Linux 컨테이너는 backend 전용 Named Volume과 디렉터리 0700/파일 0600으로 보호합니다. Linux 파일은 별도 암호화 없이 권한으로 보호하는 공식 로컬 저장 방식입니다. 파일 잠금 아래 토큰·scope·만료와 회전 refresh token을 한 번에 바꿉니다. 임시 네트워크 오류는 자격 증명을 유지하고 확인된 폐기/만료 오류만 토큰을 지웁니다. 연결 해제는 공식 revocation을 시도하고 로컬 토큰·앱 세션 접근 권한을 제거하지만 등록 매핑과 host ID는 유지합니다.

크레딧 구매·자동 충전·API 키 결제 경로는 없습니다. ChatGPT 측의 앱별 크레딧 허용 설정은 공식 조회/변경 API가 문서화돼 있지 않으므로 사용자가 설정에서 끈 뒤 별도 확인을 완료해야 생성할 수 있습니다. 이 확인은 외부 설정을 검증하는 증명이 아니며 계정 설정의 변경 여부까지 보장하지 않습니다.

모델은 계정의 OAuth token으로 공식 /v1/models 응답 중 visibility=list만 표시합니다. 각 ChatGPT 에이전트에 선택한 slug를 AgentConfig.model_name으로 넘기고 같은 access grant로 모델을 다시 확인한 뒤 /v1/responses를 호출합니다. instructions와 전체 필요한 input 문맥을 보내며 store=false/stream=true를 고정합니다. 지원되지 않는 max_output_tokens·previous_response_id 등은 생략합니다. 완료 이벤트까지 성공해야 전체 턴을 저장하고, 중단/미완료/늦은 한도 오류는 부분 답변을 저장하지 않습니다.

Compose의 기존 DB 볼륨은 유지하며 새 multi-ai-studio_chatgpt_auth 볼륨은 backend만 마운트합니다. Nginx는 /auth/ loopback callback을 프록시하고 callback query를 로그에서 제외합니다. Uvicorn 접근 로그도 query를 제거합니다. 실제 로그인·계정별 모델 접근은 사용자가 직접 확인하고 자동 테스트는 임시 저장소·시험 서명·HTTPX MockTransport만 사용합니다.

## Timely 학교 GPT·Claude

`timely.py`의 `TimelyProvider`(ID `timely`)는 OpenAI Responses, `timely_claude.py`의 `TimelyClaudeProvider`(ID `timely_claude`)는 Anthropic Messages를 구현합니다. Claude 어댑터는 기존 Timely의 키·타임아웃 검증, HTTP 오류 처리, 모델 ID 검증, 출처·잘림 표시를 포함한 문맥 변환을 재사용하고 프로토콜별 경로·헤더·본문·파싱만 분리합니다. 외부 SDK나 추가 의존성은 도입하지 않습니다.

| 경계 | 학교 GPT | 학교 Claude |
| --- | --- | --- |
| 고정 Base URL | `https://hello.timelyai.io/api/v2/chat/direct/openai/v1` | `https://hello.timelyai.io/api/v2/chat/direct/anthropic` |
| 인증 | `Authorization: Bearer TIMELY_API_KEY` | 같은 키의 `x-api-key`, `anthropic-version: 2023-06-01` |
| 공식 경로 | `GET /models`, `POST /responses` | `GET /v1/models`, `POST /v1/messages` |
| 로컬 카탈로그 | `/providers/timely/models` | `/providers/timely_claude/models` |
| 모델 기본값 | `TIMELY_MODEL` 또는 명시적 선택 | `TIMELY_CLAUDE_MODEL` 또는 명시적 선택 |
| 요청 | `instructions`, `input`, `store=false`, `stream=false` | `system`, `messages`, 필수 `max_tokens`, `stream=false` |
| 출력 예산 | 미지정 | `TIMELY_CLAUDE_MAX_TOKENS`(기본 2048, 앱 범위 1..65536) |

키는 하나의 backend 전용 `TIMELY_API_KEY`, 네트워크 작업별 타임아웃은 `TIMELY_TIMEOUT_SECONDS`를 공유합니다. UI의 GPT·Claude 모델 목록/오류/로딩 및 Planner/Reviewer 선택은 분리하며 수동 조회만 허용합니다. API 모델 override를 `AgentConfig.model_name`으로 넘겨 두 에이전트가 독립적으로 선택합니다. 카탈로그 응답은 `Cache-Control: no-store`이고 생성 직전 같은 키의 공식 목록으로 재검증합니다. Claude 목록은 순차 페이지 조회(최대 20페이지)를 하되 순환·잘못된 커서를 거부하고 불완전한 목록을 성공으로 반환하지 않습니다.

Claude 문맥은 자신의 과거 답변을 assistant, 다른 에이전트의 답변을 출처가 있는 user로 전달하고 같은 역할은 합칩니다. 기록 창이 assistant로 시작하면 첫 항목을 user 문맥으로 변환해 prefill로 해석하지 않도록 하며 마지막 항목은 user여야 합니다. 최근 대화·이번 질문·현재 Planner 응답은 기존 서비스 실행 순서로 전달합니다. 원격 대화 ID나 도구/MCP/이미지/thinking 설정 없이 기존 텍스트 협업만 지원합니다.

Claude의 비어 있지 않은 text만 본문에 기록하고 thinking/redacted_thinking은 제외합니다. 응답 모델명은 공식 Timely 보장에 따라 요청 모델명과 정확히 같아야 합니다. `end_turn`/`stop_sequence`는 정상, `max_tokens`+본문은 잘림으로 표시하며 원본 사유·요청 한도를 보존합니다. 빈 잘림·거절·도구·pause·비정상 응답은 오류입니다. `input_tokens`/`output_tokens`는 기존 prompt/completion 필드로 옮깁니다. `output_tokens`에는 thinking이 포함될 수 있으며 별도 thinking 카운터는 가정하지 않아 reasoning 필드는 null입니다. 캐시 토큰 합계·미제공 카운터·요금을 추정하지 않습니다. `Message`/`GenerationResult`의 잘림 판정에 소문자 `max_tokens`를 추가해 API·CLI·UI·다른 에이전트 문맥에서 같은 의미를 유지합니다.

둘 다 Registry의 명시적인 **`school_quota`** 분류이며 무료 Provider로 분류하지 않습니다. 학교 키에 연결된 스페이스/유저 크레딧 차감 가능성을 안내하고 무료·무제한을 보장하지 않습니다. `httpx`의 자동 재시도·리다이렉트·환경 프록시를 사용하지 않으며 인증·한도·타임아웃·응답 오류는 원문을 숨긴 기존 도메인 오류로 변환합니다. 다른 Provider/모델·결제로의 fallback이나 자동 이어 쓰기는 없습니다. 실패하면 기존 원자 저장 경계에서 이번 질문과 모든 답변을 저장하지 않지만 이미 쓴 원격 크레딧은 되돌릴 수 없습니다.

Compose에는 Claude 모델/출력 한도 두 런타임 변수만 backend에 추가합니다. 기존 DB·OAuth 볼륨, 네트워크·보안 설정과 키의 backend 전용 경계를 유지하며 DB 마이그레이션은 필요하지 않습니다. 이미지 재빌드와 런타임 컨테이너 재생성을 분리하고 후자와 DB/Compose 통합 테스트는 사용자가 수행합니다.

공식 근거: Timely [OpenAI](https://timely-hub.github.io/timely-manual/api/integrations/openai-sdk/)·[Anthropic](https://timely-hub.github.io/timely-manual/api/integrations/anthropic-sdk/), Anthropic [Models](https://platform.claude.com/docs/en/api/models/list)·[Messages](https://platform.claude.com/docs/en/api/messages/create).

## Timely 학교 Gemini·Solar 확장

`TimelyGeminiProvider`(`timely_gemini`)와 `TimelySolarProvider`(`timely_solar`)는 기존 `TimelyProvider`의 HTTP/인증 키 검증/모델 선택 재검사/문맥 변환을 재사용합니다. 직접 연결 `GeminiProvider`의 무료 모델 제한은 변경하지 않습니다. 새 SDK나 의존성, 도메인 필드, DB 테이블·스키마 마이그레이션은 필요하지 않습니다.

| 경계 | 학교 Gemini | 학교 Solar |
| --- | --- | --- |
| 고정 Base URL | `https://hello.timelyai.io/api/v2/chat/direct/google` | `https://hello.timelyai.io/api/v2/chat/direct/upstage/v1` |
| 인증 | `x-goog-api-key` | Bearer |
| 원격 경로 | `/v1beta/models`, `/v1beta/models/{id}:generateContent` | `/models`, `/chat/completions` |
| 로컬 카탈로그 | `/providers/timely_gemini/models` | `/providers/timely_solar/models` |
| 시스템/문맥 | `systemInstruction`, `contents`의 user/model | system 메시지, `messages`의 user/assistant |
| 예산 | `TIMELY_GEMINI_MAX_OUTPUT_TOKENS` → `generationConfig.maxOutputTokens` | `TIMELY_SOLAR_MAX_TOKENS` → `max_tokens` |
| 사용량 | prompt/candidates/thoughts TokenCount | prompt/completion tokens, 선택적 completion_tokens_details.reasoning_tokens |
| 정상/잘림 | `STOP` / `MAX_TOKENS` | `stop` / `length` |

키와 타임아웃은 기존 backend 전용 `TIMELY_API_KEY`와 `TIMELY_TIMEOUT_SECONDS`를 공유합니다. 기본 모델은 없으며 CLI의 `TIMELY_GEMINI_MODEL`/`TIMELY_SOLAR_MODEL` 또는 에이전트별 명시적 선택을 사용합니다. 각 예산 기본값은 2048, 앱 검증 범위는 정수 1..65536이고 실제 모델의 한도는 서버가 검증합니다. Gemini 모델 목록은 `models/<id>`를 `<id>`로 정규화하고 경로용 ID를 제한하며 `supportedGenerationMethods`가 있으면 generateContent 모델만 표시합니다. nextPageToken은 URL 인코딩 후 고정 목록 경로에만 적용하고 최대 20페이지/순환 탐지로 불완전한 목록을 성공 처리하지 않습니다.

생성 직전 해당 Provider의 목록을 같은 키로 재확인하며 외부 생성 요청은 최대 한 번입니다. 첫 과거 assistant 문맥은 user로 변환하고 Gemini는 연속 역할의 parts를 병합합니다. 자신의 과거 답변과 다른 에이전트의 출처·잘림 표시, 현재 Planner 응답, 후속 질문은 기존 서비스 흐름으로 보존합니다. 텍스트 전용 요청이며 도구·이미지·파일·추론 설정은 추가하지 않습니다. 반환된 모델명은 같은 ID 또는 그 ID의 버전 접미사만 허용합니다. thinking/추론 본문·서명은 보관하지 않고 제공된 카운터만 기존 메타데이터에 매핑합니다. 총량·캐시·누락된 토큰·요금은 추정하지 않습니다.

두 새 ID도 Registry의 명시적인 `school_quota` 경로이며 무료 분류가 아닙니다. 기존 안전한 인증/429/타임아웃/응답 오류 변환과 자동 재시도·리다이렉트·환경 프록시·fallback 금지를 따릅니다. 본문이 있는 토큰 한도 종료는 기존 잘림 표시, 빈 잘림은 ProviderOutputLimitError, 안전 차단·거절·도구·비정상 응답은 턴 전체 미저장입니다. 원격 오류 원문·키는 노출하지 않습니다.

UI에는 기존 Provider 선택 상자와 같은 클래스/배치의 수동 목록·에이전트별 모델 선택만 추가합니다. 두 새 패널은 `useTimelyCatalog`와 `TimelyModelPanel`을 공유하되 훅 인스턴스별로 목록·오류·로딩·잠금·두 에이전트 선택을 분리합니다. 기존 GPT/Claude/OAuth UI는 교체하지 않습니다. 자동 useEffect 조회가 없고 미선택·빈 목록·조회 중에는 실행하지 않으며 재조회는 해당 가족의 선택만 지웁니다. 디자인·CSS는 변경하지 않습니다.

Compose에는 Gemini/Solar의 모델·예산 네 환경 변수만 backend 런타임에 추가합니다. 기존 DB·OAuth 볼륨·네트워크·권한·키 전달 경계를 유지하며 빌드에 비밀값을 넣지 않습니다. 이미지 빌드만 수행하고 DB/Compose 통합 실행과 컨테이너 재생성은 사용자가 직접 진행합니다. 공식 근거: Timely [Gemini](https://timely-hub.github.io/timely-manual/api/integrations/gemini-sdk/)·[Solar](https://timely-hub.github.io/timely-manual/api/integrations/solar/)·[모델 목록](https://timely-hub.github.io/timely-manual/api/getting-started/models/).

## OpenCode 프로젝트 권한

`opencode.json`의 V2 `permissions`는 기본 셸 승인 후 정확한 안전 조회 명령만 allow로 덮습니다. 넓은 Git 접두사나 인자 와일드카드를 사용하지 않습니다. 기존 환경 파일 read/edit deny 및 템플릿 예외를 유지합니다. 정적 테스트는 마지막 일치 규칙과 명령별 결과를 확인하며 실제 셸 스캐너·저장 승인·전역/에이전트 설정까지 검증했다고 주장하지 않습니다.

## 테스트 경계

컨테이너 프록시 테스트는 DNS 일치·주소 변경·실패·위조 전달 헤더 차단과 기존 로컬 제한을 확인합니다. 별도 opt-in Compose HTTP 테스트는 실제 Nginx 정적 파일·Swagger·API 프록시·Mock 협업·PostgreSQL 저장·문맥 이어가기를 검증하며 AI Provider를 명시적으로 Mock으로 고정합니다. 확인용 대화는 보존하고 기존 데이터는 삭제하지 않습니다.

Timely GPT/Claude/Gemini/Solar 단위·API 테스트는 실제 어댑터와 HTTPX MockTransport를 사용해 프로토콜·모델 선택·사용량·문맥·양방향 협업·오류 및 재시도 금지를 검증합니다. `test_timely_postgres.py`는 opt-in 새 UUID 스키마에서 모의 AI 응답의 실제 DB 저장·앱 재생성 복원·후속 문맥·각 Reviewer 실패 시 미저장을 검사하고 자신이 생성한 스키마만 정리합니다. Compose 테스트는 네 Timely 카탈로그 경로/Provider enum/UI 번들 계약만 조회하며 실제 학교 키가 있을 수 있는 모델 조회·생성 경로를 호출하지 않습니다. `tests.run_offline`은 실제 프로젝트 환경 파일 접근·실제 HTTP를 차단하고 모든 DB/Compose opt-in 테스트를 건너뜁니다. 실제 학교 계정 사용 가능 여부는 사용자 수동 확인 범위입니다.

일반 테스트는 표준 라이브러리 `unittest`와 TestClient를 사용하며 Provider와 저장소를 주입해 외부 AI I/O 없이 실행합니다. 무료 정책과 오류, 순차 실행 시 문맥 전달, 대화별 격리, 불변 조회 결과, 버전 충돌과 실패 시 원자 저장을 검증합니다. Gemini·Groq는 `httpx.MockTransport`와 소켓 차단으로 요청 형식과 오류를 검증하고, 설정 테스트는 임시 `.env`로 실제 비밀값과 격리합니다. 협업 테스트는 두 실제 어댑터에 모의 HTTP 전송을 주입해 실행 순서·전체 문맥·후속 턴·출처 표시·대화 격리·실패 시 저장 취소·전환 및 재시도 금지를 확인합니다. 출력 한도 테스트는 부분/빈 응답, 종료 사유와 사용량 보존, CLI 표시와 호출 횟수까지 확인합니다. 실제 Gemini·Groq 호출은 사용자가 직접 수행합니다. PostgreSQL 통합 테스트는 opt-in으로 실행하며 독점 생성한 UUID 테스트 스키마만 정리합니다. 기존 데이터를 보존하면서 모든 필드 복원·동시 쓰기·실제 트랜잭션 롤백·별도 CLI 프로세스 재실행·다른 Provider 문맥 전달을 확인합니다. FastAPI 테스트는 HTTP 계층의 Provider 우선순위·계속 대화·페이지 목록·검증·예외·로컬 접근을 검증하며, API/PostgreSQL 테스트는 별도 새 스키마에서 앱 재생성 뒤 기록을 확인합니다.


조정의 단일 POST SSE와 실행 이벤트, 원자 저장 및 도트 애니메이션 상태 분리는 [실행 상태 문서](court-execution.md)를 참고하세요.


## Supervisor와 명시적 HITL 단계

기존 순차 `run_turn`은 기본 동작을 유지하며 새 orchestration API에서만 역할별 입력을 주입한다. 배정 1회 → 왕의 승인 → 독립 작업자 N회 → 왕의 승인 → 실제 보고를 받은 종합 1회 → 왕의 결정 저장 순서다. 작업자 호출은 직렬이지만 요청 컨텍스트는 격리한다. 새 framework나 Provider를 추가하지 않는다.

`services/orchestration.py`는 배정 검증과 역할별 컨텍스트, `services/workflows.py`는 저장 스냅샷과 단계별 원자 갱신, `api/orchestration.py`는 승인/실행 경계를 담당한다. PostgreSQL v6의 workflow와 기존 executions 원장을 연결하고 완료 단계의 메시지·상태·원장을 같은 트랜잭션으로 저장한다. 메모리 모드는 같은 인터페이스의 단일 프로세스 검증용이다. 기존 SSE 이벤트를 재사용해 궁궐 애니메이션을 유지한다.

API는 `GET /conversations/{id}/orchestrations`, `GET .../{workflow_id}`, `POST .../start/stream`(`request_id,prompt,config_version,mode,single_office?,chatgpt_account_id?`), `POST .../{workflow_id}/workers/stream`, `POST .../{workflow_id}/final/stream`(각 `request_id,version,approved:true,notes?`), `POST .../{workflow_id}/decision`(`version,decision`)이다. 단일/계층형은 `mode=single|supervisor`로 구분한다. 단계 버전은 대화 버전·관직 설정 버전과 다르다. OpenAPI에서도 요청 형식을 확인할 수 있다.

선택된 작업자의 배정 집합과 최종 보고 출처를 검증하지만 자연어 역할 준수나 사실 정확성을 보장하지 않는다. 상세 판단 근거, Mock 검증과 실제 AI 수동 비교 계획은 [12월 24일 개발일지](devlog/2026-12-24.md)에 기록했다. 이번 작업은 운영 DB 변경이나 배포를 포함하지 않는다.


계층형 배정은 선택한 작업자 집합 외에 미제공 선행 답변 의존성을 로컬 검사한다. 의존성 감지 시 plan_review를 유지하고 실행 전에 차단한다. 왕의 PATCH plan 수정 또는 POST reject는 생성 없이 workflow 버전을 비교 갱신하며 활성 전역 실행 claim과 경쟁하지 않는다. 원본 보고는 보존하고 수정 이력을 별도 JSON에 저장한다. 계층형의 저장 역할 프롬프트는 시스템 실행 계약과 분리된 참고 데이터이며 단일/순차형은 그대로 사용한다.

작업자는 구조화된 completed/not_performed를 자기신고하고, 미구조화·잘림·상태 충돌은 needs_review로 표시한다. 최종 Supervisor는 실제 보고와 이 상태를 함께 받는다. 어떤 상태도 정답 판정이 아니다. 스키마 추가 없이 v6 workflow record를 확장한다. 목록은 created_at DESC와 고정 ID 동률 기준을 사용하며 회의 내부 ordinal ASC와 원본 메시지를 유지한다. 상세 실제 검증 피드백과 보완 과정은 [개발 일지 후속 기록](devlog/2026-12-24.md#실제-검증-후-보완--독립-실행-가능한-배정과-목록-정렬)을 참고한다.
