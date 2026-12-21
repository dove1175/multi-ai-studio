# 격리된 k6 부하 테스트

Docker Desktop/Engine과 Python 3.12가 필요합니다. 운영 `.env`, `.env.db`, DB 볼륨,
AI 키는 사용하지 않습니다. AI·DB·k6는 외부 통신이 차단된 내부망에 있습니다. Prometheus·Grafana만 localhost 접속용 네트워크에도 연결됩니다.

```bash
python loadtest/run.py
# 기본: 10 → 50 → 100 VU, 각 10초 워밍업 + 30초 측정, 전체 2회 반복
python loadtest/run.py --duration 60 --warmup 15 --repeats 3
python loadtest/summarize.py
python loadtest/run.py --down
```

- 실행마다/부하 단계마다 빈 tmpfs PostgreSQL을 다시 만듭니다. 워밍업은 항상 10 VU입니다.
- 각 반복: 방 생성 → Mock Planner/Reviewer 협업 → 저장 기록 조회 → 목록 조회 → 200ms 대기.
  방마다 협업은 한 번으로 고정합니다. 데이터는 측정 중 누적되므로 같은 시간/설정끼리 비교하세요.
- `loadtest/results/`에 k6 평균/p95/p99/RPS/오류율, 작업별 지연, 자원 표본,
  Prometheus 시계열, DB 통계, 이미지 ID, 실행 설정을 저장합니다. 워밍업은 별도 파일입니다.
- 중단: k6 5xx ≥1%, HTTP 오류 ≥5%, 응답 내용 검증 실패, p99 ≥5초.
  CPU 할당량 95% 초과·메모리 한도 90% 초과·DB 연결 한도 85% 초과가 15초 지속되어도 중단합니다.
  컨테이너 종료/모니터링 실패/요청 5초 timeout/전체 실행 시간 초과도 감지합니다.
  실패 후 자동 재시도하거나 다음 단계로 넘어가지 않습니다.
- Grafana: http://127.0.0.1:23000 (`admin` / `loadtest-local-only`),
  대시보드 **Multi AI Studio · Isolated k6 load test**.
  Prometheus: http://127.0.0.1:29090 . 로컬 테스트 전용 비밀번호입니다.
- 마지막 단계의 스택은 그래프 확인용으로 남습니다. 다음 단계/실행 시 이전 메트릭은 초기화되므로
  비교에는 저장된 JSON을 사용하세요. `--down`은 테스트 스택만 내립니다.
- 자원은 Docker CLI의 해당 프로젝트 컨테이너 통계만 수집합니다. Docker 소켓을 컨테이너에
  제공하지 않습니다. CPU는 각 서비스 quota 대비 비율, 메모리는 Docker working-set 기준입니다.
  DB tmpfs 사용분도 PostgreSQL 컨테이너 메모리에 포함됩니다.
- 독립 `compose.loadtest.yaml`만 사용하세요. 운영 Compose와 병합하지 마세요.
  기존 기능/CI를 변경하지 않는 수동 실행 도구입니다. 짧은 Mock 측정은 실제 AI 지연이나
  장시간 운영 용량/성능 개선률을 증명하지 않습니다.

중단된 실행의 부분 결과: `python loadtest/summarize.py --run 20261221-184752`.
`status=aborted` 결과는 완료 측정이나 최대 처리 용량으로 해석하지 않습니다.
이번 측정: [RESULTS.md](RESULTS.md). 중단 기준을 완화해 자동 재실행하지 않습니다.

k6 임계값과 Prometheus 출력은 공식 문서를 참고했습니다:
https://grafana.com/docs/k6/latest/using-k6/thresholds/
https://grafana.com/docs/k6/latest/results-output/real-time/prometheus-remote-write/
