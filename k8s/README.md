# 로컬 Kubernetes (kind)

Docker Compose 3-Tier 구성을 로컬 kind 클러스터에 올리고, 확장·복구·자동 확장·부하를 한 명령으로 검증합니다. AWS/EKS와 유료 서비스는 쓰지 않습니다. AI는 Mock만 사용하며 기존 Compose·CI·DB 볼륨은 그대로입니다.

## 실행

Docker Desktop(cgroup v2, 4 CPU / 6 GiB 이상)과 프로젝트의 Python 3.12 환경이 필요합니다. 프로젝트 루트에서 실행하세요.

```powershell
python -m k8s.studio check          # Docker, kind, kubectl 확인
python -m k8s.studio verify         # 구축 → 전체 검증 → 정리 → 회귀 테스트
python -m k8s.studio verify --keep  # 검증 후 클러스터 유지
python -m k8s.studio up             # 검증 없이 배포만
python -m k8s.studio access         # 접속 주소, Grafana 임시 비밀번호, kubectl 명령
python -m k8s.studio down           # 이 클러스터와 k8s-* 이미지 태그만 삭제
```

- kind v0.33.0과 kubectl v1.37.0은 체크섬을 확인해 `k8s/.local/`에 받습니다. 관리자 권한이나 PATH 변경은 필요 없습니다.
- kubeconfig도 `k8s/.local/`에만 저장하므로 `~/.kube/config`와 다른 클러스터를 건드리지 않습니다.
- 웹 http://127.0.0.1:28080 · Prometheus http://127.0.0.1:29091 · Grafana http://127.0.0.1:23001 (모두 loopback 전용)
- `verify`는 측정값으로 `k8s/RESULTS.md`를 만들고, 원시 증거를 `k8s/results/<실행 ID>/`에 남깁니다.

## 아키텍처

```mermaid
flowchart LR
  U[브라우저 / 검증 도구] -->|127.0.0.1:28080| N[frontend-web NodePort]
  N --> F[Nginx x2]
  K[k6 Job] --> F
  F -->|headless DNS, 요청 단위 분산| B[FastAPI x2~5]
  B --> P[(PostgreSQL StatefulSet)]
  P --- V[(PVC 1Gi)]
  M[Metrics Server] --> H[HPA CPU 60%] --> B
  PR[Prometheus] -->|Pod 지표, cAdvisor| B
  PR --> E[postgres-exporter] --> P
  G[Grafana] --> PR
```

노드는 control-plane 1개와 worker 2개입니다.

|파일|내용|
|---|---|
|`manifests/00-config.yaml`|Namespace, ConfigMap, 프로브 스크립트|
|`manifests/10-postgres.yaml`|StatefulSet, headless Service, PVC|
|`manifests/20-backend.yaml`, `30-frontend.yaml`|Deployment, Service|
|`manifests/40-network-policy.yaml`|앱 Pod의 외부 통신 차단, DB 접근 제한|
|`manifests/50-hpa.yaml`|HPA 2~5개|
|`manifests/60-monitoring.yaml`, `metrics-server.yaml`|Prometheus, Grafana, exporter, Metrics Server|
|`manifests/k6-job.yaml`|기존 `loadtest/scenarios.js`를 그대로 실행하는 Job|
|`studio.py`|구축·검증·보고·정리 도구|

Secret은 파일로 두지 않습니다. 배포할 때 임의의 테스트용 값을 만들어 클러스터에만 넣습니다.

## Compose에서 옮기며 해결한 문제

|문제|처리|
|---|---|
|백엔드는 접속 IP가 `frontend` DNS 주소와 같을 때만 허용한다. ClusterIP는 가상 IP라 모든 요청이 403이 된다.|`frontend`를 headless Service로 두고 외부 진입점은 `frontend-web`으로 분리|
|kubelet의 httpGet 프로브도 같은 검사에 걸린다.|컨테이너 안에서 loopback을 호출하는 exec 프로브|
|`/health`는 DB까지 확인한다. liveness로 쓰면 DB 장애 때 백엔드가 전부 재시작된다.|readiness는 `/health`, liveness는 DB와 무관한 응답 확인|
|Service `postgres`가 `POSTGRES_PORT=tcp://...`를 주입할 수 있다.|`enableServiceLinks: false`|
|Nginx가 Docker 내장 DNS(127.0.0.11)를 쓴다.|`frontend/nginx.conf`에서 DNS와 upstream만 바꿔 ConfigMap 생성. 원본이 달라지면 배포 중단|
|새 Pod가 시작할 때 스키마 DDL이 진행 중인 쓰기와 교착을 일으킨다.|스키마가 최신이면 DDL을 건너뛰도록 `repositories/postgres.py` 수정|

