# multi-ai-studio

클라우드 엔지니어 취업 포트폴리오를 위한 멀티 AI 에이전트 플랫폼의 초기 구현입니다. 기본값은 외부 통신이나 API 키가 필요 없는 Mock AI이며, 설정을 바꾸면 Gemini API로 두 에이전트를 순서대로 실행할 수 있습니다. Provider와 대화 저장소를 인터페이스로 분리해 이후 FastAPI와 PostgreSQL을 연결할 수 있도록 구성했습니다.

## 현재 범위

- Python 3.12와 Conda 환경을 사용합니다.
- 기본 에이전트는 `planner`와 `reviewer`이며, 뒤에서 실행되는 에이전트는 앞선 응답을 문맥으로 받습니다.
- 대화 기록을 메모리에 보관하고 같은 대화의 다음 턴에 전달합니다.
- Mock과 Gemini Provider를 제공합니다. Gemini는 무료 등급 지원을 확인한 `gemini-3.1-flash-lite`만 허용합니다.
- HTTP 호출에는 `httpx`, 설정 파일 읽기에는 `python-dotenv`를 사용하며 테스트 도구는 기존 `unittest`를 유지합니다.
- UI, AWS 배포, 유료 API, OpenClaw, 실제 데이터베이스 및 컨테이너 배포는 구현하지 않았습니다.

## 실행 환경 준비

프로젝트 루트에서 PowerShell 또는 Miniconda Prompt를 사용합니다.

새 환경이 필요한 경우 한 번 실행합니다.

```powershell
conda env create -f environment.yml
```

`multi-ai-studio` Conda 환경이 이미 있으면 생성 명령은 생략하고 다음 명령부터 실행합니다.

```powershell
conda activate multi-ai-studio
python --version
python -m pip install -r requirements.txt
```

Python 버전은 `3.12.x`여야 합니다. `requirements.txt`와 `pyproject.toml`에는 같은 런타임 의존성(`httpx`, `python-dotenv`)을 선언합니다. Conda 환경에는 Python과 `pip`, 패키지 빌드용 `setuptools`를 명시합니다. `conda`를 찾을 수 없다는 오류가 나오면 Miniconda Prompt에서 프로젝트 폴더로 이동한 후 실행합니다.

설정 파일이 바뀌어 기존 환경을 갱신해야 할 때만 다음 명령을 사용합니다.

```powershell
conda env update -f environment.yml
```

패키지는 프로젝트 루트에 있으므로 아래 명령은 별도 패키지 설치 없이 실행됩니다. 다른 작업 폴더에서도 import하려면 활성화된 Conda 환경에서 `python -m pip install -e .`로 설치할 수 있습니다.

## Mock AI 실행

```powershell
$env:STUDIO_PROVIDER = "mock"
python -X utf8 -m multi_ai_studio --prompt "클라우드 엔지니어 포트폴리오 구조를 제안해 줘" --rounds 2
```

외부 API를 호출하지 않고 두 에이전트가 순서대로 응답합니다. Mock 응답은 테스트와 문맥 전달 확인을 위한 결정적 문자열이며 실제 모델의 추론 결과가 아닙니다.

Windows 터미널이나 로그에서 한글이 깨지면 `python -X utf8 -m multi_ai_studio`처럼 UTF-8 모드로 실행할 수 있습니다.

## 설정과 API 키 관리

| 환경 변수 | 기본값 | 역할 |
| --- | --- | --- |
| `STUDIO_PROVIDER` | `mock` | `mock` 또는 `gemini` |
| `STUDIO_MAX_HISTORY_MESSAGES` | `50` | AI 요청에 포함할 이전 대화 메시지의 최대 개수 |
| `GEMINI_API_KEY` | 빈 값 | Gemini 인증 키. Mock에서는 불필요 |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | 무료 등급 검증 모델. 현재 이 값만 허용 |
| `GEMINI_TIMEOUT_SECONDS` | `30` | HTTP 연결·읽기·쓰기 등 각 네트워크 작업의 타임아웃(초) |

시작 시 프로젝트 루트의 `.env`를 자동으로 읽습니다. 우선순위는 **운영체제 환경 변수 → `.env` → 기본값**입니다. 상위 폴더의 다른 `.env`는 검색하지 않으며, 파일을 생성·수정하거나 `os.environ`에 값을 추가하지 않습니다. 값은 직접 읽으며 `${...}` 변수 확장은 하지 않습니다.

기존 `.env`가 없는 경우에만 템플릿을 복사합니다. 이미 있는 파일은 보존하고 필요한 항목만 편집하세요.

```powershell
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
notepad .env
```

현재 PowerShell 세션에서 설정을 바꾸려면 환경 변수를 지정합니다.

