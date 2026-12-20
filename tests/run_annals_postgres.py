"""Opt-in disposable DB checks, with project-secret and real-HTTP access blocked.

Set STUDIO_COURT_TEST_PORT to the newly allocated disposable container port.
Credentials and random-schema isolation are defined in test_court_postgres.py.
"""

import os
import sys
import unittest
from unittest.mock import patch

from tests.run_offline import guard_secrets, isolated_values


if __name__ == "__main__":
    if not os.environ.get("STUDIO_COURT_TEST_PORT"):
        raise SystemExit("STUDIO_COURT_TEST_PORT must point to a disposable test database.")
    sys.addaudithook(guard_secrets)
    with (patch("dotenv.dotenv_values", side_effect=isolated_values),
          patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("No real AI HTTP"))):
        suite = unittest.defaultTestLoader.loadTestsFromName("tests.test_court_postgres")
        raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
