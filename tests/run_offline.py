"""Run unit tests without reading project secrets or using real HTTP transports.

Usage: python -m tests.run_offline
Temporary dotenv fixtures remain supported; DB/Compose integration is excluded.
"""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import dotenv

ROOT = Path(__file__).resolve().parents[1]
PROTECTED = {ROOT / ".env", ROOT / ".env.db"}
original_values = dotenv.dotenv_values


def isolated_values(dotenv_path=None, *args, **kwargs):
    if dotenv_path is not None and Path(dotenv_path).resolve() in PROTECTED:
        return {}
    return original_values(dotenv_path, *args, **kwargs)


def guard_secrets(event, args):
    if event == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
        if Path(os.fsdecode(args[0])).resolve() in PROTECTED:
            raise AssertionError("Real project environment files must not be opened by offline tests.")


if __name__ == "__main__":
    os.environ["STUDIO_RUN_POSTGRES_TESTS"] = "0"
    os.environ["STUDIO_RUN_COMPOSE_TESTS"] = "0"
    os.environ.pop("STUDIO_COURT_TEST_PORT", None)
    sys.addaudithook(guard_secrets)
    with (patch("dotenv.dotenv_values", side_effect=isolated_values),
          patch("httpx.HTTPTransport.handle_request",
                side_effect=AssertionError("Real HTTP is forbidden in offline tests")),
          patch("httpx.AsyncHTTPTransport.handle_async_request",
                side_effect=AssertionError("Real HTTP is forbidden in offline tests"))):
        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
        result = unittest.TextTestRunner(verbosity=1).run(suite)
    sys.exit(not result.wasSuccessful())
