# 로컬 모니터링

기존 `compose.yaml`에 `compose.monitoring.yaml`을 **선택적으로** 합칩니다. 조선 궁궐 UI·기존 DB/인증 볼륨·앱 포트는 변경하지 않습니다. AWS, 유료 모니터링 계정, 실제 AI 호출은 필요하지 않습니다.

## 실행

기존 `.env.db`에 서로 다른 강력한 `GRAFANA_ADMIN_PASSWORD`, `POSTGRES_EXPORTER_PASSWORD` 값을 직접 추가하거나 현재 셸에 설정합니다. 실제 비밀값은 Git에 넣지 마세요. 기존 `POSTGRES_*` 설정은 유지합니다.

```bash
docker compose --env-file .env --env-file .env.db -f compose.yaml -f compose.monitoring.yaml config --quiet
docker compose --env-file .env --env-file .env.db -f compose.yaml -f compose.monitoring.yaml up -d --build
```

첫 적용 시 backend/frontend가 새 이미지와 네트워크로 재생성되므로 진행 중인 회의가 없을 때 실행하세요. DB 초기화나 볼륨 삭제는 하지 않습니다. `postgres-monitor-init`은 `studio_monitor` 로그인과 `pg_monitor` 권한만 생성/갱신하며 앱 테이블 권한은 부여하지 않습니다. 최초 실행에는 기존 DB 관리자 계정이 필요합니다.

| 용도 | 기본 로컬 주소 |
| --- | --- |
| Grafana | http://127.0.0.1:13000 — `admin` / 설정한 비밀번호 |
| Prometheus | http://127.0.0.1:19090 — Targets, Alerts, 쿼리 |
| Alertmanager | http://127.0.0.1:19093 — 그룹·Silence |
| 로컬 알림 수신함 | http://127.0.0.1:19094/events |

`GRAFANA_PORT`, `PROMETHEUS_PORT`, `ALERTMANAGER_PORT`, `ALERT_RECEIVER_PORT`로 호스트 포트를 변경할 수 있습니다. 모두 loopback에만 바인딩됩니다. Grafana는 로그인 필수이며 나머지 로컬 UI에는 별도 인증이 없습니다. 다른 사용자와 공유하는 서버에 그대로 공개하거나 포트 포워딩하지 마세요. Grafana 관리자 비밀번호 환경 변수는 **최초 DB 생성 시** 적용되며 이후 변경에는 Grafana의 비밀번호 변경 절차가 필요합니다.

Grafana의 **Multi AI Studio → Service & AI Health** 대시보드와 Prometheus/Alertmanager 데이터 소스를 자동 프로비저닝합니다. Prometheus 보존 한도는 7일 또는 1GB이며, Grafana/Prometheus/Alertmanager는 각각 별도 Named Volume을 사용합니다.

## 수집과 알림

- FastAPI: 요청 수, 상태 코드, 전체 응답 시간, 진행 중 요청, 프로세스 CPU/RSS.
- AI Provider: 실제 generation의 성공/실패 수와 시간. SSE가 HTTP 200으로 실패 이벤트를 반환해도 Provider 실패는 별도로 기록합니다. DB 저장 실패를 Provider 실패로 집계하지 않습니다.
- Nginx exporter: 내부 8081 `stub_status`의 연결 수·요청 수. 일반 웹 포트의 `/metrics`, `/stub_status`는 404입니다.
- PostgreSQL exporter: 연결 수/한도, commit/rollback, 버퍼 적중, deadlock/temp bytes. SQL 본문 수집은 비활성화하고 Prometheus에는 허용한 DB 집계 지표만 저장합니다.
- node_exporter: Linux 호스트 CPU·메모리·load. **Windows Docker Desktop에서는 Windows가 아니라 Linux VM 기준**입니다.
- cAdvisor: Docker 소켓 없이 읽기 전용 cgroup으로 CPU·메모리·마지막 관측 시각을 수집합니다. 이름 대신 cgroup ID가 표시됩니다. Docker 상태의 `running/exited/health` 전체 목록이 아니라 서비스 scrape/probe와 cgroup 존재를 함께 확인하는 구성입니다. Rootless Docker/강화된 호스트 정책에서는 호스트 수집이 제한될 수 있습니다.
- blackbox exporter: Nginx 정적 health 및 Nginx → API → DB 연결 검사.

