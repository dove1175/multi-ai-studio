"""Only test keys, identities, tokens and HTTPX MockTransport; no live OAuth."""

import json
import time
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt

from multi_ai_studio.chatgpt.client import OAuthHttp
from multi_ai_studio.chatgpt.config import (
    AUTHORIZE_URL, DISCOVERY_URL, ISSUER, JWKS_URL, RESOURCE, REVOKE_URL, SCOPES, TOKEN_URL, ChatGPTConfig,
)
from multi_ai_studio.chatgpt.service import ChatGPTSessions

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)
PUBLIC.update(kid="test-signing-key", use="sig", alg="RS256")
BINDING = "test-browser-binding"
CLIENT_ID = "oaiapp_test_registration"


def signed_id(client_id, nonce, *, subject="test-subject", key=KEY, **overrides):
    now = int(time.time())
    payload = {"iss": ISSUER, "aud": client_id, "sub": subject, "nonce": nonce,
               "iat": now, "exp": now + 3600, **overrides}
    return jwt.encode(payload, key, algorithm="RS256", headers={"kid": "test-signing-key"})


def completed(model="test-plan-a", text="Test subscription answer"):
    return {
        "status": "completed", "model": model,
        "output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]},
        ],
        "usage": {"input_tokens": 12, "output_tokens": 20, "output_tokens_details": {"reasoning_tokens": 4}},
    }


def sse(events):
    return "".join("event: " + event["type"] + "\ndata: " + json.dumps(event) + "\n\n" for event in events)


class FakeOpenAI:
    def __init__(self):
        self.requests = []
        self.token_forms = []
        self.inferences = []
        self.nonce = "unconfigured-test-nonce"
        self.subject = "test-subject"
        self.scopes = SCOPES
        self.token_error = None
        self.refresh_error = None
        self.refresh_delay = 0
        self.refresh_scope = SCOPES
        self.token_override = {}
        self.models_status = 200
        self.models_body = {"models": [
            {"slug": "test-plan-a", "display_name": "테스트 구독 모델 A", "visibility": "list"},
            {"slug": "test-hidden", "display_name": "Hidden", "visibility": "hide"},
            {"slug": "test-plan-b", "display_name": "테스트 구독 모델 B", "visibility": "list"},
        ]}
        self.inference_status = 200
        self.inference_error = {"error": {"code": "subscription_sharing_usage_limit_exceeded"}}
        self.events = None
        self.revoke_status = 200

    def handler(self, request):
        self.requests.append(request)
        url = str(request.url)
        if url == DISCOVERY_URL:
            return httpx.Response(200, json={
                "issuer": ISSUER, "authorization_endpoint": AUTHORIZE_URL, "token_endpoint": TOKEN_URL,
                "jwks_uri": JWKS_URL, "revocation_endpoint": REVOKE_URL,
            })
        if url == JWKS_URL:
            return httpx.Response(200, json={"keys": [PUBLIC]})
        if url == TOKEN_URL:
            form = {key: value[0] for key, value in parse_qs(request.content.decode()).items()}
            self.token_forms.append(form)
            refresh = form["grant_type"] == "refresh_token"
            failure = self.refresh_error if refresh else self.token_error
            if failure:
                return httpx.Response(400, json={"error": failure, "error_description": "private test diagnostic"})
            if refresh:
                time.sleep(self.refresh_delay)
                return httpx.Response(200, json={
                    "access_token": "test-access-renewed", "refresh_token": "test-refresh-replacement",
                    "token_type": "Bearer", "expires_in": 3600, "scope": self.refresh_scope,
                })
            return httpx.Response(200, json={
                "access_token": "test-access-token", "refresh_token": "test-refresh-token",
                "id_token": signed_id(form["client_id"], self.nonce, subject=self.subject),
                "token_type": "Bearer", "expires_in": 3600, "scope": self.scopes,
                **self.token_override,
            })
        if url == RESOURCE + "/models":
            return httpx.Response(self.models_status, json=self.models_body, headers={"x-request-id": "req_testmodels"})
        if url == RESOURCE + "/responses":
            body = json.loads(request.content)
            self.inferences.append(body)
            if self.inference_status != 200:
                return httpx.Response(self.inference_status, json=self.inference_error,
                                      headers={"x-request-id": "req_testinference"})
            events = self.events if self.events is not None else [
                {"type": "response.output_text.delta", "delta": "partial text"},
                {"type": "response.completed", "response": completed(body["model"], "Test answer " + str(len(self.inferences)))},
            ]
            return httpx.Response(200, content=sse(events), headers={
                "content-type": "text/event-stream", "x-request-id": "req_testinference",
            })
        if url == REVOKE_URL:
            return httpx.Response(self.revoke_status, content=b"")
        raise AssertionError("Unexpected external URL in mock transport")


def make_sessions(directory):
    fake = FakeOpenAI()
    config = ChatGPTConfig(directory, "http://127.0.0.1:8000/auth/callback")
    sessions = ChatGPTSessions(config, http=OAuthHttp(transport=httpx.MockTransport(fake.handler)))
    return sessions, fake


def begin(sessions, fake, *, account_id=None, binding=BINDING, consent=False):
    started = sessions.start(binding, account_id=account_id, consent=consent)
    params = {key: value[0] for key, value in parse_qs(urlsplit(sessions.authorize_url(started["attempt_id"], binding)).query).items()}
    fake.nonce = params["nonce"]
    return started, params


def login(sessions, fake, *, account_id=None, binding=BINDING, client_id=CLIENT_ID, acknowledge=True):
    started, params = begin(sessions, fake, account_id=account_id, binding=binding)
    selected = sessions.callback({"state": params["state"], "code": "test-authorization-code", "client_id": client_id}, binding)
    if acknowledge:
        sessions.acknowledge_plan_only(selected)
    return selected, started, params
