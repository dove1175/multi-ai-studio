# Docker 수평 확장 검증

> 이 문서는 전역 실행 원장 도입 **전**의 측정입니다. 아래에서 발견한 중복 실행 문제는 이후 [DISTRIBUTED.md](DISTRIBUTED.md)에서 보완했습니다.

## 조건과 실행

운영 compose/env/auth/DB 볼륨을 사용하지 않는 `studio-loadtest` 전용 프로젝트다. 기존 API·CLI·UI·CI는 변경하지 않았다. 운영용 수평 확장 배포가 아니라 Mock 기반 검증이다.

- 총 CPU 고정: backend 전체 2 CPU, 메모리 전체 약 512MiB를 N개로 분할한다. DB·Nginx·감시·k6 할당량은 그대로다.
- 자원 추가: backend마다 2 CPU/512MiB, 합계 4/6 CPU 및 1/1.5GiB다. 이 결과를 CPU 고정 결과와 혼합하지 않는다.
- 1개 환경은 두 계열의 동일 기준으로 공유한다. VM은 8 CPU/약 7.53GiB이므로 추가 자원 계열은 모든 컨테이너 quota 합이 물리 코어를 초과할 수 있다. 무제한/전용 노드 확장 결과가 아니다.
- 기존 k6: 10 VU 10초 워밍업 → 각 10/50/100 VU 30초 측정, 200ms think time, 방 생성 → Mock Planner/Reviewer → 기록/목록 조회. 각 단계 DB·Prometheus는 초기화한다. 각 조건 1회 표본이며 반복 신뢰구간은 산출하지 않았다.
- 안전 기준 유지: 개별 컨테이너 CPU quota 95%·메모리 90%·DB 연결 85%가 15초 지속, HTTP/5xx/내용 검증 실패/지연/감시 누락 기준 시 현재 실험 중단. 기준을 낮추거나 해당 단계 재시도하지 않았다. 별개 자원 실험은 별도 명령으로 실행했다.

```bash
python -m loadtest.scale --case fixed-1
python -m loadtest.scale --case fixed-2
python -m loadtest.scale --case fixed-3
python -m loadtest.scale --case added-2
python -m loadtest.scale --case added-3
# 각 명령이 독립 실험이며 finally에서 테스트 스택을 제거한다.
python -m loadtest.scale_fault
python -B -m tests.run_offline
```

기본 `python -m loadtest.scale`은 전체 행렬을 시도하며 어느 조건이든 실패하면 남은 전체 행렬을 중단한다. `--repeats`로 같은 조건 반복을 설정할 수 있다. 이번에는 CPU 고정 계열이 안전 중단되어 자원 추가·3개 고정 실험을 명시적으로 따로 실행했다.

## 로드밸런서

테스트 Nginx upstream에 backend, backend2, backend3를 동등 가중치 round-robin으로 등록했다. Docker DNS resolve, 공유 upstream zone, keepalive와 SSE buffering off를 유지한다. `proxy_next_upstream off`로 실패한 쓰기를 다른 노드에 자동 재실행하지 않는다. 테스트 전용 응답 헤더 X-Scale-Upstream으로 실제 분산을 확인했다. 각 인스턴스의 Prometheus target과 자원 통계를 별도로 수집한다.

