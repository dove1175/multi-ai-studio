"""Terminal entry point for new conversations, persistence, and history."""

import argparse
import sys
from collections.abc import Sequence

from multi_ai_studio.bootstrap import build_agents, build_repository, build_service
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import StudioError
from multi_ai_studio.domain.models import Message, Role


def _positive_integer(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("양의 정수를 입력하세요.") from None
    if number <= 0:
        raise argparse.ArgumentTypeError("양의 정수를 입력하세요.")
    return number


def _print_message(message: Message) -> None:
    if message.role is not Role.ASSISTANT:
        print(f"{message.role.value}: {message.content}")
        return
    print(
        f"{message.office_name or message.agent_id} [provider={message.provider_id} "
        f"model={message.model_name or 'unknown'}]: {message.content}"
    )
    details = (
        f"  finish_reason={message.finish_reason or 'unknown'} "
        f"output_token_limit={message.output_token_limit or 'n/a'}"
    )
    if message.prompt_tokens is not None:
        details += f" prompt_tokens={message.prompt_tokens}"
    if message.completion_tokens is not None:
        details += f" completion_tokens={message.completion_tokens}"
    if message.reasoning_tokens is not None:
        details += f" reasoning_tokens={message.reasoning_tokens}"
    print(details)
    if message.is_truncated:
        setting = {
            "groq": "GROQ_MAX_COMPLETION_TOKENS",
            "timely_claude": "TIMELY_CLAUDE_MAX_TOKENS",
            "timely_gemini": "TIMELY_GEMINI_MAX_OUTPUT_TOKENS",
            "timely_solar": "TIMELY_SOLAR_MAX_TOKENS",
        }.get(message.provider_id, "GEMINI_MAX_OUTPUT_TOKENS")
        print(
            f"  [응답 잘림] 토큰 한도로 응답이 잘렸습니다. {setting} 설정을 확인하세요. "
            "필요하면 직접 다시 실행하세요. 자동 재호출하지 않습니다."
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI 에이전트의 대화와 저장 기록을 관리하는 CLI")
    parser.add_argument("--prompt", default="클라우드 엔지니어 포트폴리오 구조를 제안해 줘")
    parser.add_argument("--rounds", type=_positive_integer, default=1)
    parser.add_argument("--conversation-id", help="저장된 대화를 불러와 이어갑니다.")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--show-history", action="store_true", help="기록만 조회하며 AI를 호출하지 않습니다.")
    actions.add_argument("--init-db", action="store_true", help="PostgreSQL 스키마만 초기화합니다.")
    args = parser.parse_args(argv)
    if args.show_history and not args.conversation_id:
        parser.error("--show-history에는 --conversation-id가 필요합니다.")
    if args.init_db and args.conversation_id:
        parser.error("--init-db와 --conversation-id를 함께 사용할 수 없습니다.")

    try:
        settings = Settings.from_env(
            require_provider_keys=not (args.init_db or args.show_history)
        )
        if args.init_db:
            if settings.storage_id != "postgres":
                raise ValueError("--init-db는 STUDIO_STORAGE=postgres에서 사용하세요.")
            build_repository(settings)
            print("PostgreSQL 스키마 초기화를 완료했습니다. 기존 데이터를 유지합니다.")
            return 0
        if args.show_history:
            conversation = build_repository(settings).get(args.conversation_id)
            print(
                f"conversation_id={conversation.conversation_id} version={conversation.version} "
                f"message_count={len(conversation.messages)}"
            )
            for message in conversation.messages:
                print(f"created_at={message.created_at.isoformat()}")
                _print_message(message)
            return 0

        service = build_service(settings)
        agents = build_agents(settings)
        if args.conversation_id:
            conversation = service.get_conversation(args.conversation_id)
            print(f"loaded_messages={len(conversation.messages)}")
        else:
            conversation = service.start_conversation()
        print(f"conversation_id={conversation.conversation_id}")
        for turn_number in range(1, args.rounds + 1):
            prompt = args.prompt if turn_number == 1 else f"{args.prompt} (후속 요청 {turn_number})"
            result = service.run_turn(conversation.conversation_id, prompt, agents)
            print(f"turn={turn_number} version={result.version}")
            for message in result.messages:
                _print_message(message)
        return 0
    except (StudioError, ValueError) as error:
        print(f"실행 오류: {error}", file=sys.stderr)
        return 1
