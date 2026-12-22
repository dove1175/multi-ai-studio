# 다중 인스턴스 실행·OAuth 상태 보완

기존 파일/OAuth·메모리 모드를 유지하며 PostgreSQL 사용 API에 전역 실행 원장을 추가했다. 운영 DB·인증 파일·디자인·CI는 이번 작업에서 변경하거나 사용하지 않았다. 005 마이그레이션은 소스에 추가하고 일회용 DB에서만 적용했다. 운영 서버를 재생성하지 않았다.

## 전역 실행 계약

- `/conversations/{id}/messages`, `/court/meetings`의 요청에 선택적 UUID `request_id`를 추가했다. 기존 SSE의 필수 ID도 같은 원장을 사용한다. 클라이언트는 한 논리 작업의 ID와 본문을 보존해야 한다. ID 없는 구형 JSON 요청에는 서버가 새 ID를 만들고 `X-Studio-Request-ID`로 반환하므로, 클라이언트가 ID를 보내지 않으면 네트워크 재전송의 동일성을 판별할 수 없다.
- UUID는 전역 기본키, 정규화된 본문/실행 경로의 SHA-256은 내용 확인용이다. 원장에는 질문·인증 토큰 원문을 저장하지 않는다. 한 방의 `running` 요청은 부분 고유 인덱스와 부모 행 잠금으로 하나만 허용한다.
- 같은 ID/내용의 실행 중·실패·불명·중단 요청은 409 `execution_conflict`다. 같은 ID/다른 내용도 409다. 완료된 같은 요청은 생성 호출 없이 저장된 답변 ID와 버전으로 응답을 재구성한다. SSE 재조회도 기존 완료 이벤트 계약을 유지한다.
- 질문/모든 답변 저장과 `completed`/결과 참조 갱신은 **같은 PostgreSQL 트랜잭션**이다. 기존 원자 저장·버전 검사를 유지한다. 완료와 원장을 따로 갱신하는 간극을 두지 않는다.
- 실행권은 DB 시각 기준 30초, heartbeat는 5초다. heartbeat는 이미 만료된 실행권을 연장하지 않는다. 저장 시 소유자·상태·유효기간을 DB에서 확인한다. 생성 중에는 DB 연결/행 잠금을 계속 잡지 않는다.
- 서버 사망/DB 불명 상태에서 자동 인계·재호출하지 않는다. 만료된 `running`은 조회 시 `unknown`이며 방의 새 실행도 차단한다. 운영자가 확인 후 명시적 중단 확정을 하면 `interrupted`로 바꾸고 방을 해제한다. 이전 소유자는 이후 결과를 저장할 수 없다. 원래 ID는 재사용하지 않는다.
- 이 보호는 새 API 실행 경로에 적용된다. 구버전 백엔드/직접 서비스 호출/CLI는 동일 원장 프로토콜에 참여하지 않으므로 같은 대화를 혼용 실행하지 않아야 한다. 메모리 모드는 기존 프로세스 범위 동작으로 유지된다.

조회 및 명시적 중단 확정:

```text
GET  /conversations/{conversation_id}/executions/{request_id}
POST /conversations/{conversation_id}/executions/{request_id}/interrupt
```

상태는 running/completed/failed/interrupted/unknown이며 조회는 생성하지 않는다. 유효한 실행이나 이미 확정된 요청의 interrupt는 409다. 중단 확정은 외부 AI 계산을 취소했다는 의미가 아니며, 새 ID 실행은 별도의 사용자 결정이다. 응답 유실 시 우선 같은 ID의 상태/기록을 확인한다. 서버/클라이언트/프록시에 무조건 재실행을 추가하지 않았다.

## 공유 OAuth: 명시적 활성화

기본은 기존 file 저장소다. API 프로세스의 `STUDIO_OAUTH_STORAGE=postgres`, `STUDIO_OAUTH_KEY_FILE=/run/secrets/studio_oauth_key`로 공유 모드를 켠다. 이 설정은 프로세스 환경 변수에서 읽으며 기존 `.env`·인증 파일을 읽어 변환하지 않는다. 로컬 CLI 인증은 기존 방식이다.