알림 규칙(`prometheus/alerts.yml`): 대상·서비스 장애 1분, API 5xx >5%/Provider 실패 >20% 2분(최소 트래픽 조건 포함), 일반 API p95 >2초 2분, DB 연결 >80% 및 호스트 CPU/메모리 >90% 5분. 긴 AI generation·OAuth·SSE는 짧은 API 지연 경보에서 제외합니다. 수집/평가 주기 15초, 비율 계산 창 5분이므로 복구 알림도 창이 지나면서 해제됩니다.

Alertmanager는 로컬 웹훅으로 `firing`/`resolved`를 전달합니다. 수신함은 허용된 알림명과 상태만 최근 200개 메모리에 보관하며 재시작 시 비워집니다. **메일·Slack 등 외부 통지는 설정하지 않았습니다.** 필요하면 `alertmanager.yml`의 receiver를 별도 보안 설정으로 교체하세요.

## 보안·운영 경계

- API/인증 키·토큰·대화 내용·오류 원문·사용자 입력 URL/쿼리·대화/계정 ID·모델명을 지표 레이블에 넣지 않습니다. 등록된 경로 템플릿과 고정 Provider 목록만 사용합니다.
- backend 9100 및 exporter는 호스트에 publish하지 않습니다. 내부 수집망과 loopback UI용 bridge망을 분리합니다. 기존 앱의 Host/Origin/프록시 검사와 OAuth 로그 억제는 유지합니다.
- 서비스는 capability 제거·읽기 전용 루트·메모리 한도를 사용합니다. node_exporter/cAdvisor에는 호스트의 `/proc`, `/sys`를 읽기 전용으로 연결합니다. 시스템 관측 권한이 있으므로 신뢰하는 로컬 Linux 엔진에서만 사용하세요. 호스트 루트 디렉터리·Docker 소켓 마운트, privileged, 환경 변수/컨테이너 레이블 수집은 사용하지 않습니다.
- 지표는 프로세스 수명 기준이며 단일 Uvicorn worker용입니다. 멀티 worker 확장은 별도 multiprocess 구성이 필요합니다. HTTP 요청 수는 응답 종료 시 집계하고 SSE도 끝까지 측정합니다.
- `down -v`, `docker volume prune`은 사용하지 마세요. 중지는 같은 두 `-f`와 환경 파일을 지정해 `stop`, 재시작은 `up -d`를 사용합니다. 앱만 계속 사용할 때에는 모니터링 서비스들을 명시적으로 중지한 뒤 기본 Compose를 사용하세요.

## 재현 가능한 검증 / CI

```bash
python -m tests.run_offline
python tests/run_monitoring.py --config-only
docker build -f Dockerfile.backend -t multi-ai-studio-backend:ci-verify .
docker build -f frontend/Dockerfile -t multi-ai-studio-frontend:ci-verify frontend
python tests/run_monitoring.py
```

설정 검증은 `promtool`/`amtool`, 실제 운영 임계값의 발화·복구 단위 테스트, 모든 대시보드 PromQL 구문 검사를 실행합니다. 통합 검증은 무작위 프로젝트·임의 loopback 포트·독립 DB/인증/모니터링 볼륨만 만들고 `.env`/`.env.db`를 읽지 않습니다. Mock 실패/복구·API 5xx/지연·backend/PostgreSQL/Nginx 중단/재시작을 주입해 **Prometheus → Alertmanager → 웹훅의 firing/resolved 전달**, 대시보드 자동 등록, 필수 지표, 비밀값 미노출, 저장 대화 보존을 확인합니다. 테스트용 임시 복사본에서만 시간 창을 줄이며, 테스트 경로/스위치는 앱 이미지에 포함하지 않습니다. 성공·실패 모두 해당 테스트 프로젝트의 자원만 제거합니다.

공식 참고: [Prometheus 알림](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/), [Alertmanager](https://prometheus.io/docs/alerting/latest/configuration/), [Grafana 프로비저닝](https://grafana.com/docs/grafana/latest/administration/provisioning/), [PostgreSQL exporter](https://github.com/prometheus-community/postgres_exporter), [cAdvisor](https://github.com/google/cadvisor).
