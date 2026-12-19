"""Small terminal demo; the application service contains no console code."""

import argparse
import sys
from collections.abc import Sequence

from multi_ai_studio.bootstrap import build_service
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import StudioError
from multi_ai_studio.domain.models import AgentConfig


def _positive_integer(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("양의 정수를 입력하세요.") from None
    if number <= 0:
        raise argparse.ArgumentTypeError("양의 정수를 입력하세요.")
    return number


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mock 또는 Gemini 에이전트 두 개가 문맥을 공유하는 CLI 데모")
    parser.add_argument("--prompt", default="클라우드 엔지니어 포트폴리오 구조를 제안해 줘")
    parser.add_argument("--rounds", type=_positive_integer, default=1)
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env()
        service = build_service(settings)
        agents = (
            AgentConfig("planner", "사용자 요구사항에 맞는 실행 계획을 제안하세요.", settings.provider_id),
            AgentConfig("reviewer", "앞선 AI의 답변을 검토하고 개선점을 제안하세요.", settings.provider_id),
        )
        conversation = service.start_conversation()
        print(f"conversation_id={conversation.conversation_id}")
        for turn_number in range(1, args.rounds + 1):
            prompt = args.prompt if turn_number == 1 else f"{args.prompt} (후속 요청 {turn_number})"
            result = service.run_turn(conversation.conversation_id, prompt, agents)
            print(f"turn={turn_number} version={result.version}")
            for message in result.messages:
                print(f"{message.agent_id}: {message.content}")
        return 0
    except (StudioError, ValueError) as error:
        print(f"실행 오류: {error}", file=sys.stderr)
        return 1