`compose.shared-auth.example.yaml`은 backend에만 키 파일을 제공하는 **미적용 예시**다. 키 파일 경로는 `STUDIO_OAUTH_KEY_PATH`로 사용자가 지정한다. 키를 이미지·Git·DB·로그·브라우저에 넣지 않는다. 모든 인스턴스는 같은 보호된 파일/secret을 읽어야 한다. 키는 프로젝트 밖에서 `Fernet.generate_key()`로 생성해 stdout 대신 파일로 저장하고 호스트 ACL/읽기 권한을 제한한다. 실제 키 생성/마이그레이션/운영 적용은 이 작업에서 하지 않았다. 통합 검증 키만 임시 생성 후 삭제했다.

- 표준 [Fernet](https://cryptography.io/en/latest/fernet/)으로 계정·토큰·브라우저 세션·OAuth pending/PKCE/nonce를 함께 암호화해 PostgreSQL에 저장한다. 키는 저장하지 않는다. 키 누락·잘못된 키·DB 장애에는 로컬/평문 저장으로 fallback하지 않는다.
- DB 행 잠금과 재진입 가능한 vault 컨텍스트로 OAuth 상태 변경·갱신을 노드 간 직렬화한다. 기존 state/binding/nonce/서명 검증·epoch·쿠키 경계를 재사용한다. Pending 상태도 공유되어 시작/authorize/callback이 다른 노드에 도착할 수 있다.
- 토큰 교환은 외부 호출 **전** 별도 트랜잭션의 지문 원장으로 수락을 기록한다. callback/refresh 도중 서버가 종료되어 바깥 인증 상태 트랜잭션이 롤백되어도 같은 교환을 자동 반복하지 않는다. 갱신은 토큰 세대를 구분한다. 불명확한 갱신은 새 로그인을 요구하는 쪽으로 실패한다.
- 연결 해제도 durable 교환 지문을 남긴다. 중단된 해제 뒤 다른 노드는 해당 인증을 사용하지 않고 로컬 공유 토큰/세션 권한을 정리한다. 원격 폐기를 확인하지 못한 경우 기존 사용자 안내를 유지한다.
- 기존 파일 인증을 자동 가져오지 않는다. 공유 모드 전환 시 명시적 재로그인이 필요하다. 운영 환경에는 키 배포/백업/회전/접근 통제 정책이 필요하다. 이번 구현은 단일 키이며 자동 회전은 제공하지 않는다.
- 동작을 단순하고 보수적으로 만들기 위해 하나의 암호화 상태 행을 잠근다. OAuth 메타데이터·갱신·폐기 중 DB 연결/잠금이 유지될 수 있어 다른 인증 요청은 timeout/503이 날 수 있다. 고가용 인증 인프라나 무중단 운영을 보장하지 않는다.

## 검증 결과

실행 `distributed-20261222-202117`, 실제 Docker 백엔드 2개·Nginx·임시 PostgreSQL. 키는 임시 디렉터리의 파일을 두 backend에만 read-only로 제공했다. 외부 통신이 차단된 내부망에서 OAuth HTTP는 MockTransport, 서명된 테스트 JWT만 사용했다. `/__test` 제어 경로는 tests/distributed_app.py에만 있으며 제품 이미지에는 포함하지 않았다.

| 검증 | 실제 결과 |
|---|---|
| 같은 ID 동시 요청 A/B | 200/409, Mock 생성 1회 |
| 다른 ID·같은 방 동시 요청 | 200/409, Mock 생성 1회 |
| 완료 JSON/SSE 재전송 | 동일 저장 답변 반환, 추가 생성 없음 |
| 같은 ID·내용 변경 | 409 |
| Provider 모의 오류 후 재전송 | 409, 추가 생성 없음 |
| 응답 본문 유실 후 B에서 재조회 | 저장 응답 반환, 생성 1회 |
| OAuth A 시작/B authorize·callback/A 세션 | 성공, callback 재사용 거부, DB 암호문 확인 |
| A/B 동시 만료 토큰 갱신 | 모의 교환 1회 |
| 갱신 timeout 후 다른 노드 | 재교환 없이 로그인 필요 오류 |
| B 연결 해제/A 상태 확인 | 공유 토큰·활성 세션 정리 |
| 실행 중 B SIGKILL | 진행 요청 502, lease 만료 후 unknown |
| 기존 ID·새 ID 무조건 재실행 | 차단, 자동 생성 0회 |
| 명시적 interrupt 및 B 재시작 | 이전 ID 409, 수동 새 ID만 성공, 대화 버전 1 |
| 이전 owner fencing | 만료/해제된 owner 저장 거부, 수동 새 owner만 저장 |
| 잘못된 공유 키 | 503으로 실패, 평문/파일 fallback 없음 |

기존 CI PostgreSQL 하네스를 비밀 파일 없는 임시 소스·별도 DB에서 실행: **40개 통과**, 제외 없음. 신규 실제 DB 회귀에는 유효 실행 해제 거부, 원자 완료/다른 저장소 객체의 재조회, stale owner 차단, 공유 암호문/잘못된 키, 외부 상태 rollback 후 교환 claim 유지가 포함된다.

최종 오프라인 회귀: **405개 중 364개 통과·선택적 통합 41개 제외**. 해당 DB 회귀는 위의 실제 DB 실행으로 별도 검증했다. 기존 CI 워크플로는 수정하지 않았다.

## 재실행과 파일

```bash
python -m loadtest.distributed_check
python -m loadtest.check_postgres_regressions
python -B -m tests.run_offline
```

두 Docker 검증 명령은 finally에서 테스트 컨테이너·네트워크·tmpfs DB를 정리한다. 임시 키/소스도 삭제한다. 측정 증거만 보존한다. 실제 OAuth 로그인이나 AI 호출은 하지 않는다.

- `services/distributed.py`, `api/executions.py`: 원장 수락·heartbeat·fencing·상태/명시적 중단·완료 재조회.
- `repositories/postgres.py`, `sql/005_distributed.sql`: 추가 스키마 v5, 답변과 완료 참조의 원자 저장.
- `api/routes.py`, `court.py`, `court_progress.py`, `schemas.py`, `errors.py`: 기존 JSON/SSE 계약에 요청 ID와 안전 오류 처리 연결.
- `chatgpt/shared.py`, `api/app.py`: 암호화 공유 vault·pending/session·교환 claim, opt-in 조립.
- `requirements.txt`, `pyproject.toml`: cryptography 의존성 명시. Compose 공유 인증 예시는 자동 적용하지 않는다. `.gitignore`와 Docker ignore에는 키/인증 파일 제외 규칙을 추가했다.
- `tests/test_distributed*.py`, `test_shared_oauth.py`, `tests/distributed_app.py`: 단위·실제 DB·모의 OAuth 서버 회귀.
- `loadtest/distributed_check.py`, `distributed_probe.py`, `distributed_storage_check.py`, `check_postgres_regressions.py`: 두 노드와 기존 DB 회귀 재현 도구.

## 남은 한계

외부 AI/인증 공급자 동작과 DB commit을 하나의 분산 트랜잭션으로 묶을 수 없다. 실행권 수락 후 호출 전에 종료되면 생성이 0회일 수 있고, 공급자가 처리했지만 응답이 유실된 경우 결과를 확정할 수 없다. 명시적 중단·새 ID는 외부 작업을 취소하지 않는다. **정확히 한 번 실행·무중단·원격 작업 무손실을 보장하지 않는다.**

원장은 자동 정리하지 않아 저장 공간이 누적된다. 대화 삭제 시 해당 실행 기록은 FK cascade로 삭제된다. 보관/개인정보·멱등 기간 정책은 후속 설계 대상이다. 기존 로컬 API의 접근 경계를 유지하며 인터넷 공개용 다중 사용자 권한 체계를 추가한 작업은 아니다. 구버전/CLI 혼용·공유 인증 키 관리·잠금 세분화·명시적 운영 복구 절차·새 안전 로직의 성능은 별도 검증이 필요하다. 이번 안전성 변경 후 Docker Compose 환경의 k6 성능은 재측정하지 않았으므로 이전 RPS 수치를 그대로 보장하지 않는다. 변경 후 측정은 조건이 다른 [Kubernetes 결과](../k8s/RESULTS.md)뿐이다.
