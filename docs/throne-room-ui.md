# 전체 화면 근정전 조정 UI

> 후속 변경: 선택적 입청·퇴청, 신하 1.5배 확대, PostgreSQL 사용량 원장 및 검증·운영 적용 안내는 [선택 참여와 사용량 관리](court-usage.md)를 참고하세요. 아래는 최초 UI 개편 기록입니다.

기존 Provider·OAuth·관직 API·대화 기록 계약을 유지하고 기본 화면을 궁궐 중심으로 개편했습니다. 이번 작업은 프런트엔드와 문서에 한정합니다. 첨부 시안 파일은 대화에서 확인되지 않아, 사용자가 적어 준 근정전·색상·배치·조작 요구사항을 기준으로 독창적인 도트 아트를 작성했습니다. 특정 게임이나 시안 이미지의 복제는 아닙니다.

![1920×1080 전체 화면](screenshots/palace-1920.jpg)

## 화면 사용

- 상단에는 조정 제목, 참여 인원, Mock/연결 모델 구분, 서버·저장소 상태를 표시합니다. 실제 AI 작업은 궁궐 오른쪽 위에 표시합니다.
- 왼쪽 메뉴의 새 대화·대화방·회의록·설정은 필요한 패널만 엽니다. 패널은 궁궐 위에 겹치므로 화면 구도나 신하 좌표가 바뀌지 않습니다.
- 궁궐에는 어좌에 앉은 왕과 신하 10명만 배치합니다. 신하 클릭 시 해당 관직의 설정 하나가 오른쪽에 열립니다.
- 관직 설정에서는 Provider·모델·역할 프롬프트·참여·실행 순서를 편집합니다. **임명 설정 저장** 전에는 회의를 실행할 수 없습니다. 패널을 닫아도 편집 중인 설정은 현재 대화방 상태에 남습니다.
- 하단 왕의 명령과 회의 시작 버튼으로 한 번만 실행합니다. Ctrl+Enter도 같은 제출 잠금을 사용합니다. 모든 신하의 보고가 성공한 뒤 기존 정책으로 저장하고 회의록을 갱신합니다.
- 회의록은 별도 패널에서 기존 Markdown·Provider·실제 모델·토큰·종료 사유·잘림 정보를 보여 줍니다. 페이지 전체가 아닌 패널 내부를 스크롤합니다.
- 설정의 계정 연결은 기존 ChatGPT OAuth 패널을 사용합니다. **기존 2모델 협업 도구**에는 기존 Planner/Reviewer UI를 유지했습니다.

이름표는 관직과 실제 배정된 Provider를 사용합니다. 예를 들어 영의정을 개인 ChatGPT에 임명하면 `영의정 / ChatGPT / 개인`, 학교 Claude에 임명하면 `영의정 / Claude / 학교`입니다. 확인하지 않은 구독 등급을 임의로 Plus라고 표시하지 않습니다. 정확한 저장 모델 ID는 마우스 설명, 설정 및 회의록에서 확인합니다. Provider를 바꾸어도 과거 답변의 출처는 바뀌지 않습니다.

Gemini/Groq/Mock 고정 모델은 기존 제한을 유지합니다. 학교 모델은 사용자가 **학교 모델 목록 조회**를 누를 때 조회하고 ChatGPT는 명시적으로 연 계정 패널의 기존 공식 목록을 사용합니다. 궁궐 진입·신하 선택·설정 저장만으로 모델 생성이나 학교 모델 목록을 호출하지 않습니다. 자동 재시도·자동 유료 모델 전환은 없습니다.

## 파일별 역할

| 파일 | 역할 |
| --- | --- |
| `frontend/src/App.tsx` | 전체 화면 메뉴·패널, 대화 선택/복원, 명령 제출, 서버/작업 상태 |
| `frontend/src/hooks/useCourtRoom.ts` | 기존 관직 설정·계획 API, 수동 모델 조회, 제출 잠금과 단일 POST SSE |
| `frontend/src/components/CourtDrawer.tsx` | 선택 관직 하나의 임명·참여·순서 편집 |
| `frontend/src/components/PalaceInterior.tsx` | 직접 그린 근정전 내부 960×480 SVG 도트 아트 |
| `frontend/src/components/CourtFigure.tsx` | 기존 32×40 격자의 앉은 왕과 앞·뒤를 보는 신하 동작 |
| `frontend/src/components/PalaceScene.tsx` | 왕·신하 10명, 동적 이름표, 모션 옵션과 선택 이벤트 |
| `frontend/src/courtAnimation.ts` | 기존 실제 실행 상태를 새 위치·보고 동선에 적용 |
| `frontend/src/royal.css` | 화면 높이 고정, 궁궐 비율·정수 인물 배율, 메뉴·패널·하단 입력 |
| `frontend/src/ClassicStudio.tsx` | 명시적으로 열 수 있는 기존 Planner/Reviewer 도구 |
| `frontend/src/RoyalApp.test.tsx` | 새 화면의 설정·실행·기록 복원·오류 회귀 테스트 8개 |

