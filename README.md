# Multi AI Studio

여러 AI가 같은 대화 문맥을 이어받아 순서대로 협업하는 서비스입니다. 조선시대 조정을 본뜬 화면에서 왕(사용자)이 명령하면, 신하로 임명한 AI들이 차례로 답합니다.

AI 기능 자체보다 **서비스를 어떻게 배포하고, 측정하고, 장애에서 복구하는지**에 초점을 둔 클라우드 인프라 엔지니어 포트폴리오입니다. 로컬 Docker Compose와 Kubernetes(kind)에서 동작하며, **AWS·EKS 배포는 구현하지 않았습니다.**

![신하 10명이 참여한 조정 화면](docs/screenshots/court-participation-1920.png)

## 핵심 결과

부하·확장·복구 수치는 모두 **Mock AI와 단일 PC** 기준이며 실제 AI의 응답 속도가 아닙니다.

| 주제 | 결과 | 근거 |
| --- | --- | --- |
| CPU 병목 개선 | 50 VU에서 처리량 157.8 → 259.0~268.4 RPS, 평균 지연 264 → 135~141ms | [RESULTS](loadtest/RESULTS.md) |
| Docker 수평 확장 | 100 VU에서 1·2·3개 273.8 → 528.4 → 681.1 RPS (CPU도 2·4·6코어로 증가) | [SCALING](loadtest/SCALING.md) |
| Kubernetes HPA | 50 VU에서 Pod 2 → 5개, 추가 Pod 준비까지 38.7초, 부하 종료 후 92.5초에 2개로 축소 | [k8s 결과](k8s/RESULTS.md) |
| 장애 복구 | 강제 종료 후 10.2초·6.9초에 회복. 일부 요청은 실패했지만 성공 응답을 받은 저장의 유실은 0건 | [k8s 결과](k8s/RESULTS.md) |
| 중복 실행 방지 | 같은 요청을 두 서버에 동시에 보내도 AI 생성은 1회 | [DISTRIBUTED](loadtest/DISTRIBUTED.md) |
| 실제 AI 협업 | GPT-6.1 Sol, Gemini 3.1 Flash-Lite, GPT-OSS 120B의 순차 응답과 기록 보존 확인 | [아래 설명](#실제-ai-연동-검증) |

## 아키텍처

```mermaid
flowchart LR
    U[브라우저] --> W[Nginx + React]
    W -->|/api, SSE| A[FastAPI]
    A -->|연결 풀 최대 10개| D[(PostgreSQL 16)]
    A --> P[Provider 인터페이스]
    P --> G[ChatGPT 구독 OAuth]
    P --> M[Gemini]
    P --> Q[GPT-OSS / Groq]
    P --> T[학교 TimelyAI]
    P --> K[Mock]
    O[Prometheus / Grafana] -.-> A
    O -.-> D
```

- **요청 흐름:** 신하들은 순서대로 실행되고 앞선 답변을 전달받습니다. 모두 성공해야 질문과 답변을 한 트랜잭션으로 저장하며, 중간에 실패하면 이번 회의는 저장하지 않습니다.
- **비용 보호:** 실제 AI는 사용자가 직접 실행할 때만 호출합니다. 자동 재시도, 다른 모델로의 전환, 유료 결제 경로가 없습니다.

Kubernetes 구성은 control-plane 1개와 worker 2개입니다.

```mermaid
flowchart LR
    N[NodePort] --> F[Nginx x2]
    F -->|headless Service| B[FastAPI x2~5]
    B --> S[(PostgreSQL StatefulSet + PVC)]
    MS[Metrics Server] --> H[HPA CPU 60%] --> B
    PR[Prometheus] -.-> B
    PR --> GF[Grafana]
```

자세한 설계는 [아키텍처 문서](docs/architecture.md)와 [Kubernetes 안내](k8s/README.md)에 있습니다.

## 기술 스택

| 영역 | 사용 기술 |
| --- | --- |
| 프런트엔드 | React 19, TypeScript, Vite, Nginx |
| 백엔드 | Python 3.12, FastAPI, Uvicorn, httpx, SSE |
| 데이터 | PostgreSQL 16, psycopg 3, psycopg_pool |
| 컨테이너 | Docker Compose, kind, Kubernetes 1.37 |
| Kubernetes 기능 | Deployment, StatefulSet, PVC, ConfigMap, Secret, Probe, HPA, NetworkPolicy |
| 관측 | Prometheus, Grafana, Alertmanager, cAdvisor, 각종 exporter |
| 테스트·CI | unittest, Vitest, k6, GitHub Actions |
| AI 연동 | ChatGPT 구독 OAuth, Gemini, Groq(GPT-OSS), 학교 TimelyAI, Mock |

## 인프라 검증 (Mock AI)

측정 환경은 Docker Desktop의 Linux VM(8 CPU, 약 7.53 GiB)입니다. 방 생성 → AI 2명 협업 → 기록 조회 → 목록 조회를 반복했고, 요청 사이에 200ms를 쉬었습니다. CPU·메모리·DB 연결이 기준을 넘으면 테스트를 자동으로 중단합니다.

### 1. CPU 병목 분석과 DB 연결 풀

**문제:** 50 VU에서 백엔드 CPU가 할당량의 평균 99%에 달했고, 100 VU는 약 21초 만에 안전 기준으로 중단됐습니다.

**원인:** 저장소 코드를 프로파일링하니 트랜잭션마다 DB 연결을 새로 만들고 있었습니다. 1,000회 실행에서 연결 생성이 CPU 시간의 약 73.5%를 차지했습니다.

**조치:** API 프로세스마다 최소 2개, 최대 10개의 연결 풀을 적용했습니다. AI가 답하는 동안에는 연결을 잡고 있지 않습니다.

| 50 VU | 개선 전 | 개선 후 (2회 범위) |
| --- | ---: | ---: |
| 처리량 (RPS) | 157.8 | 259.0~268.4 |
| 평균 지연 (ms) | 264.3 | 135.1~141.4 |
| p95 지연 (ms) | 474.0 | 242.9~258.6 |
| 백엔드 CPU (할당량 대비) | 99.0% | 63.1~75.9% |

개선 후에는 100 VU도 두 번 모두 완료했습니다. 다만 처리량은 262.0~265.4 RPS로 50 VU와 비슷해, 단일 프로세스의 한계가 다음 병목으로 남았습니다.

### 2. Docker 수평 확장

| 백엔드 수 | 전체 CPU | 50 VU RPS | 100 VU RPS | 100 VU p95 (ms) |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 2 | 272.1 | 273.8 | 499.5 |
| 2 | 4 | 501.0 | 528.4 | 245.3 |
| 3 | 6 | 604.3 | 681.1 | 210.4 |

CPU를 함께 늘린 결과이므로 서버 개수만의 효과가 아닙니다. **전체 CPU를 2코어로 고정한 실험은 2개와 3개 모두 50 VU에서 CPU 포화로 중단**됐습니다.

### 3. Kubernetes와 HPA

| 실행 | Pod | VU | RPS | 평균 / p95 (ms) | HTTP 오류 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 고정 1개 | 1 | 50 | 142.9 | 294.0 / 673.1 | 0% |
| 고정 3개 | 3 | 50 | 247.5 | 149.1 / 391.4 | 0% |
| HPA | 2~5 | 50 | 215.4 | 178.7 / 497.6 | 0% |

- CPU 사용률이 목표 60%를 넘어 최고 209%까지 오르자 Pod가 2 → 4 → 5개로 늘었습니다.
- 확장이 끝나기 전 구간이 포함되어 HPA의 평균 성능은 고정 3개보다 낮습니다.
- 한 PC에서 클러스터와 부하 생성기가 CPU를 나눠 쓰므로 위의 Docker 수치와 직접 비교할 수 없습니다.

### 4. 장애 복구, 멱등성, 데이터 정합성

쓰기 요청을 재시도 없이 계속 보내면서 장애를 일으켰습니다.

| Kubernetes 장애 | 복구 시간 | 실패 / 전체 요청 | 성공 응답 후 유실 |
| --- | ---: | ---: | ---: |
| 백엔드 컨테이너 SIGKILL | 10.2초 | 4 / 801 (502) | 0 / 397 |
| 백엔드 Pod 강제 삭제 | 6.9초 | 3 / 679 (504) | 0 / 337 |

**무중단은 아닙니다.** 장애 순간의 일부 요청은 실패했습니다. 쓰기 요청을 자동으로 다시 보내면 AI가 중복 호출될 수 있어 재시도하지 않습니다.

- **DB 재시작:** PostgreSQL Pod를 다시 만든 뒤에도 대화 831개와 메시지 2,208개가 유지됐습니다. 이때 백엔드 Pod는 재시작되지 않았습니다.
- **전역 멱등성:** 요청 ID를 PostgreSQL 실행 원장에 기록합니다. 같은 요청을 두 서버에 동시에 보내면 하나만 실행되고, 완료 후 다시 보내면 저장된 답변을 돌려줍니다.
- **서버 사망:** 실행 중이던 서버가 죽으면 30초 뒤 ‘확인 필요’ 상태가 되고, 자동으로 다시 실행하지 않습니다.
- **정합성:** Kubernetes 부하 테스트마다 SQL로 검사했습니다. 마지막 검사 기준으로 저장된 회의 14,092건에서 메시지 누락·순서 오류·교착은 0건이었습니다.

## 실제 AI 연동 검증

위의 부하 테스트와 별개로, 실제 서비스 화면에서 **1회** 실행한 결과입니다.

| 항목 | 결과 |
| --- | --- |
| 참여 모델 | GPT-6.1 Sol, Gemini 3.1 Flash-Lite, GPT-OSS 120B |
| 실행 방식 | 순차 협업, 세 모델 모두 응답 성공 |
| 요청 시각 | 2026-12-22 23:03:46 (KST) |
| 최종 응답 | 2026-12-22 23:04:07 (KST), 약 21초 |
| 기록 보존 | 새로고침 후 회의록 유지 확인 |

한 번의 기능 확인이므로 평균 응답 시간이나 안정성을 뜻하지 않습니다. 실제 AI로는 부하 테스트와 장애 실험을 하지 않았습니다.

## 주요 문제 해결

| 문제 | 원인 | 해결 |
| --- | --- | --- |
| 50 VU에서 CPU 포화 | 트랜잭션마다 DB 연결 생성 | 연결 풀 도입 |
| 서버를 늘리면 같은 요청이 여러 번 실행됨 | 중복 방지 정보가 서버마다 따로 있음 | PostgreSQL 전역 실행 원장 |
| 새 서버가 뜰 때 기존 요청이 503으로 실패 | 시작할 때 실행하는 스키마 변경이 쓰기와 교착 | 스키마가 최신이면 건너뛰기 |
| Kubernetes에서 k6와 HPA 검증 실패 | 테스트 스크립트용 ConfigMap 누락으로 부하가 0 | 생성 단계 추가, 실패 원인 표시, 재검증 통과 |
| ChatGPT를 임명하면 회의 시작 불가 | 설정 창을 열었을 때만 모델 목록을 불러옴 | 임명 시 자동 조회, 막힌 이유 표시 |

과정은 [개발일지](docs/devlog/README.md)에 날짜별로 정리했습니다.

## 실행 방법

Docker Desktop이 필요합니다. `.env.example`을 참고해 AI 설정은 `.env`, DB 설정은 `.env.db`에 준비합니다. 두 파일은 Git에서 제외됩니다. AI 키가 없어도 Mock으로 모든 흐름을 볼 수 있습니다.

```bash
docker compose --env-file .env --env-file .env.db up -d --build --wait
```

아래의 Kubernetes·부하 테스트 도구에는 Python 3.12와 `pip install -r requirements.txt`가 추가로 필요합니다.

웹은 http://127.0.0.1:18080, API 문서는 http://127.0.0.1:18080/api/docs 입니다. ChatGPT 로그인은 `localhost`가 아닌 `127.0.0.1` 주소에서만 됩니다.

```bash
# Prometheus, Grafana, Alertmanager 추가
docker compose --env-file .env --env-file .env.db -f compose.yaml -f compose.monitoring.yaml up -d --build

# 로컬 Kubernetes 구축 → 검증 → 정리 (Mock 전용, 별도 클러스터와 DB)
python -m k8s.studio verify

# 격리된 부하 테스트
python loadtest/run.py
```

기존 DB는 최신 스키마(v5)로 자동 변경되며, 변경 후에는 이전 버전 코드로 되돌릴 수 없습니다. 먼저 백업하세요. 세부 설정과 API는 [상세 참조](docs/reference.md)에 있습니다.

## 테스트와 CI

| 구분 | 결과 (2026-12-22) |
| --- | --- |
| 오프라인 백엔드 | 427개 중 382개 통과, 통합 테스트 45개는 제외 |
| PostgreSQL 통합 | 44개 통과 |
| 프런트엔드 | 114개 통과, 빌드 성공 |

모든 자동 테스트는 외부 AI 통신을 차단합니다. GitHub Actions는 테스트와 이미지 빌드까지만 검증하며 자동 배포는 하지 않습니다.

## 구현 상태

| 항목 | 상태 |
| --- | --- |
| Docker Compose 3-Tier, CI, 모니터링·알림 | 구현, 로컬 검증 |
| Kubernetes(kind), HPA, 장애 복구 | 구현, 로컬 검증 |
| AWS, EKS, Terraform | **미구현** |
| 자동 배포(CD) | **미구현** |
| HTTPS, 외부 공개용 사용자 인증 | **미구현** |
| DB 이중화, 자동 장애 조치 | **미구현** |

## 운영 한계

- **단일 장애점:** PostgreSQL이 1개라서 재시작하는 동안 API가 멈춥니다. 클러스터 노드도 모두 한 PC에 있습니다.
- **부분 장애:** 백엔드가 강제 종료되면 처리 중이던 요청은 502나 504로 실패합니다. 앞선 Docker 실험에서는 노드 중단 뒤의 기록 조회 1건도 504였습니다.
- **수동 복구:** AI가 답하는 중에 서버가 죽으면 그 대화방은 중단 확정 API를 직접 호출해야 다시 쓸 수 있습니다. 화면에는 버튼이 없습니다.
- **중복 방지 범위:** 외부 AI가 요청을 처리한 뒤 응답이 유실된 경우까지 ‘정확히 한 번’ 실행을 보장하지 못합니다.
- **측정 범위:** 30~150초의 짧은 Mock 측정입니다. Kubernetes와 Docker 확장 실험은 조건별 1회만 측정했습니다. 장시간 운영이나 최대 처리량은 확인하지 않았습니다.
- **접근 범위:** 로컬 주소에서만 접속하는 구성이며 인터넷 공개를 전제로 하지 않습니다.

## 문서

| 문서 | 내용 |
| --- | --- |
| [개발일지](docs/devlog/README.md) | 날짜별 목표, 문제 해결, 검증 |
| [아키텍처](docs/architecture.md) | 계층 구조와 설계 근거 |
| [상세 참조](docs/reference.md) | 화면·API·Provider·설정·테스트 |
| [부하 테스트](loadtest/README.md) | 실행 방법과 안전 중단 기준 |
| [Kubernetes](k8s/README.md) | 구성, 실행, 검증 항목 |
| [모니터링](monitoring/README.md) | 지표, 대시보드, 알림 |
