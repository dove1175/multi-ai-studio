"""Run court-related checks without reading .env, DB or real credential stores.

Usage: python -B -m tests.run_court_checks
"""
import unittest
from unittest.mock import patch

from multi_ai_studio.chatgpt.config import ChatGPTConfig


def main():
    original = ChatGPTConfig.from_env
    forbidden = AssertionError("Secret dotenv files are forbidden in court checks")
    with (
        patch.object(ChatGPTConfig, "from_env", side_effect=lambda **kw: original(environ={}, **kw)),
        patch("multi_ai_studio.chatgpt.config.dotenv_values", side_effect=forbidden),
        patch("multi_ai_studio.config.dotenv_values", side_effect=forbidden),
    ):
        suite = unittest.defaultTestLoader.loadTestsFromNames([
            "tests.test_court_stream", "tests.test_court", "tests.test_conversation",
            "tests.test_api", "tests.test_chatgpt_provider", "tests.test_chatgpt_api",
        ])
        return unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(not main())