기존 `api.ts`, `courtProgress.ts`, MessageCard·SafeMarkdown·ChatGPTConnectionPanel, 백엔드와 DB 스키마는 이번 개편에서 변경하지 않았습니다. SSE 실행·저장 계약은 [실행 상태 문서](court-execution.md), 픽셀 구조는 [미술 문서](pixel-art.md)를 참고하세요.

## 검증 결과

| 검증 | 결과 |
| --- | --- |
| 프런트엔드 테스트 | 9개 파일, **92개 통과**. 새 조정 화면 8개와 기존 Provider·OAuth UI·Markdown·SSE·애니메이션 회귀 포함 |
| 프로덕션 빌드 | TypeScript 검사와 Vite 빌드 통과 |
| Docker 프런트엔드 이미지 | `multi-ai-studio-frontend:local` 재빌드 성공, Nginx에서 실제 배포 결과 검토 |
| 1920×1080 | 문서 크기 1920×1080, 왕·신하 10명·입력창 표시, 페이지 넘침 없음 |
| 1366×768 | 문서 크기 1366×768, 모든 인물과 입력창 표시, 선택 패널 내부 스크롤 |
| 관직 패널 | 클릭 시 한 명만 표시, 닫기·Escape·포커스 복귀, 모델·역할·참여·순서 저장 확인 |
| 실제 브라우저 Mock 실행 | 좌의정 → 영의정 순서의 SSE 진행·이동·완료, 왕의 질문과 두 보고 저장 확인 |
| 기록 복원 | 새로고침 및 프런트엔드 교체 후 대화 기록·역할 프롬프트·변경 순서 복원 |
| 브라우저 로그 | 검증 중 경고·오류 없음 |

모델 설정은 Gemini 선택·고정 모델 반영·저장까지 확인한 뒤 **Mock으로 되돌리고** 회의를 실행했습니다. 학교 모델 선택은 모의 HTTP 테스트로 검증했습니다. 실제 Provider 생성·OAuth 로그인·원격 모델 조회는 실행하지 않았습니다.

브라우저 검증은 비밀 설정 파일과 기존 인증 저장소를 읽지 않는 임시 메모리 백엔드와 독립 Nginx 컨테이너에서 진행했습니다. 백엔드 네트워크는 외부 연결을 막았으며, Mock에는 시각 검증용으로만 2.5초 지연을 주었습니다. 제품 Mock 구현에는 지연을 추가하지 않았습니다. 검증 종료 후 임시 컨테이너와 네트워크를 제거했습니다. 운영 PostgreSQL·Named Volume·기존 대화 기록에는 접근하거나 변경하지 않았습니다. 이번 검증은 기존 PostgreSQL 자체의 재시험을 포함하지 않습니다.

![1366×768 기본 화면](screenshots/palace-1366.jpg)

![선택한 영의정 설정](screenshots/palace-office-1366.jpg)

![Mock 회의록 패널](screenshots/palace-history-1366.jpg)

## Git Bash 명령

로컬 개발 방법은 기존과 같습니다. 백엔드를 별도 터미널에서 실행한 뒤:

```bash
cd /c/Users/KSG/Desktop/portfolio-project/multi-ai-studio/frontend
npm run dev
```

비밀 환경 파일을 로드하지 않는 프런트엔드 검증과 이미지 빌드:

```bash
cd /c/Users/KSG/Desktop/portfolio-project/multi-ai-studio
npm --prefix frontend test
npm --prefix frontend run build
docker build -f frontend/Dockerfile -t multi-ai-studio-frontend:local frontend
```

이미지 빌드만으로 기존 실행 컨테이너가 바뀌지는 않습니다. 비밀 파일 접근 금지 요구에 따라 이번에는 운영 Compose를 실행하지 않았습니다. 사용자가 기존 설정으로 적용하려면:

```bash
docker compose --env-file .env --env-file .env.db up -d --no-deps backend frontend
```

앞 단계의 SSE 백엔드 이미지와 이번 프런트엔드 이미지를 적용하는 명령이며 DB 서비스와 볼륨을 재생성하지 않습니다. 실제 AI 호출은 회의 시작을 사용자가 직접 누를 때만 발생합니다. 이번 작업에서 Git 커밋·push는 실행하지 않았습니다.
