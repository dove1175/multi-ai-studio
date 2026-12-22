# 조정 실행 상태와 캐릭터 동작

기존 JSON 회의 API를 유지하면서 POST /conversations/{id}/court/meetings/stream을 추가했습니다.
프런트엔드는 fetch로 한 번만 POST하고 같은 응답의 SSE를 읽습니다. EventSource의 자동 재연결이나
별도 상태 폴링은 사용하지 않습니다. 애니메이션용 AI 호출은 없습니다.

## 이벤트 계약

요청 본문은 기존 prompt, config_version, 선택적인 chatgpt_account_id와 필수 UUID request_id입니다.
계정·권한·설정 버전의 사전 검증 실패는 기존 HTTP 상태와 JSON 오류를 그대로 반환합니다.
스트림이 시작된 이후에는 HTTP 200 안에서 아래 이벤트로 결과를 구분합니다.

| type | 의미 |
| --- | --- |
| meeting_started | 선택한 실행 순서 확정 |
| agent_started | 해당 신하가 명령을 받음 |
| agent_generating | 해당 Provider의 generate 실행 시작 |
| agent_completed | 해당 신하의 답변 생성 성공, 아직 회의 전체 저장 전 |
| agent_failed | 해당 신하만 실패, limit_exceeded는 실제 한도 오류인 경우에만 true |
| meeting_completed | 모든 신하 성공 및 원자 저장 완료, 기존 TurnResponse 포함 |
| meeting_failed | 안전한 기존 API 오류·의미상 HTTP 상태 전달 |

모든 이벤트는 request_id와 증가하는 sequence를 포함합니다. 실행 메타데이터는 관직 ID와 한도 여부뿐이며
프롬프트·토큰·인증 정보·원본 예외는 포함하지 않습니다. 최종 결과에만 기존 메시지 DTO를 전달합니다.
agent_generating은 Provider 실행을 의미하며 모델 목록 재검증, 연결 및 응답 대기도 포함합니다.
생성 토큰 수나 진행률을 추측하지 않습니다. Keepalive 주석은 연결 유지용이며 AI 상태를 바꾸지 않습니다.
Nginx 버퍼링과 재전송은 꺼져 있습니다.

## 상태와 연출의 분리

courtProgress.ts는 실제 서버 이벤트로만 상태를 바꿉니다.
courtAnimation.ts의 로컬 시계는 도트 프레임과 정수 좌표 이동만 계산합니다.
실제 생성 완료 전에는 시간 경과로 보고·완료·퇴청 상태가 되지 않습니다.

왕은 어좌를 지키고 신하는 고정된 자리에서 대기합니다. 명령을 받은 신하는 왕 앞까지 걸어가며
실제 생성 중에는 문서를 작성합니다. 완료 후에는 실행 순서대로 보고하고 자리로 돌아옵니다.
앞선 신하의 보고 연출을 기다리는 동안 다음 신하가 실제 생성 중이면 자기 자리에서 작성 동작을 합니다.
매우 빠른 Mock은 생성 중 동작을 생략하고 도착 후 보고로 넘어갈 수 있습니다.
네트워크와 AI 실행을 연출 시간만큼 일부러 지연하지 않습니다.

일반 오류는 해당 신하에게만 경고를 표시합니다. ProviderRateLimitError 또는 공식 ChatGPT 한도 코드가
확인된 신하만 퇴청 위치에 표시합니다. 타임아웃·인증 오류·연결 끊김·저장 실패를 한도 초과로 해석하지 않습니다.
미참여자는 대기하며, 전체 저장 실패는 전역 경고로 구분합니다.
시스템의 prefers-reduced-motion 또는 화면의 모션 줄이기를 사용하면 이동·반복 프레임을 멈추고
실제 상태를 정적 동작과 텍스트로 전달합니다. 비활성 탭은 프레임 시계만 정지합니다.

## 호출·저장·중복 정책

기존 순차 실행, 문맥 전달, 전원 성공 후 한 번의 append와 낙관적 버전 검사를 유지합니다.
생성 도중 실패하면 이후 신하를 호출하지 않고 이번 턴의 일부 메시지를 저장하지 않습니다.
스트림 연결이 끊기면 재연결·재실행하지 않습니다. 진행 중인 동기 외부 요청은 취소를 보장할 수 없으므로
다음 신하 호출과 저장 직전에 중단을 확인합니다. 이미 저장과 경합한 경우 저장이 끝났을 수 있어
반드시 기록 새로고침으로 확인해야 합니다.

클라이언트의 실행 잠금과 서버의 방별 실행 잠금으로 동시 중복을 막습니다.
PostgreSQL 모드는 요청 ID를 전역 실행 원장에 저장해 재시작과 여러 서버에서도 중복 실행을 막습니다.
완료된 요청을 다시 보내면 저장된 결과를 돌려주고, 실행 중이거나 실패한 요청은 409로 거부합니다.
메모리 모드는 단일 프로세스의 최근 1,024개 기록 범위에서만 막습니다. 자세한 계약은 [분산 실행](../loadtest/DISTRIBUTED.md)을 참고하세요.
OAuth·Provider·DB 스키마·기존 대화·비밀 파일은 변경하지 않습니다.

## 검증과 재빌드

프로젝트 루트에서 기존 비밀 파일 자동 로딩을 금지하는 테스트 하네스를 실행합니다.

~~~bash
python -B -m tests.run_court_checks
npm --prefix frontend test -- --maxWorkers=1 --no-file-parallelism
npm --prefix frontend run build
docker build -f Dockerfile.backend -t multi-ai-studio-backend:local .
docker build -f frontend/Dockerfile -t multi-ai-studio-frontend:local frontend
~~~

Mock을 멈춰둔 실제 loopback HTTP 테스트로 완료 전 SSE 도착을 확인합니다.
메모리 저장소를 사용하며 운영 DB나 기존 OAuth 저장소를 사용하지 않습니다.
Docker 빌드는 dockerignore와 명시적 COPY만 사용합니다. Compose 명령을 실행하거나 비밀 .env 파일을 로드할 필요가 없습니다.
이미지 빌드는 기존 실행 컨테이너·Named Volume을 재생성하지 않습니다.

참고: [FastAPI StreamingResponse](https://fastapi.tiangolo.com/advanced/custom-response/#streamingresponse),
[MDN SSE 형식](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events).


실제 운영 컨테이너 적용은 이미지 빌드와 별개입니다. 비밀 파일 접근 제한 때문에
이번 검증에서는 운영 컨테이너를 재생성하지 않았습니다.
사용자가 프로젝트 루트에서 기존 설정으로 다음 명령을 실행하면 새 이미지를 적용할 수 있습니다.
DB 서비스와 Named Volume은 재생성하지 않습니다.

~~~bash
docker compose --env-file .env --env-file .env.db up -d --no-deps backend frontend
~~~
