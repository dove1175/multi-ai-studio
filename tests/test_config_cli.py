import io
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from multi_ai_studio.bootstrap import build_service
from multi_ai_studio.cli import main
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import ProviderNotFoundError


class SettingsTests(unittest.TestCase):
    def test_empty_environment_uses_offline_defaults(self) -> None:
        settings = Settings.from_env({})
        self.assertEqual(settings.provider_id, "mock")
        self.assertEqual(settings.max_history_messages, 50)

    def test_environment_values_are_loaded_explicitly(self) -> None:
        settings = Settings.from_env(
            {"STUDIO_PROVIDER": "mock", "STUDIO_MAX_HISTORY_MESSAGES": "7"}
        )
        self.assertEqual(settings.provider_id, "mock")
        self.assertEqual(settings.max_history_messages, 7)

    def test_invalid_history_limits_fail_early(self) -> None:
        for value in ("0", "-1", "invalid", ""):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    Settings.from_env({"STUDIO_MAX_HISTORY_MESSAGES": value})

    def test_blank_provider_id_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Settings.from_env({"STUDIO_PROVIDER": "   "})

    def test_unregistered_provider_does_not_fall_back_to_mock(self) -> None:
        with self.assertRaises(ProviderNotFoundError):
            build_service(Settings(provider_id="missing"))


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        # Preserve the original tests while isolating any local secrets/settings.
        dotenv_patch = patch("multi_ai_studio.config.dotenv_values", return_value={})
        dotenv_patch.start()
        self.addCleanup(dotenv_patch.stop)

    def test_demo_runs_without_api_keys_or_network(self) -> None:
        output = io.StringIO()
        errors = io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("socket.socket", side_effect=AssertionError("network is forbidden")),
            redirect_stdout(output),
            redirect_stderr(errors),
        ):
            code = main(["--prompt", "offline demo", "--rounds", "2"])
        self.assertEqual(code, 0)
        self.assertIn("offline demo", output.getvalue())
        self.assertEqual(errors.getvalue(), "")

    def test_invalid_configuration_returns_error_status(self) -> None:
        output = io.StringIO()
        errors = io.StringIO()
        with (
            patch.dict(os.environ, {"STUDIO_PROVIDER": "missing"}, clear=True),
            redirect_stdout(output),
            redirect_stderr(errors),
        ):
            code = main(["--prompt", "question"])
        self.assertEqual(code, 1)
        self.assertTrue(errors.getvalue().strip())
        self.assertNotIn("Traceback", errors.getvalue())

    def test_nonpositive_rounds_are_rejected_by_argument_parser(self) -> None:
        with (
            patch.dict(os.environ, {}, clear=True),
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as caught,
        ):
            main(["--rounds", "0"])
        self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
