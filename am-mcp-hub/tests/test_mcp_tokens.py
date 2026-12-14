"""AI-tool tokens are checked with identity, stay on the MCP endpoint, and are scope-limited."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from am_mcp_hub.adapters.registry import is_tool_allowed
from am_mcp_hub.api import mcp_router
from am_mcp_hub.core import database as dbmod
from am_mcp_hub.core.config import get_settings
from am_mcp_hub.main import app
from am_mcp_hub.services import mcp_tokens
from am_mcp_hub.services.auth import AuthContext

ADMIN_ROUTE = "/api/v1/integrations"
RESOURCE = "https://hub.test/mcp"


class Identity:
    """Stands in for Keycloak's service-token URL and identity's verify endpoint."""

    def __init__(self) -> None:
        self.tokens: dict[str, dict] = {}
        self.down = False
        self.verify_calls: list[dict] = []

    def give(self, token: str, *, roles=("platform_admin",), scope="openid mcp:read", expires_in=900):
        self.tokens[token] = {
            "active": True,
            "sub": f"user-of-{token}",
            "email": "tool@example.com",
            "roles": list(roles),
            "scope": scope,
            "downstream_token": f"downstream-of-{token}",
            "expires_in": expires_in,
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "kc.test":
            assert b"client_credentials" in request.content
            return httpx.Response(200, json={"access_token": "hub-service", "expires_in": 300})
        if self.down:
            return httpx.Response(502)
        assert request.url.path == "/identity/internal/mcp-tokens/verify"
        assert request.headers["authorization"] == "Bearer hub-service"
        body = json.loads(request.content)
        self.verify_calls.append(body)
        return httpx.Response(200, json=self.tokens.get(body["token"], {"active": False}))


@pytest.fixture
def identity(monkeypatch):
    fake = Identity()
    monkeypatch.setattr(mcp_tokens, "_transport", httpx.MockTransport(fake))
    return fake


@pytest.fixture
def forwarded(monkeypatch):
    """Replace the tool catalog with one read and one write tool; record the upstream token."""
    seen: list[str | None] = []

    async def build_tools(enabled, *, user_token=None, **_):
        seen.append(user_token)

        async def run(arguments):
            return {"ok": True}

        return [
            {
                "name": name,
                "description": name,
                "inputSchema": {"type": "object"},
                "handler": run,
                "required_scope": scope,
            }
            for name, scope in (("a_read_tool", "mcp:read"), ("a_write_tool", "mcp:tools"))
        ]

    monkeypatch.setattr(mcp_router, "build_tools", build_tools)
    return seen


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in ("HOME", "USERPROFILE", "LAPTOP_ASRAX_DIR", "LAPTOP_AM_DIR", "LOCAL_CREDS_DIR"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    env = {
        "DATABASE_URL": f"sqlite+aiosqlite:///{(tmp_path / 'hub.db').as_posix()}",
        "HUB_DEV_BYPASS_AUTH": "0",
        "HUB_UPSTREAM_SERVERS": "[]",
        "HUB_ADMIN_TOKEN": "the-admin-token",
        "IDENTITY_URL": "https://id.test/identity",
        "PUBLIC_BASE_URL": "https://hub.test",
        "OIDC_TOKEN_URL": "https://kc.test/token",
        "HUB_CLIENT_SECRET": "hub-secret",
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    def reset():
        get_settings.cache_clear()
        mcp_tokens.clear_cache()
        dbmod._engine = None
        dbmod._session_factory = None

    reset()
    with TestClient(app) as test_client:
        yield test_client
    reset()


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def rpc(client, token: str, method: str, **params):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return client.post("/mcp", headers=bearer(token), json=body)


def listed(client, token: str) -> set[str]:
    return {t["name"] for t in rpc(client, token, "tools/list").json()["result"]["tools"]}


def test_no_scopes_means_no_tools():
    ctx = AuthContext(subject="u", org_slug="asrax", roles=("platform_admin",), scopes=())
    assert not is_tool_allowed(ctx, {"name": "t", "required_scope": "mcp:read"})


def test_read_token_cannot_call_a_write_tool(client, identity, forwarded):
    identity.give("amt_read")
    assert listed(client, "amt_read") == {"a_read_tool"}
    called = rpc(client, "amt_read", "tools/call", name="a_write_tool")
    assert called.json()["error"]["code"] == -32003


def test_upstream_gets_the_downstream_token_not_the_tool_token(client, identity, forwarded):
    identity.give("amt_read")
    listed(client, "amt_read")
    assert forwarded == ["downstream-of-amt_read"]
    assert identity.verify_calls == [{"token": "amt_read", "resource": RESOURCE}]


def test_the_check_is_cached_for_at_most_a_minute(client, identity, forwarded, monkeypatch):
    identity.give("amt_read")
    now = [1000.0]
    monkeypatch.setattr(mcp_tokens, "_now", lambda: now[0])
    listed(client, "amt_read")
    now[0] += 59
    listed(client, "amt_read")
    assert len(identity.verify_calls) == 1
    now[0] += 2
    listed(client, "amt_read")
    assert len(identity.verify_calls) == 2


def test_cache_never_outlives_the_downstream_token(client, identity, forwarded, monkeypatch):
    identity.give("amt_read", expires_in=5)
    now = [1000.0]
    monkeypatch.setattr(mcp_tokens, "_now", lambda: now[0])
    listed(client, "amt_read")
    now[0] += 6
    listed(client, "amt_read")
    assert len(identity.verify_calls) == 2


def test_inactive_token_is_401_with_discovery_hint(client, identity):
    response = rpc(client, "amt_gone", "initialize")
    assert response.status_code == 401
    assert "resource_metadata=" in response.headers["www-authenticate"]


def test_identity_down_is_503(client, identity):
    identity.down = True
    assert rpc(client, "amt_x", "initialize").status_code == 503


def test_missing_hub_secret_is_503(client, identity, monkeypatch):
    monkeypatch.setenv("HUB_CLIENT_SECRET", "")
    get_settings.cache_clear()
    identity.give("amt_read")
    assert rpc(client, "amt_read", "initialize").status_code == 503


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", ADMIN_ROUTE),
        ("get", "/api/v1/me"),
        ("get", "/mcp/tools"),
        ("post", "/google/mcp"),
    ],
)
def test_tool_token_is_refused_outside_the_mcp_endpoint(client, identity, method, path):
    identity.give("amt_admin", scope="mcp:read mcp:create mcp:tools")
    assert client.request(method, path, headers=bearer("amt_admin")).status_code == 403


def test_admin_token_still_sees_tools(client, identity, forwarded):
    assert listed(client, "the-admin-token") == {"a_read_tool", "a_write_tool"}