`max_fails=1`, `fail_timeout=3s`는 수동적 상태 감지(passive health check)이며, 진행 중 요청 무손실이나 즉시 능동 상태 검사를 보장하지 않는다. [Nginx 공식 설명](https://nginx.org/en/docs/http/load_balancing.html).

## 측정

CPU core는 backend 전체 실제 사용량의 표본 평균, CPU%는 해당 환경의 backend 전체 quota 대비다. quota가 달라지므로 CPU%만으로 효율을 비교하지 않는다. 시간은 ms, 오류는 HTTP 오류율 %. 완료 행의 5xx/응답 내용 검증 오류도 모두 0%다.

|계열|인스턴스|배정 CPU|VU|상태|평균|p95|p99|RPS|사용 core|CPU %|DB 연결 최대|오류 %|
|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
|fixed|1|2.0|10|completed|14.9|42.1|69.9|153.0|0.73|36.4|12.0|0|
|fixed|1|2.0|50|completed|132.4|241.9|308.6|272.1|1.43|71.6|12.0|0|
|fixed|1|2.0|100|completed|311.7|499.5|588.1|273.8|1.33|66.3|12.0|0|
|fixed|2|2.0|10|completed|9.5|24.6|50.3|166.3|0.92|45.9|13.0|0|
|fixed|2|2.0|50|aborted|97.9|247.2|433.1|336.8|1.97|98.7|22.0|0|
|fixed|3|2.0|10|completed|9.1|21.7|52.2|167.1|0.92|45.8|16.0|0|
|fixed|3|2.0|50|aborted|80.5|270.5|413.9|382.3|1.98|98.8|32.0|0|
|added|2|4|10|completed|9.2|23.7|38.5|167.2|0.70|17.5|13.0|0|
|added|2|4|50|completed|48.9|120.5|166.9|501.0|2.24|55.9|22.0|0|
|added|2|4|100|completed|137.2|245.3|315.8|528.4|2.16|53.9|22.0|0|
|added|3|6|10|completed|12.2|31.0|48.1|158.9|0.96|16.1|16.0|0|
|added|3|6|50|completed|31.8|82.6|125.5|604.3|2.71|45.2|32.0|0|
|added|3|6|100|completed|95.3|210.4|265.4|681.1|2.76|46.1|32.0|0|

`aborted`는 50 VU 도중 중단한 부분 결과이며 완료 행과 동등하게 비교할 수 없다. 해당 fixed-2/fixed-3의 100 VU는 미실행이다. 오류율 0%는 중단된 진행 요청이 모두 완료됐다는 뜻이 아니다. fixed-2/fixed-3는 각각 개별 backend CPU quota 95% 초과 15초 지속으로 중단됐다.

CPU 추가 계열의 100 VU RPS는 1개 273.8 → 2개 528.4 → 3개 681.1이었다. 배정 CPU도 2→4→6으로 늘었으므로 인스턴스 수만의 효과로 해석하면 안 된다. 저부하 10 VU에서는 3개가 2개보다 빠르지 않았다. 고정 총 CPU의 다중 프로세스는 10 VU를 처리했지만 50 VU에서 quota 포화로 중단되어 고부하 개선을 확정할 수 없다.

DB 연결 풀은 프로세스당 min 2/max 10, 따라서 전체 max는 10/20/30 + 감시용 연결이다. CPU 고정 실험에서도 연결 풀 총량은 늘어나는 차이가 있다. 최대 3개 측정에서 실제 32/100 연결을 관찰했다. 운영 워커 수를 늘리면 `(인스턴스 수 × 워커 수 × 10) + 기타 접속`의 예산을 다시 계산해야 한다.

3개·100 VU 자원 추가 환경 DB CPU는 quota 평균 약 36%로 연결/DB CPU 한도 소진은 관찰하지 않았다. backend 실제 사용은 약 2.76 core로 배정 6 core보다 낮았다. 단일 Python 프로세스·동기 threadpool·연결 대기·프록시·부하 생성기 및 호스트 경합은 후속 분석 후보이며 각각의 기여도는 이번 자료만으로 확정하지 않는다. 선형 확장·최대 처리 용량·실제 AI 성능은 입증하지 않았다.

## 세션·정합성·중복 실행 검토

- PostgreSQL 기록·관직 설정은 공유되고 부모 행 잠금과 낙관적 버전 검사·원자 append를 유지한다. 인스턴스의 메모리 저장소는 공유되지 않으므로 수평 확장 검증은 PostgreSQL만 사용했다.
- MeetingGate의 active/seen/recent는 프로세스별 메모리이며 전역 잠금·영구 멱등 저장소가 아니다. 실제 Mock 재전송 검증에서 동일 요청 ID를 서로 다른 노드가 각각 수락했다. 최종 재현은 두 노드에서 2턴/4메시지, 앞선 재현은 세 노드에서 3턴/6메시지였다. 같은 노드 재전송만 409였다. DB 버전 정합성은 유지돼도 AI 작업의 exactly-once는 보장되지 않는다.
- 일반 `/messages`에도 전역 요청 ID 저장소가 없고, 동시에 읽은 버전의 쓰기 충돌은 저장 단계에서만 검출된다. 외부 AI 호출 중복 비용 방지에는 공유 실행 claim/lease와 durable idempotency/result 기록이 필요하다. 실제 AI는 테스트하지 않았다.
- ChatGPT OAuth의 pending/login 상태는 프로세스 메모리이며 cookie/session/token 상태는 인스턴스 로컬 보호 저장소에 의존한다. 테스트 인스턴스는 각각 빈 임시 인증 디렉터리를 사용했다. OAuth 로그인을 분산 환경에서 검증한 것이 아니며, 현재 구성 그대로 실제 계정 수평 확장을 운영할 수 있다고 주장하지 않는다. 별도 공유 인증 상태 설계와 callback 라우팅/세션 정책이 필요하다.
- SSE는 열린 연결의 노드에 종속되며 노드 사망 시 자동 이어받기·생성 재시작을 제공하지 않는다. 사용자가 기록을 조회해 저장 여부를 확인해야 한다.

## 파일과 증거

- `loadtest/scale.py`: 운영 Compose와 분리된 CPU/메모리 조건·Nginx·Prometheus override 생성, 기존 watchdog 재사용, 결과 및 finally 정리.
- `loadtest/scale_fault.py`: 저부하 Mock 재전송·노드 중단·후속 기록 검증. 벤치마크에 없는 지연과 마커는 이 장애 실험에서만 사용한다.
- `loadtest/run.py`: 중첩 결과 폴더를 k6 summary 경로로 전달하도록 보완. 안전 기준 변경 없음.
- `tests/test_scaling.py`: 1/2/3개 CPU/메모리 예산·내부망·자동 쓰기 재시도 금지 회귀.
- `scaling-measurements.json`: 완료/부분 결과 원시 요약. 전체 로그·자원·Prometheus·DB/이미지 정보는 results의 각 실행 폴더에 보존한다.

완료/부분 측정 실행 ID: scale-20261222-193152, scale-20261222-193826, scale-20261222-194228, scale-20261222-194628. 첫 결과 저장 경로 오류 시도(scale-20261222-193011)는 비교에서 제외했다.


## 장애·정합성 검증 결과

벤치마크와 분리한 저부하 3개 Mock 인스턴스에서만 생성 지연과 비민감 시작 마커를 추가했다. 실제 실행 노드를 확인한 뒤 SIGKILL했고 요청을 재실행하지 않았다. 이 지연은 성능 비교에 적용하지 않았다.

- 최종 실행 `scale-fault-20261222-195545`: 세 노드에서 생성된 같은 방을 조회했다. 서로 다른 두 upstream의 동시 JSON 협업은 409/200, DB 버전 1·메시지 3건이었다. 두 생성 작업이 진행될 수 있으나 저장은 한 턴만 성공한다.
- backend3의 진행 중 JSON 협업을 중단하자 해당 요청은 502였다. 열린 요청을 다른 노드로 무손실 이관한 것이 아니다.
- 중단 직후 health 30/30건 200, 두 생존 upstream 확인. 새 방 생성 201, 새 Mock 협업 200, 기록 3건을 확인했다.
- 중단된 방은 LB 조회와 생존 노드 직접 조회 모두 버전 0·메시지 0건으로 부분 저장이 없었다.
- 앞선 동일 장애 실험 `scale-fault-20261222-195302`에서도 후속 health·새 협업은 성공했지만, 이후 LB 기록 조회 1건은 504였다. 수동적 상태 감지/실패 노드 재확인의 창에서 오류가 다시 발생할 수 있으므로 자동 무중단이나 영구적 오류율 0을 주장하지 않는다. 원인 세분화에는 DNS/upstream 타이밍 추적이 추가로 필요하다.
- OAuth·실제 AI는 실행하지 않았다. 세션 공유 가능성 검토는 소스 기반이며 실제 로그인 검증과 구분한다.

`scaling-fault-results.json`에 두 장애 재현 결과를 보존했다. 초기 실험 도구의 시작 마커 대기와 Windows 로그 인코딩 문제는 보완했고, 로그/메타데이터 저장 실패 시에도 nested finally로 정리하도록 했다. 기존 backend·frontend 이미지는 테스트 태그로 빌드했으며 운영 컨테이너는 재생성하지 않았다.

수평 확장 운영 전 필요한 항목은 공유 idempotency/작업 claim, 분산 OAuth 상태·세션/토큰 수명 설계, 실패 노드 제외·복귀 정책과 장시간 반복 측정이다. 이 작업은 그 운영 기능을 구현하거나 검증 완료로 표시하지 않았다.


## 최종 검증과 정리

전체 오프라인 회귀 394개 중 358개 통과, 명시적으로 선택 실행하는 통합 36개 제외. 신규 예산/네트워크/재시도 금지·실패 시 정리와 기존 loadtest 안전 검증 10개 통과. 실제 격리 Docker 성능/정합성/장애 검증 결과는 위와 같다. CPU 고정 계열은 과부하로 중단된 한계를 성공으로 표시하지 않았다. git diff --check 통과. 기존 디자인·운영 Compose·CI 차이 없음.

모든 실험은 종료 후 전용 compose down --remove-orphans를 실행했다. 최종 프로젝트 라벨로 docker ps -a와 docker network ls를 확인했으며 둘 다 빈 목록이었다. Named Volume을 생성하지 않아 테스트 DB는 컨테이너 tmpfs와 함께 제거됐다. 측정 파일과 이미지/빌드 캐시는 재현용으로 남는다. 운영 DB·실제 AI·AWS/EKS/Kubernetes·Git commit/push는 사용/수행하지 않았다.
