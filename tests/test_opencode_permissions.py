"""Static regressions for the project's exact-command OpenCode V2 allowlist."""

import json
import unittest
from fnmatch import fnmatchcase
from pathlib import Path


class OpenCodePermissionTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((Path(__file__).resolve().parents[1] / "opencode.json").read_text(encoding="utf-8"))

    def effect(self, action, resource):
        effect = "ask"
        for rule in self.config["permissions"]:
            if fnmatchcase(action, rule["action"]) and fnmatchcase(resource, rule["resource"]):
                effect = rule["effect"]
        return effect

    def test_safe_queries_are_exact_not_broad_shell_prefixes(self):
        for command in ("pwd", "pwd -P", "git status", "git status --short", "git status --porcelain",
                        "git status --short --branch", "git diff --stat", "git diff --cached --stat",
                        "git diff --no-ext-diff --stat", "git ls-files", "git ls-files --cached"):
            self.assertEqual(self.effect("shell", command), "allow", command)
        for rule in self.config["permissions"]:
            if rule["action"] == "shell" and rule["effect"] == "allow":
                self.assertNotIn("*", rule["resource"])
                self.assertNotIn("?", rule["resource"])

    def test_other_commands_still_require_approval(self):
        # This tests configured resources, not a reimplementation of OpenCode's scanner.
        for command in ("git diff", "git diff --stat --output=README.md", "git diff --stat -- .env",
                        "git ls-files --stage", "git status --short -- .env", "git show HEAD:.env",
                        "cat .env", "cat .env.db", "python -m tests.run_offline", "npm test",
                        "docker compose up -d", "git commit -m test", "git push", "git reset --hard",
                        "pwd > .env", "git status; cat .env", "eval 'git status'", "env", "printenv"):
            self.assertEqual(self.effect("shell", command), "ask", command)
        self.assertEqual(self.effect("grep", "secret"), "ask")

    def test_secret_denials_template_exception_and_provider_preserved(self):
        for action in ("read", "edit"):
            for path in (".env", ".env.db", ".env.local", "nested/.env", "nested/.env.db"):
                self.assertEqual(self.effect(action, path), "deny", (action, path))
            self.assertEqual(self.effect(action, ".env.example"), "allow")
        self.assertEqual(self.config["$schema"], "https://opencode.ai/config.json")
        self.assertEqual(self.config["providers"]["timely"]["env"], ["TIMELY_API_KEY"])
        self.assertEqual(self.config["model"], "timely/gpt-6.1-sol")
