"""Small terminal demo; the application service contains no console code."""

import argparse
import sys
from collections.abc import Sequence

from multi_ai_studio.bootstrap import build_agents, build_service
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import StudioError


def _positive_integer(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("양의 정수를 입력하세요.") from None
    if number <= 0:
        raise argparse.ArgumentTypeError("양의 정수를 입력하세요.")
    return number


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mock, Gemini, Groq 에이전트가 문맥을 공유하는 CLI 데모")
    parser.add_argument("--prompt", default="클라우드 엔지니어 포트폴리오 구조를 제안해 줘")
    parser.add_argument("--rounds", type=_positive_integer, default=1)
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env()
        service = build_service(settings)
        agents = build_agents(settings)
        conversation = service.start_conversation()
        print(f"conversation_id={conversation.conversation_id}")
        for turn_number in range(1, args.rounds + 1):
            prompt = args.prompt if turn_number == 1 else f"{args.prompt} (후속 요청 {turn_number})"
            result = service.run_turn(conversation.conversation_id, prompt, agents)
            print(f"turn={turn_number} version={result.version}")
            for message in result.messages:
                print(
                    f"{message.agent_id} [provider={message.provider_id} "
                    f"model={message.model_name or 'unknown'}]: {message.content}"
                )
                details = (
                    f"  finish_reason={message.finish_reason or 'unknown'} "
                    f"output_token_limit={message.output_token_limit or 'n/a'}"
                )
                if message.completion_tokens is not None:
                    details += f" completion_tokens={message.completion_tokens}"
                if message.reasoning_tokens is not None:
                    details += f" reasoning_tokens={message.reasoning_tokens}"
                print(details)
                if message.is_truncated:
                    setting = (
                        "GROQ_MAX_COMPLETION_TOKENS"
                        if message.provider_id == "groq" else "GEMINI_MAX_OUTPUT_TOKENS"
                    )
                    print(
                        f"  [응답 잘림] 토큰 한도로 응답이 잘렸습니다. {setting} 설정을 확인하세요. "
                        "필요하면 직접 다시 실행하세요. 자동 재호출하지 않습니다."
                    )
        return 0
    except (StudioError, ValueError) as error:
        print(f"실행 오류: {error}", file=sys.stderr)
        return 1
