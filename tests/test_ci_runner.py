"""Safety checks for the opt-in CI DB runner; no database connection needed."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests import run_ci_postgres


class CiPostgresRunnerTests(unittest.TestCase):
    def test_missing_or_invalid_port_is_rejected_before_tests_run(self):
        for value in ("", "0", "65536", "postgres:5432", "-1", "５４３２"):
            with self.subTest(port=value), patch.dict(
                os.environ, {"STUDIO_CI_POSTGRES_PORT": value}, clear=True
            ), patch.object(run_ci_postgres.unittest.defaultTestLoader, "discover") as discover:
                with self.assertRaisesRegex(SystemExit, "disposable loopback"):
                    run_ci_postgres.main()
                discover.assert_not_called()

    def test_dotenv_files_are_rejected_even_with_explicit_test_port(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in (".env", ".env.db"):
                with self.subTest(file=name):
                    fixture = root / name
                    fixture.touch()
                    with (patch.object(run_ci_postgres, "ROOT", root),
                          patch.dict(os.environ, {"STUDIO_CI_POSTGRES_PORT": "5432"}),
                          patch.object(run_ci_postgres.unittest.defaultTestLoader, "discover") as discover):
                        with self.assertRaisesRegex(SystemExit, "clean checkout"):
                            run_ci_postgres.main()
                        discover.assert_not_called()
                    fixture.unlink()
