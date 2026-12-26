"""AI-tool sign-in: register, authorize, consent, token."""

from __future__ import annotations

import pytest

from am_identity.api import oauth_router
from am_identity.core.config import get_settings
from conftest_mcp import client, keycloak  # noqa: F401
from mcp_fakes import (
    REDIRECT,
    VERIFIER,
    authorize,
    decide,
    exchange,
    keycloak_return,
    query_of,
    register,
)


@pytest.fixture
def client_id(client):
    return register(client).json()["client_id"]


@pytest.fixture
def signed_in(client, client_id):
    return query_of(authorize(client, client_id).headers["location"])["consent_token"]


def approved_code(client, consent_token):
    return query_of(decide(client, consent_token).json()["redirect_url"])


def test_metadata_advertises_pkce_and_all_scopes(client):
    body = client.get("/.well-known/oauth-authorization-server").json()
    assert body["code_challenge_methods_supported"] == ["S256"]
    assert body["registration_endpoint"].endswith("/oauth/register")
    assert {"mcp:read", "mcp:create", "mcp:tools"} <= set(body["scopes_supported"])


def test_authorize_without_handoff_goes_to_login(client, client_id):
    r = authorize(client, client_id, handoff=None)
    assert r.status_code == 302 and "/login?" in r.headers["location"]


def test_consent_shows_the_signed_in_email(client, signed_in):
    assert client.get(f"/oauth/consent/{signed_in}").json()["user_email"] == "user-1@example.com"


def test_consent_returns_the_redirect_host(client, signed_in):
    assert client.get(f"/oauth/consent/{signed_in}").json()["redirect_host"] == "127.0.0.1"


def test_allow_gives_a_code_that_exchanges_once(client, client_id, signed_in):
    params = approved_code(client, signed_in)
    assert params["state"] == "xyz"
    first = exchange(client, client_id, params["code"])
    assert first.status_code == 200 and first.json()["scope"] == "openid profile mcp:read"
    assert exchange(client, client_id, params["code"]).json()["error"] == "invalid_grant"


def test_wrong_verifier_is_refused(client, client_id, signed_in):
    code = approved_code(client, signed_in)["code"]
    assert exchange(client, client_id, code, verifier="wrong" * 12).status_code == 400


def test_consent_can_only_be_answered_once(client, signed_in):
    assert decide(client, signed_in, "deny").json()["redirect_url"].startswith(REDIRECT)
    assert decide(client, signed_in).status_code == 400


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


@pytest.mark.parametrize(
    "registered, sent, status",
    [
        ("http://localhost/callback", "http://localhost:41978/callback", 302),
        ("http://127.0.0.1/callback", "http://127.0.0.1:41978/callback", 302),
        ("http://[::1]/callback", "http://[::1]:41978/callback", 302),
        ("http://localhost/callback", "http://localhost:41978/other", 400),
        ("http://localhost/callback", "http://127.0.0.1:41978/callback", 400),
        ("http://localhost/callback", "http://localhost:41978/callback?x=1", 400),
        ("http://localhost/callback", "http://user@localhost:41978/callback", 400),
        ("https://tool.example/cb", "https://tool.example:8443/cb", 400),
    ],
)
def test_only_the_port_of_a_loopback_redirect_may_differ(client, registered, sent, status):
    client_id = register(client, registered).json()["client_id"]
    assert authorize(client, client_id, redirect_uri=sent).status_code == status


@pytest.mark.parametrize(
    "registered, sent",
    [
        # VS Code: root path, random port when its usual one is busy
        ("http://127.0.0.1:33418/", "http://127.0.0.1:52011/"),
        # Codex and Gemini CLI: callback on whatever port is free
        ("http://127.0.0.1:1455/callback", "http://127.0.0.1:61000/callback"),
        ("http://localhost:7777/oauth/callback", "http://localhost:7778/oauth/callback"),
        # Cursor: its own scheme, unchanged
        ("cursor://anysphere.cursor-mcp/oauth/callback",) * 2,
        # Web-based agents: https, unchanged
        ("https://vscode.dev/redirect",) * 2,
    ],
)
def test_coding_agents_can_start_sign_in(client, registered, sent):
    client_id = register(client, registered).json()["client_id"]
    assert authorize(client, client_id, redirect_uri=sent).status_code == 302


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