```powershell
$env:STUDIO_PROVIDER = "mock"
$env:STUDIO_MAX_HISTORY_MESSAGES = "50"
python -m multi_ai_studio --prompt "대화 문맥 전달을 확인해 줘" --rounds 2
```

Mock에서는 API 키가 필요하지 않습니다. Gemini 키는 `.env`의 `GEMINI_API_KEY`에 로컬에서만 입력하세요. 실제 키를 코드, 테스트, README 또는 `.env.example`에 작성하지 않습니다. `.gitignore`와 `.dockerignore`는 실제 `.env`를 제외하며, 설정 객체의 `repr`과 오류 메시지에도 키를 포함하지 않습니다. 키는 URL 쿼리나 대화 본문 대신 `x-goog-api-key` 헤더로 전송합니다.

## Gemini 직접 실행

1. Google AI Studio에서 **Free Tier 프로젝트**의 API 키를 준비합니다.
2. 기존 `.env`의 내용을 유지하며 `GEMINI_API_KEY`를 설정합니다. 모델은 `GEMINI_MODEL=gemini-3.1-flash-lite`를 사용합니다.
3. 프로젝트 루트의 활성화된 Conda 환경에서 아래 명령을 직접 실행합니다.

```powershell
$env:STUDIO_PROVIDER = "gemini"
$env:GEMINI_MODEL = "gemini-3.1-flash-lite"
python -X utf8 -m multi_ai_studio --prompt "클라우드 엔지니어 포트폴리오 개선안을 제안해 줘" --rounds 1
```

기본 에이전트가 두 개이므로 한 턴에 최대 두 번의 API 요청을 보냅니다. 개발 중에는 실제 Gemini API를 호출하지 않았으며, 유효한 키·프로젝트 권한·실제 할당량은 위 명령으로 확인해야 합니다. Mock으로 돌아가려면 `$env:STUDIO_PROVIDER = "mock"`을 설정합니다.

[Google 공식 요금표](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)는 이 모델의 일반 텍스트 입출력에 무료 등급을 제공합니다. 다만 동일 모델도 유료 프로젝트의 키로 호출하면 청구될 수 있습니다. API 요청 자체에는 계정의 무료 등급을 강제하는 옵션이 없으므로 Free Tier 프로젝트의 키를 사용하세요. 코드는 다른 모델·Vertex AI·유료 경로로 자동 전환하지 않으며, 검색·캐시·도구·Batch 등 추가 기능을 요청하지 않습니다.

## Gemini 오류 처리

| 상황 | 처리 |
| --- | --- |
| API 키 누락 | 호출 전에 설정 오류로 종료 |
| HTTP 429 | `ProviderRateLimitError`. 한도 복구 후 직접 재시도 |
| HTTP 401·403, 구조화된 키 오류를 포함한 400 | `ProviderAuthenticationError`. 키와 프로젝트 권한 확인 |
| 클라이언트 타임아웃, HTTP 408·504 | `ProviderTimeoutError` |
| 네트워크 연결 실패 | `ProviderConnectionError` |
| 다른 HTTP 오류·차단·빈 응답·잘못된 JSON | `ProviderResponseError` |

모든 오류는 원본 응답 본문이나 인증 헤더를 출력하지 않는 메시지로 변환합니다. 자동 재시도와 리다이렉트 추적을 하지 않으며, 오류가 발생한 턴은 저장하지 않습니다. 앞선 에이전트의 외부 요청이 이미 성공했다면 그 사용량까지 되돌리지는 않습니다.

## 테스트

활성화된 Python 3.12 Conda 환경에서 실행합니다.

```powershell
python -m unittest discover -s tests -v
```

기존 테스트를 유지하고 Gemini와 `.env` 모의 테스트를 추가했습니다. Gemini 테스트는 `httpx.MockTransport`로 HTTP 응답을 재현하고 실제 소켓 연결을 차단합니다. `.env` 테스트는 임시 파일을 사용하며 프로젝트의 실제 `.env`나 키를 읽지 않습니다. 무료 모델 제한, 요청 형식, 문맥 전달, 429·인증·타임아웃·잘못된 응답, 비밀값 비노출과 실패 시 저장 취소를 검증합니다.

## 파일별 역할

