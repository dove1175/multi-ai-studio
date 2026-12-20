"""Run all PostgreSQL tests against an explicitly supplied disposable DB port.

Usage (clean checkout only): STUDIO_CI_POSTGRES_PORT=<port> python -m tests.run_ci_postgres
Start postgres:16 with court_test / court_test / court_test_only, no app volumes.
"""

import os
import sys
import unittest
from unittest.mock import patch

from tests.run_offline import ROOT, guard_secrets, isolated_values


def main():
    port = os.environ.get("STUDIO_CI_POSTGRES_PORT", "")
    if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise SystemExit("STUDIO_CI_POSTGRES_PORT must be a disposable loopback database port.")
    # CLI regression tests spawn a fresh Python process; parent patches cannot
    # protect that child. Refuse a working tree containing real dotenv files.
    if any((ROOT / name).exists() for name in (".env", ".env.db")):
        raise SystemExit("Use a clean checkout without .env or .env.db for CI database tests.")

    # Do not inherit provider keys, storage settings or production DB locations.
    for key in tuple(os.environ):
        if key.startswith(("STUDIO_", "POSTGRES_", "GEMINI_", "GROQ_", "TIMELY_", "CHATGPT_")):
            del os.environ[key]
    os.environ.update({
        "STUDIO_RUN_POSTGRES_TESTS": "1",
        "STUDIO_RUN_COMPOSE_TESTS": "0",
        "STUDIO_COURT_TEST_PORT": port,
        "STUDIO_STORAGE": "memory",
        "STUDIO_PROVIDER": "mock",
        "STUDIO_PLANNER_PROVIDER": "mock",
        "STUDIO_REVIEWER_PROVIDER": "mock",
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": port,
        "POSTGRES_DB": "court_test",
        "POSTGRES_USER": "court_test",
        "POSTGRES_PASSWORD": "court_test_only",
        "POSTGRES_SCHEMA": "ci_test",
        "PYTHONUTF8": "1",
    })
    sys.addaudithook(guard_secrets)
    with (patch("dotenv.dotenv_values", side_effect=isolated_values),
          patch("httpx.HTTPTransport.handle_request",
                side_effect=AssertionError("Real AI HTTP is forbidden in CI database tests")),
          patch("httpx.AsyncHTTPTransport.handle_async_request",
                side_effect=AssertionError("Real AI HTTP is forbidden in CI database tests"))):
        suite = unittest.defaultTestLoader.discover(
            str(ROOT / "tests"), pattern="test_*postgres*.py", top_level_dir=str(ROOT)
        )
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    # Opt-in integration tests must actually run, not silently pass as skipped.
    return not result.wasSuccessful() or not result.testsRun or bool(result.skipped)


if __name__ == "__main__":
    sys.exit(main())
