"""One AI tool, from registration to disconnect, through identity and the hub together.

Only Keycloak is faked. The hub reaches identity over the same HTTP it would use live.
"""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

IDENTITY_TESTS = Path(__file__).parents[2] / "am-identity" / "tests"
sys.path.insert(0, str(IDENTITY_TESTS))
runpy.run_path(str(IDENTITY_TESTS / "conftest.py"))  # identity's required test settings

from am_identity.core.config import get_settings as identity_settings
from am_identity.db import database as identity_db
from am_identity.deps import get_identity_provider
from am_identity.email import rate_limit as identity_limits
from am_identity.main import app as identity_app
from am_identity.services.downstream import get_downstream_keycloak
from am_mcp_hub.services import mcp_tokens, rate_limit
from am_platform_security import (
    AuthContext,
    get_security_settings,
    get_token_validator,
)
from mcp_fakes import FakeKeycloak, FakeProvider, FakeValidator, connect, refresh
from test_mcp_tokens import client as hub, forwarded, rpc  # noqa: F401

RESOURCE = "https://hub.test/mcp"


class Callers(FakeValidator):
    def validate(self, token: str, **kwargs) -> AuthContext:
        if token == "svc-am-mcp-hub":
            return AuthContext(
                subject="hub",
                client_id="am-mcp-hub",
                roles=[get_security_settings().service_role_name],
                access_token=token,
            )
        return super().validate(token, **kwargs)


@pytest.fixture
def identity(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv(
        "IDENTITY_DATABASE_URL", f"sqlite+aiosqlite:///{(tmp_path / 'identity.db').as_posix()}"
    )
    monkeypatch.setenv("MCP_ALLOWED_RESOURCES", RESOURCE)
    # The fake tools are internal ones, so this user needs the hub's admin role.
    monkeypatch.setenv("HUB_ROLE_MAP", '{"user-1@example.com": ["platform_admin"]}')
    identity_settings.cache_clear()
    identity_db.reset()
    identity_limits.reset()
    keycloak = FakeKeycloak()
    identity_app.dependency_overrides[get_identity_provider] = FakeProvider
    identity_app.dependency_overrides[get_token_validator] = Callers
    identity_app.dependency_overrides[get_downstream_keycloak] = lambda: keycloak
    with TestClient(identity_app) as client:

        def over_http(request: httpx.Request) -> httpx.Response:
            if request.url.host == "kc.test":
                return httpx.Response(200, json={"access_token": "svc-am-mcp-hub", "expires_in": 300})
            answer = client.request(
                request.method,
                request.url.path.removeprefix("/identity"),
                content=request.content,
                headers=dict(request.headers),
            )
            return httpx.Response(answer.status_code, content=answer.content)

        monkeypatch.setattr(mcp_tokens, "_transport", httpx.MockTransport(over_http))
        yield client
    identity_app.dependency_overrides.clear()
    identity_db.reset()
    identity_limits.reset()
    identity_settings.cache_clear()


def test_connect_use_and_disconnect(identity, hub, forwarded, monkeypatch):
    rate_limit.reset()
    clock = [1000.0]
    monkeypatch.setattr(mcp_tokens, "_now", lambda: clock[0])

    tool = connect(identity, tier="read")
    token = tool["access_token"]

    assert rpc(hub, token, "initialize").status_code == 200
    names = [t["name"] for t in rpc(hub, token, "tools/list").json()["result"]["tools"]]
    assert names == ["a_read_tool"]
    read = rpc(hub, token, "tools/call", name="a_read_tool").json()["result"]
    assert read["isError"] is False
    write = rpc(hub, token, "tools/call", name="a_write_tool").json()
    assert write["error"]["code"] == -32003
    assert set(forwarded) == {"kc-user-1"}, "upstream gets the Keycloak token, never the tool's"

    revoked = identity.delete(
        f"/users/me/oauth-clients/{tool['client_id']}",
        headers={"Authorization": "Bearer web-user-1"},
    )
    assert revoked.status_code == 200
    assert refresh(identity, tool["client_id"], tool["refresh_token"]).status_code == 400
    assert rpc(hub, token, "ping").status_code == 200, "the hub may remember it for a minute"
    clock[0] += 61
    assert rpc(hub, token, "ping").status_code == 401
