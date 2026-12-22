# Kubernetes 검증 결과

`python -m k8s.studio verify`가 실행 `20261222-215956`의 측정값으로 자동 생성한 문서입니다.

환경: docker=29.10.2, os=Docker Desktop, cpus=8, memory_gib=7.53, cgroup=2, containers_running=12, python=3.12.16, kind=kind v0.33.0 go1.26.7 windows/amd64, kubectl=v1.37.0

|단계|결과|
|---|---|
|기본 배포·프로브·PVC·네트워크 차단|통과|
|수평 확장 1→3·요청 분산·멱등성|통과|
|강제 종료 후 자동 복구|통과|
|Metrics Server·Prometheus·Grafana|통과|
|k6 고정 1/3 Pod|통과|
|HPA 자동 확장·축소|통과|
|회귀 테스트|통과|

## 자동 복구

|시나리오|복구 시간|요청/실패|응답 확인된 저장의 유실|
|---|---:|---:|---:|
|컨테이너 SIGKILL|10.2s|801/4 {'502': 4}|0/397|
|Pod 강제 삭제|6.9s|679/3 {'504': 3}|0/337|

PostgreSQL Pod 재생성: PVC 데이터 유지 True (대화 831, 메시지 2208), 백엔드 재시작 유발 0회.

## k6

|실행|Ready Pod|VU|초|상태|RPS|평균 ms|p95|p99|HTTP 오류|5xx|유실|교착|
|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
|fixed-1-vu10|1~1|10|30|completed|103.6|45.7|128.3|204.8|0.00%|0.00%|0|0|
|fixed-1-vu50|1~1|50|30|completed|142.9|294.0|673.1|850.9|0.00%|0.00%|0|0|
|fixed-3-vu10|3~3|10|30|completed|125.1|28.4|72.6|121.8|0.00%|0.00%|0|0|
|fixed-3-vu50|3~3|50|30|completed|247.5|149.1|391.4|646.1|0.00%|0.00%|0|0|
|hpa-vu50|2~5|50|150|completed|215.4|178.7|497.6|838.8|0.00%|0.00%|0|0|

HPA: 최고 CPU 사용률 209% (목표 60%), 부하 시작 후 추가 Pod Ready까지 38.7s, 부하 종료 후 2개로 축소까지 92.5s. 이벤트: New size: 5; reason: cpu resource utilization (percentage of request) above target / New size: 4; reason: All metrics below target / New size: 3; reason: All metrics below target / New size: 2; reason: All metrics below target / New size: 4; reason: cpu resource utilization (percentage of request) above target

회귀: `tests.run_offline` 실행 424 / 제외 42 / 종료 코드 0, `loadtest.check_postgres_regressions` 실행 41 / 제외 0 / 종료 코드 0

각 조건 1회 측정이며 Mock AI·단일 PC 기준입니다. 실제 AI 지연이나 운영 처리량을 뜻하지 않습니다.