| 파일 또는 디렉터리 | 역할 |
| --- | --- |
| `environment.yml` | Python 3.12 Conda 환경과 기본 패키지 정의 |
| `requirements.txt` | `httpx`, `python-dotenv` 런타임 의존성 |
| `pyproject.toml` | 패키지 정보, Python 버전 조건, setuptools 빌드 설정 |
| `.env.example` | 비밀값 없는 환경 변수 템플릿 |
| `.gitignore` | 실제 환경 파일, Python 캐시와 빌드 생성물의 Git 포함 방지 |
| `.dockerignore` | 향후 컨테이너 빌드 문맥에서 비밀값과 불필요한 파일 제외 |
| `multi_ai_studio/__init__.py` | 패키지 설명과 버전 정의 |
| `multi_ai_studio/__main__.py` | `python -m multi_ai_studio` 실행 진입점 |
| `multi_ai_studio/cli.py` | 명령행 인자 처리와 실행 결과 출력 |
| `multi_ai_studio/config.py` | `.env` 자동 읽기, 환경 변수 우선순위와 설정 검증 |
| `multi_ai_studio/bootstrap.py` | 설정, Provider, 저장소, 서비스의 의존성 조립 |
| `multi_ai_studio/domain/models.py` | 메시지, 에이전트, 대화 및 생성 요청·결과 모델 |
| `multi_ai_studio/domain/ports.py` | AI Provider와 대화 저장소 인터페이스 |
| `multi_ai_studio/domain/exceptions.py` | Provider 거부, 생성 실패, 대화 조회 및 버전 충돌 오류 |
| `multi_ai_studio/providers/registry.py` | 무료 Provider 정책, 등록 및 조회 |
| `multi_ai_studio/providers/mock.py` | 외부 통신 없는 Mock AI 구현 |
| `multi_ai_studio/providers/gemini.py` | 무료 등급 지원 모델 제한, Gemini REST 호출, 문맥 변환과 오류 처리 |
| `multi_ai_studio/repositories/memory.py` | 불변 스냅샷과 버전 검사를 사용하는 메모리 대화 저장소 |
| `multi_ai_studio/services/conversation.py` | 순차 AI 실행, 요청 문맥 구성, 턴 단위 저장 |
| `tests/test_providers.py` | 무료 정책과 Provider 등록·조회, 결정적 Mock 응답 테스트 |
| `tests/test_repository.py` | 기록 격리·불변성·버전 충돌 테스트 |
| `tests/test_conversation.py` | 순차 실행·문맥 전달·실패 시 전체 턴 저장 취소 테스트 |
| `tests/test_config_cli.py` | 환경 설정과 네트워크 없는 CLI 실행 테스트 |
| `tests/test_gemini.py` | Gemini 요청·응답·오류·서비스·CLI 모의 테스트 |
| `tests/test_dotenv.py` | `.env` 자동 로딩·우선순위·보존·비밀값 비노출 테스트 |
| `tests/fakes.py` | 요청을 기록하거나 실패를 재현하는 테스트용 Provider |
| 하위 패키지의 `__init__.py` | 패키지 경계와 모듈 설명 정의 |
| `docs/architecture.md` | 의존성 경계, 저장 동작과 향후 확장 방향 |

## 무료 Provider 추가 원칙

새 어댑터는 `AIProvider` 인터페이스를 구현하고, 명시적으로 무료인 메타데이터로 등록해야 합니다. 등록소는 유료 또는 요금이 확인되지 않은 Provider를 거부하며, 무료 정책을 해제하는 옵션은 제공하지 않습니다.

무료 메타데이터는 코드에서 선언하는 계약이므로 외부 서비스의 실제 청구 조건까지 검증하지는 못합니다. 어댑터를 추가하기 전에 해당 API의 공식 무료 조건과 할당량을 확인해야 합니다. 할당량을 소진하면 실패를 반환하고, 유료 모델이나 유료 경로로 자동 전환하지 않습니다. 무료 서비스와 요금 조건은 변경될 수 있으므로 실제 연동 시 다시 확인해야 합니다.

## 구조의 한계와 다음 단계

메모리 저장소의 대화는 프로세스를 종료하면 사라집니다. 버전 검사는 같은 프로세스의 충돌을 감지하는 장치이며 여러 서버 인스턴스 사이의 공유 저장소를 제공하지 않습니다. 문맥 제한은 메시지 개수 기준이며, 실제 모델의 토큰 한도나 요약 기능은 아직 다루지 않습니다.

Gemini 연결은 Google 공식 [모델 문서](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite), [generateContent REST 규격](https://aistudio.google.com/api-reference/generate-content/generate-content), [API 키 문서](https://aistudio.google.com/docs/api-key), [오류 코드 문서](https://aistudio.google.com/docs/api-errors)를 참고했습니다. HTTP 호출은 SDK 대신 `httpx`로 구현해 요청 형식과 재시도·전환 여부를 직접 제어합니다.

현재 Provider와 저장소 인터페이스는 동기 방식입니다. FastAPI를 연결할 때는 비동기 어댑터로 전환하거나 작업을 스레드풀로 분리해 요청 처리 루프를 막지 않도록 해야 합니다. PostgreSQL 저장소, 컨테이너 이미지와 Kubernetes 배포 구성은 실제 연동 단계에서 추가합니다. 세부 방향은 [아키텍처 문서](docs/architecture.md)에 정리했습니다.
