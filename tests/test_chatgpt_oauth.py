"""OAuth lifecycle, OIDC correctness and credential persistence use only fake tokens."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives.asymmetric import rsa

from multi_ai_studio.chatgpt.client import OAuthHttp
from multi_ai_studio.chatgpt.config import ChatGPTConfig, ISSUER, RESOURCE
from multi_ai_studio.chatgpt.errors import ChatGPTError
from multi_ai_studio.chatgpt.service import ChatGPTSessions
from multi_ai_studio.chatgpt.vault import CredentialVault
from tests.chatgpt_fakes import BINDING, CLIENT_ID, begin, login, make_sessions, signed_id


class ChatGPTOAuthTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="studio-siwc-test-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / "auth"
        self.sessions, self.fake = make_sessions(self.directory)
        blocker = patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("Real HTTP forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)

    def assert_code(self, code, function, *args, **kwargs):
        with self.assertRaises(ChatGPTError) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        self.assertNotIn("test-access-token", str(caught.exception))
        self.assertNotIn("test-refresh-token", str(caught.exception))
        return caught.exception

    def test_dynamic_registration_pkce_scopes_and_stable_host(self):
        first, params = begin(self.sessions, self.fake)
        self.assertEqual(params["client_id"], "dynamic_agent_client")
        self.assertEqual(params["agent_name_hint"], "multi-ai-studio")
        self.assertTrue(params["ext_agent_host_id"].startswith("urn:uuid:"))
        self.assertEqual(params["resource"], RESOURCE)
        self.assertEqual(params["code_challenge_method"], "S256")
        self.assertEqual(params["redirect_uri"], "http://127.0.0.1:8000/auth/callback")
        self.assertIn("chatgpt.tokens.use.direct", params["scope"].split())
        self.assertNotIn("code_verifier", params)
        self.assertNotIn("client_secret", params)
        second, other = begin(self.sessions, self.fake)
        self.assertNotEqual(first["attempt_id"], second["attempt_id"])
        self.assertNotEqual(params["state"], other["state"])
        self.assertNotEqual(params["nonce"], other["nonce"])
        self.assertNotEqual(params["code_challenge"], other["code_challenge"])
        self.assertEqual(params["ext_agent_host_id"], other["ext_agent_host_id"])
        self.assertEqual(self.fake.token_forms, [])

    def test_valid_callback_saves_only_validated_identity_and_issued_client(self):
        account, _, params = login(self.sessions, self.fake)
        form = self.fake.token_forms[0]
        self.assertEqual(form["client_id"], CLIENT_ID)
        self.assertEqual(form["redirect_uri"], params["redirect_uri"])
        self.assertEqual(form["resource"], RESOURCE)
        self.assertNotIn("client_secret", form)
        with self.sessions.vault.locked() as store:
            profile = store["accounts"][account]
            self.assertEqual(profile["subject"], "test-subject")
            self.assertEqual(profile["issuer"], ISSUER)
            self.assertEqual(profile["client_id"], CLIENT_ID)
            self.assertNotIn("email", profile)
            self.assertNotIn("name", profile)

    def test_wrong_state_or_browser_binding_never_exchanges_code(self):
        _, params = begin(self.sessions, self.fake)
        for state, binding in (("wrong-state", BINDING), (params["state"], "another-browser")):
            self.assert_code("chatgpt_state_invalid", self.sessions.callback,
                             {"state": state, "code": "test-code", "client_id": CLIENT_ID}, binding)
        self.assertEqual(self.fake.token_forms, [])

    def test_callback_is_one_time_and_denial_does_not_exchange(self):
        started, params = begin(self.sessions, self.fake)
        self.assert_code("chatgpt_permission_required", self.sessions.callback,
                         {"state": params["state"], "error": "access_denied"}, BINDING)
        self.assertEqual(self.sessions.attempt_status(started["attempt_id"], BINDING)["phase"], "failed")
        self.assert_code("chatgpt_state_invalid", self.sessions.callback,
                         {"state": params["state"], "code": "test-code", "client_id": CLIENT_ID}, BINDING)
        self.assertFalse(self.fake.token_forms)

    def test_missing_or_dynamic_issued_client_is_rejected(self):
        for client in (None, "dynamic_agent_client", "invalid\nclient"):
            _, params = begin(self.sessions, self.fake)
            self.assert_code("chatgpt_auth_failed", self.sessions.callback, {
                "state": params["state"], "code": "test-code", "client_id": client,
            }, BINDING)
        self.assertFalse(self.fake.token_forms)

    def test_nonce_issuer_audience_expiration_and_signature_are_validated(self):
        another_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        for change in (
            {"nonce": "wrong"}, {"iss": "https://untrusted.example"}, {"aud": "another-client"},
            {"exp": int(time.time()) - 120}, {"key": another_key},
        ):
            with self.subTest(case=next(iter(change))):
                _, params = begin(self.sessions, self.fake)
                options = dict(change)
                nonce = options.pop("nonce", params["nonce"])
                self.fake.token_override = {"id_token": signed_id(CLIENT_ID, nonce, **options)}
                self.assert_code("chatgpt_auth_failed", self.sessions.callback, {
                    "state": params["state"], "code": "test-code", "client_id": CLIENT_ID,
                }, BINDING)
                self.assertIsNone(self.sessions.status()["active_account_id"])
        self.fake.token_override = {}

    def test_new_signin_does_not_replace_current_account_until_validated(self):
        active, _, _ = login(self.sessions, self.fake)
        self.fake.subject = "different-subject"
        _, params = begin(self.sessions, self.fake, account_id=active)
        self.assert_code("chatgpt_auth_failed", self.sessions.callback,
                         {"state": params["state"], "code": "test-code", "client_id": CLIENT_ID}, BINDING)
        self.assertEqual(self.sessions.status()["active_account_id"], active)
        self.assertTrue(self.sessions.status()["accounts"][0]["connected"])

    def test_reauthorization_reuses_client_and_host_without_token_hints(self):
        account, _, first = login(self.sessions, self.fake)
        _, returning = begin(self.sessions, self.fake, account_id=account)
        self.assertEqual(returning["client_id"], CLIENT_ID)
        self.assertEqual(returning["ext_agent_host_id"], first["ext_agent_host_id"])
        self.assertNotIn("agent_name_hint", returning)
        self.assertNotIn("id_token_hint", returning)
        self.assertNotIn("prompt", returning)
        self.assertNotIn("login_hint", returning)

    def test_reauthorization_cannot_replace_issued_client(self):
        account, _, _ = login(self.sessions, self.fake)
        _, params = begin(self.sessions, self.fake, account_id=account)
        count = len(self.fake.token_forms)
        self.assert_code("chatgpt_auth_failed", self.sessions.callback,
                         {"state": params["state"], "code": "test-code", "client_id": "oaiapp_other"}, BINDING)
        self.assertEqual(len(self.fake.token_forms), count)

    def test_explicit_consent_uses_supported_prompt_only(self):
        account, _, _ = login(self.sessions, self.fake)
        _, params = begin(self.sessions, self.fake, account_id=account, consent=True)
        self.assertEqual(params["prompt"], "consent")
        self.assertNotIn("force_reconsent", params)

    def test_invalid_grant_can_retry_with_retained_issued_id_and_fresh_pkce(self):
        started, params = begin(self.sessions, self.fake)
        self.fake.token_error = "invalid_grant"
        self.assert_code("chatgpt_auth_failed", self.sessions.callback,
                         {"state": params["state"], "code": "test-code", "client_id": CLIENT_ID}, BINDING)
        retry = self.sessions.start(BINDING, retry_attempt_id=started["attempt_id"])
        retried = parse_qs(urlsplit(self.sessions.authorize_url(retry["attempt_id"], BINDING)).query)
        self.assertEqual(retried["client_id"], [CLIENT_ID])
        self.assertNotIn("agent_name_hint", retried)
        self.assertNotEqual(retried["state"], [params["state"]])

    def test_identity_without_plan_permission_is_retained_but_cannot_infer(self):
        self.fake.scopes = "openid profile email"
        self.fake.token_override = {"refresh_token": None}
        account, _, _ = login(self.sessions, self.fake, acknowledge=False)
        status = self.sessions.status()["accounts"][0]
        self.assertTrue(status["connected"])
        self.assertFalse(status["plan_usage_enabled"])
        self.assert_code("chatgpt_permission_required", self.sessions.token, account_id=account, inference=True)
        self.assertFalse(self.fake.inferences)

    def test_plan_confirmation_is_required_and_separate_from_welcome(self):
        account, _, _ = login(self.sessions, self.fake, acknowledge=False)
        self.assert_code("chatgpt_plan_confirmation_required", self.sessions.token, account_id=account, inference=True)
        self.sessions.acknowledge_welcome(account)
        self.assertFalse(self.sessions.status()["accounts"][0]["welcome_required"])
        self.assert_code("chatgpt_plan_confirmation_required", self.sessions.token, account_id=account, inference=True)
        self.sessions.acknowledge_plan_only(account)
        self.assertEqual(self.sessions.token(account_id=account, inference=True).account_id, account)
        self.assertFalse(self.fake.inferences)

    def test_model_catalog_uses_oauth_and_preserves_visible_server_order(self):
        account, _, _ = login(self.sessions, self.fake)
        catalog = self.sessions.models(account_id=account)
        self.assertEqual([item["slug"] for item in catalog["models"]], ["test-plan-a", "test-plan-b"])
        request = self.fake.requests[-1]
        self.assertEqual(request.headers["authorization"], "Bearer test-access-token")
        self.assertEqual(str(request.url), RESOURCE + "/models")

    def test_host_id_and_profile_restore_in_new_instance(self):
        account, _, params = login(self.sessions, self.fake)
        restored = ChatGPTSessions(self.sessions.config, http=self.sessions.http)
        self.assertEqual(restored.status()["active_account_id"], account)
        _, returning = begin(restored, self.fake, account_id=account)
        self.assertEqual(returning["ext_agent_host_id"], params["ext_agent_host_id"])
        self.assertEqual(returning["client_id"], CLIENT_ID)

    def test_windows_credentials_are_dpapi_encrypted_or_posix_owner_only(self):
        login(self.sessions, self.fake)
        payload = self.sessions.vault.path.read_bytes()
        if os.name == "nt":
            self.assertTrue(payload.startswith(b"STUDIO-DPAPI-1\n"))
            self.assertNotIn(b"test-access-token", payload)
            self.assertNotIn(b"test-refresh-token", payload)
        else:
            self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
            self.assertEqual(self.sessions.vault.path.stat().st_mode & 0o777, 0o600)

    def test_atomic_write_failure_preserves_prior_credentials(self):
        account, _, _ = login(self.sessions, self.fake)
        before = self.sessions.vault.path.read_bytes()
        with patch("multi_ai_studio.chatgpt.vault.os.replace", side_effect=OSError("private file error")):
            self.assert_code("chatgpt_storage_unavailable", self.sessions.activate, account)
        self.assertEqual(self.sessions.vault.path.read_bytes(), before)
        self.assertFalse(list(self.directory.glob(".credentials-*")))

    def expire(self, account):
        with self.sessions.vault.locked() as store:
            store["accounts"][account]["tokens"]["expires_at"] = time.time() - 1

    def test_refresh_rotates_credentials_atomically_and_omits_scope(self):
        account, _, _ = login(self.sessions, self.fake)
        self.expire(account)
        grant = self.sessions.token(account_id=account, inference=True)
        self.assertEqual(grant.access_token, "test-access-renewed")
        form = self.fake.token_forms[-1]
        self.assertEqual(form["grant_type"], "refresh_token")
        self.assertEqual(form["client_id"], CLIENT_ID)
        self.assertEqual(form["resource"], RESOURCE)
        self.assertNotIn("scope", form)
        with self.sessions.vault.locked() as store:
            self.assertEqual(store["accounts"][account]["tokens"]["refresh_token"], "test-refresh-replacement")

    def test_concurrent_instances_serialize_rotating_refresh(self):
        account, _, _ = login(self.sessions, self.fake)
        self.expire(account)
        self.fake.refresh_delay = 0.1
        other = ChatGPTSessions(self.sessions.config, http=self.sessions.http)
        with ThreadPoolExecutor(max_workers=2) as executor:
            grants = list(executor.map(lambda manager: manager.token(account_id=account), [self.sessions, other]))
        self.assertTrue(all(grant.access_token == "test-access-renewed" for grant in grants))
        self.assertEqual(sum(form["grant_type"] == "refresh_token" for form in self.fake.token_forms), 1)

    def test_terminal_refresh_failure_clears_tokens_but_retains_registration(self):
        account, _, params = login(self.sessions, self.fake)
        self.expire(account)
        self.fake.refresh_error = "invalid_grant"
        self.assert_code("chatgpt_auth_failed", self.sessions.token, account_id=account)
        with self.sessions.vault.locked() as store:
            self.assertIsNone(store["accounts"][account]["tokens"])
            self.assertEqual(store["accounts"][account]["client_id"], CLIENT_ID)
            self.assertEqual(store["host_id"], params["ext_agent_host_id"])

    def test_refresh_reduced_scopes_keeps_latest_rotating_tokens(self):
        account, _, _ = login(self.sessions, self.fake)
        self.expire(account)
        self.fake.refresh_scope = "openid profile email offline_access"
        self.assert_code("chatgpt_permission_required", self.sessions.token, account_id=account)
        with self.sessions.vault.locked() as store:
            self.assertEqual(store["accounts"][account]["tokens"]["refresh_token"], "test-refresh-replacement")

    def test_revoke_failure_clears_locally_and_reports_unconfirmed_remote_session(self):
        account, _, params = login(self.sessions, self.fake)
        self.fake.revoke_status = 503
        outcome = self.sessions.disconnect(account)
        self.assertTrue(outcome["local_tokens_cleared"])
        self.assertFalse(outcome["remote_revocation_confirmed"])
        self.assertFalse(self.sessions.status()["accounts"][0]["connected"])
        _, returning = begin(self.sessions, self.fake, account_id=account)
        self.assertEqual(returning["client_id"], CLIENT_ID)
        self.assertEqual(returning["ext_agent_host_id"], params["ext_agent_host_id"])

    def test_browser_session_is_separate_and_bound_to_verified_account(self):
        first, _, _ = login(self.sessions, self.fake)
        cookie = self.sessions.browser_session(first)
        self.fake.subject = "another-test-subject"
        second, _, _ = login(self.sessions, self.fake, client_id="oaiapp_second_registration")
        self.assertEqual(self.sessions.authorize_browser(cookie, first), first)
        self.assert_code("chatgpt_authentication_required", self.sessions.authorize_browser, cookie, second)
        self.assert_code("chatgpt_authentication_required", self.sessions.authorize_browser, "invalid", first)
        public = self.sessions.browser_status(cookie)
        self.assertIsNone(public["active_account_id"])
        self.assertFalse(next(a for a in public["accounts"] if a["account_id"] == second)["connected"])
        self.assertNotIn(cookie, str(public))
        self.assertNotIn("test-access-token", str(public))

    def test_cancelled_attempt_never_exchanges(self):
        started, params = begin(self.sessions, self.fake)
        self.sessions.cancel(started["attempt_id"], BINDING)
        self.assert_code("chatgpt_state_invalid", self.sessions.callback,
                         {"state": params["state"], "code": "test-code", "client_id": CLIENT_ID}, BINDING)
        self.assertFalse(self.fake.token_forms)

    def test_earliest_refresh_time_blocks_premature_renewal(self):
        from datetime import datetime, timezone
        future = time.time() + 3600
        self.fake.token_override = {"earliest_refresh_at": datetime.fromtimestamp(future, timezone.utc).isoformat()}
        account, _, _ = login(self.sessions, self.fake)
        self.expire(account)
        self.assert_code("chatgpt_refresh_not_ready", self.sessions.token, account_id=account)
        self.assertEqual(sum(form["grant_type"] == "refresh_token" for form in self.fake.token_forms), 0)
        self.assertTrue(self.sessions.status()["accounts"][0]["connected"])

    def test_callback_uri_rejects_non_loopback_and_project_credential_paths(self):
        for uri in ("https://example.com/auth/callback", "http://localhost:8000/auth/callback",
                    "http://127.0.0.1:8000/callback", "http://127.0.0.1:8000/auth/callback?x=1"):
            with self.assertRaises(ValueError):
                ChatGPTConfig(self.directory, uri)
        with self.assertRaises(ValueError):
            ChatGPTConfig(Path.cwd() / "secrets", "http://127.0.0.1:8000/auth/callback")


if __name__ == "__main__":
    unittest.main()
