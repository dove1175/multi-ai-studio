"""Configuration tests use temporary .env files, never the user's project .env."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from multi_ai_studio.config import Settings

FAKE_KEY = "unit-test-key-not-a-real-credential"


class DotenvSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="multi-ai-studio-dotenv-test-")
        self.addCleanup(temporary.cleanup)
        self.env_file = Path(temporary.name) / ".env"

    def write_env(self, text: str) -> None:
        self.env_file.write_text(text, encoding="utf-8")

    def test_normal_startup_automatically_reads_project_env(self) -> None:
        self.write_env(
            f"STUDIO_PROVIDER=gemini\nGEMINI_API_KEY={FAKE_KEY}\n"
            "GEMINI_MODEL=gemini-3.1-flash-lite\nGEMINI_TIMEOUT_SECONDS=12.5\n"
        )
        with (
            patch("multi_ai_studio.config.DEFAULT_ENV_FILE", self.env_file),
            patch.dict(os.environ, {}, clear=True),
        ):
            settings = Settings.from_env()
            self.assertNotIn("GEMINI_API_KEY", os.environ)
        self.assertEqual(settings.provider_id, "gemini")
        self.assertEqual(settings.gemini_api_key, FAKE_KEY)
        self.assertEqual(settings.gemini_model, "gemini-3.1-flash-lite")
        self.assertEqual(settings.gemini_timeout_seconds, 12.5)

    def test_os_environment_has_precedence_over_dotenv(self) -> None:
        self.write_env(
            f"STUDIO_PROVIDER=gemini\nGEMINI_API_KEY={FAKE_KEY}\n"
            "STUDIO_MAX_HISTORY_MESSAGES=5\n"
        )
        with patch.dict(os.environ, {
            "STUDIO_PROVIDER": "mock", "STUDIO_MAX_HISTORY_MESSAGES": "9"
        }, clear=True):
            settings = Settings.from_env(env_file=self.env_file)
        self.assertEqual(settings.provider_id, "mock")
        self.assertEqual(settings.max_history_messages, 9)

    def test_existing_env_file_is_never_modified(self) -> None:
        self.write_env(f"# preserve comment\nSTUDIO_PROVIDER=mock\nGEMINI_API_KEY={FAKE_KEY}\n")
        before = self.env_file.read_bytes()
        Settings.from_env({}, env_file=self.env_file)
        Settings.from_env({"STUDIO_PROVIDER": "mock"}, env_file=self.env_file)
        self.assertEqual(self.env_file.read_bytes(), before)

    def test_missing_env_file_is_optional_and_never_created(self) -> None:
        settings = Settings.from_env({}, env_file=self.env_file)
        self.assertEqual(settings.provider_id, "mock")
        self.assertEqual(settings.gemini_api_key, "")
        self.assertEqual(settings.gemini_model, "gemini-3.1-flash-lite")
        self.assertFalse(self.env_file.exists())

    def test_explicit_mapping_is_isolated_from_local_env(self) -> None:
        with patch(
            "multi_ai_studio.config.dotenv_values",
            side_effect=AssertionError("project .env must not be read"),
        ):
            settings = Settings.from_env({})
        self.assertEqual(settings.provider_id, "mock")

    def test_quoted_values_comments_and_utf8_bom_are_supported(self) -> None:
        self.env_file.write_text(
            '\ufeff# test configuration\nexport STUDIO_PROVIDER="gemini"\n'
            f"GEMINI_API_KEY='{FAKE_KEY}' # local key\n",
            encoding="utf-8",
        )
        settings = Settings.from_env({}, env_file=self.env_file)
        self.assertEqual(settings.provider_id, "gemini")
        self.assertEqual(settings.gemini_api_key, FAKE_KEY)

    def test_settings_repr_excludes_api_key(self) -> None:
        settings = Settings(provider_id="gemini", gemini_api_key=FAKE_KEY)
        self.assertNotIn(FAKE_KEY, repr(settings))
        self.assertNotIn("gemini_api_key", repr(settings))

    def test_mock_does_not_require_a_key(self) -> None:
        settings = Settings.from_env({"STUDIO_PROVIDER": "mock"})
        self.assertEqual(settings.gemini_api_key, "")

    def test_gemini_requires_its_own_nonblank_key(self) -> None:
        for key in ("", "   "):
            with self.subTest(key=key), self.assertRaises(ValueError):
                Settings.from_env({"STUDIO_PROVIDER": "gemini", "GEMINI_API_KEY": key})
        with self.assertRaises(ValueError):
            Settings.from_env({"STUDIO_PROVIDER": "gemini", "GOOGLE_API_KEY": FAKE_KEY})

    def test_invalid_timeout_values_have_sanitized_errors(self) -> None:
        for value in ("0", "-1", "nan", "inf", FAKE_KEY):
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as caught:
                    Settings.from_env({"GEMINI_TIMEOUT_SECONDS": value})
                self.assertNotIn(FAKE_KEY, str(caught.exception))

    def test_unreadable_env_has_a_sanitized_error(self) -> None:
        with (
            patch("multi_ai_studio.config.dotenv_values", side_effect=OSError(FAKE_KEY)),
            self.assertRaises(ValueError) as caught,
        ):
            Settings.from_env({}, env_file=self.env_file)
        self.assertNotIn(FAKE_KEY, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
