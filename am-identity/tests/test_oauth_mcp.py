"""AI-tool sign-in: register, authorize, consent, token."""

from __future__ import annotations

import base64
import hashlib
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from am_identity.api import oauth_router
from am_identity.core.config import get_settings
from am_identity.db import database
from am_identity.deps import get_identity_provider
from am_identity.email import rate_limit
from am_identity.main import app
from am_platform_security import AuthContext, get_token_validator

REDIRECT = "http://127.0.0.1:4321/callback"
VERIFIER = "test-pkce-verifier-1234567890-abcdefghijklmnop"
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()


class FakeProvider:
    async def exchange_handoff(self, code: str) -> dict:
        assert code == "good-handoff"
        return {"access_token": "web-access", "refresh_token": "web-refresh", "expires_in": 3600}


class FakeValidator:
    def validate(self, token: str, **_) -> AuthContext:
        assert token == "web-access"
        return AuthContext(
            subject="user-1",
            roles=["am-user"],
            claims={"email": "u1@example.test"},
            access_token=token,
        )


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()
    database.reset()
    rate_limit._limiter._hits.clear()
    app.dependency_overrides[get_identity_provider] = FakeProvider
    app.dependency_overrides[get_token_validator] = FakeValidator
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    database.reset()
    get_settings.cache_clear()


def register(client, uri=REDIRECT):
    return client.post("/oauth/register", json={"client_name": "Claude Code", "redirect_uris": [uri]})


def authorize(client, client_id, *, redirect_uri=REDIRECT, handoff="good-handoff", **extra):
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "state": "xyz",
        **extra,
    }
    if handoff:
        params["handoff"] = handoff
    return client.get("/oauth/authorize", params=params, follow_redirects=False)


def query_of(url):
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


@pytest.fixture
def client_id(client):
    return register(client).json()["client_id"]


@pytest.fixture
def signed_in(client, client_id):
    return query_of(authorize(client, client_id).headers["location"])["consent_token"]


def decide(client, consent_token, decision="allow", tier="read"):
    r = client.post(
        "/oauth/authorize/consent",
        json={"consent_token": consent_token, "decision": decision, "access_tier": tier},
    )
    return r


def exchange(client, client_id, code, verifier=VERIFIER):
    return client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )


def test_metadata_advertises_pkce_and_all_scopes(client):
    body = client.get("/.well-known/oauth-authorization-server").json()
    assert body["code_challenge_methods_supported"] == ["S256"]
    assert body["registration_endpoint"].endswith("/oauth/register")
    assert {"mcp:read", "mcp:create", "mcp:tools"} <= set(body["scopes_supported"])


def test_authorize_without_handoff_goes_to_login(client, client_id):
    r = authorize(client, client_id, handoff=None)
    assert r.status_code == 302 and "/login?" in r.headers["location"]


def test_consent_shows_the_signed_in_email(client, signed_in):
    assert client.get(f"/oauth/consent/{signed_in}").json()["user_email"] == "u1@example.test"


def test_consent_returns_the_redirect_host(client, signed_in):
    assert client.get(f"/oauth/consent/{signed_in}").json()["redirect_host"] == "127.0.0.1"


def test_allow_gives_a_code_that_exchanges_once(client, client_id, signed_in):
    params = query_of(decide(client, signed_in).json()["redirect_url"])
    assert params["state"] == "xyz"
    first = exchange(client, client_id, params["code"])
    assert first.status_code == 200 and first.json()["scope"] == "openid profile mcp:read"
    assert exchange(client, client_id, params["code"]).status_code == 400


def test_wrong_verifier_is_refused(client, client_id, signed_in):
    code = query_of(decide(client, signed_in).json()["redirect_url"])["code"]
    assert exchange(client, client_id, code, verifier="wrong" * 12).status_code == 400


def test_consent_can_only_be_answered_once(client, signed_in):
    assert decide(client, signed_in, "deny").json()["redirect_url"].startswith(REDIRECT)
    assert decide(client, signed_in).status_code == 400


def test_approval_is_recorded_for_the_token_owner(client, client_id, signed_in):
    decide(client, signed_in)
    assert client_id in oauth_router._USER_GRANTS["user-1"]


@pytest.mark.parametrize(
    "uri",
    ["http://evil.example/cb", "javascript:alert(1)", "data:text/html,x", "ftp://x/cb", "vscode://x/cb"],
)
def test_register_rejects_unsafe_redirects(client, uri):
    assert register(client, uri).status_code == 400


@pytest.mark.parametrize(
    "uri",
    [
        "https://claude.ai/api/mcp/auth_callback",
        "http://localhost:8787/callback",
        "http://[::1]:9/cb",
        "cursor://anysphere.cursor-mcp/oauth/callback",
    ],
)
def test_register_accepts_safe_redirects(client, uri):
    assert register(client, uri).status_code == 201


@pytest.fixture
def cimd_with_public_http(monkeypatch):
    async def document(client_id, store):
        return {"client_id": client_id, "client_name": "x", "redirect_uris": ["http://evil.example/cb"]}

    monkeypatch.setattr(oauth_router, "_resolve_client", document)
    return "https://tool.example/client.json"


def test_metadata_document_client_follows_the_same_redirect_rules(client, cimd_with_public_http):
    r = authorize(client, cimd_with_public_http, redirect_uri="http://evil.example/cb")
    assert r.status_code == 400


def test_resource_must_be_on_the_allowed_list(client, client_id, monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_RESOURCES", "https://mcp.example/mcp")
    get_settings.cache_clear()
    assert authorize(client, client_id, resource="https://other.example/mcp").status_code == 400
    ok = authorize(client, client_id, resource="https://mcp.example/mcp/")
    assert ok.status_code == 302


def test_missing_resource_becomes_the_first_allowed_one(client, client_id, monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_RESOURCES", "https://mcp.example/mcp,https://b.example/mcp")
    get_settings.cache_clear()
    token = query_of(authorize(client, client_id).headers["location"])["consent_token"]
    assert client.get(f"/oauth/consent/{token}").json()["resource"] == "https://mcp.example/mcp"