마지막 문제는 백엔드 1개에 30 VU를 주면서 새 인스턴스의 초기화를 반복해 재현했습니다. 수정 전에는 PostgreSQL 교착과 503이 발생해 k6가 중단됐습니다. 수정 후 같은 조건에서는 25초 동안 교착 0건, HTTP 오류 0건이었습니다. 이 확인은 클러스터가 아닌 Linux 프로세스와 PostgreSQL 16.2로 했습니다.

## `verify`가 확인하는 것

1. **배포**: 오브젝트, PVC 바인딩, 프로브 3종, Nginx→API→DB, 앱 Pod의 외부 통신 차단
2. **수평 확장**: 1→3개, Pod별 요청 분산, 같은 요청 ID 동시 전송 시 1회만 저장
3. **자동 복구**: 컨테이너 SIGKILL, Pod 강제 삭제, PostgreSQL Pod 재생성. 쓰기 트래픽을 재시도 없이 흘리고, 성공 응답을 받은 저장이 DB에 모두 있는지 대조
4. **모니터링**: `kubectl top`, Prometheus 대상, Grafana 대시보드와 데이터 소스
5. **부하**: 1개와 3개에서 각각 10/50 VU. 실행마다 메시지 수·순서·실행 원장·교착을 SQL로 확인
6. **HPA**: 50 VU 부하에서 확장, 종료 후 2개로 축소
7. **회귀**: 오프라인 테스트와 일회용 PostgreSQL 테스트

안전 중단 기준은 `loadtest/`와 같습니다. k6 임계값을 그대로 쓰고, CPU 95%·메모리 90%·DB 연결 85%가 15초 지속되거나 감시가 끊기면 멈춥니다. 다만 CPU와 메모리는 `docker stats` 대신 Prometheus로 재므로 반응이 몇 초 늦습니다. 중단된 실행은 재시도하지 않습니다.

## 검증 상태

클러스터 검증 결과는 `verify`가 만드는 `k8s/RESULTS.md`가 기준입니다. "미실행"이나 "실패/미충족" 항목은 검증되지 않은 상태입니다.

첫 실행(`20261222-213501`)은 배포·확장·복구·모니터링·회귀를 통과했고 k6와 HPA는 실패했습니다. 도구가 `k6-scripts` ConfigMap을 만들지 않아 k6 Pod가 시작하지 못했고, 부하가 없어 HPA도 확장하지 않았습니다(CPU 18%, 목표 60%). ConfigMap 생성, 시작 전 이미지 준비, 시작 실패 원인 표시를 추가했습니다. 전체 제한 시간과 안전 중단 기준은 그대로입니다. 수정 후 두 번째 실행(`20261222-215956`)에서 k6와 HPA를 포함한 모든 단계가 통과했습니다. 측정값은 [RESULTS.md](RESULTS.md)에 있습니다.

클러스터 밖에서 먼저 확인한 항목(2026-12-22):

- Kubernetes v1.37.4 API 서버(k3s, 노드 없음)에 전체 매니페스트를 strict 검증으로 적용했고, Pod·PVC·Job 생성까지 확인했습니다. 컨테이너는 실행하지 않았습니다.
- 실제 백엔드와 PostgreSQL로 프로브를 확인했습니다. DB 중단 시 readiness는 실패, liveness는 유지, DB 복귀 후 readiness가 회복됐습니다.
- 정합성 SQL, 요청 ID 중복 방지, k6 결과 해석, 대시보드의 앱·k6 쿼리를 확인했습니다. DB·cAdvisor 패널은 클러스터에서만 확인할 수 있습니다.

## 한계

- PostgreSQL은 1개이며 재생성 중에는 API가 중단됩니다. 복제나 자동 장애 조치는 없습니다.
- Pod가 강제 종료되면 처리 중이던 요청은 실패할 수 있습니다. 중복 실행을 막기 위해 자동 재시도하지 않습니다.
- 한 PC에서 k6와 클러스터가 CPU를 나눠 쓰므로 Compose 측정값과 직접 비교할 수 없습니다.
- 축소 대기 60초는 검증용이며 Kubernetes 기본값은 300초입니다.
- Metrics Server와 Prometheus는 kind의 자체 서명 인증서 때문에 kubelet TLS 검증을 생략합니다. 운영에는 쓰지 마세요.
- ChatGPT OAuth는 기본 파일 모드라 Pod마다 분리됩니다. 공유 모드는 `loadtest/DISTRIBUTED.md`를 참고하세요. 실제 AI와 로그인은 이 클러스터에서 외부 통신이 막혀 동작하지 않습니다.
