"""Only Keycloak's own `invalid_grant` ends a tool's session."""

from __future__ import annotations

import httpx
import pytest

from am_identity.core.config import get_settings
from am_identity.services.downstream import DownstreamKeycloak, KeycloakUnavailable, SessionEnded

pytestmark = pytest.mark.asyncio


def keycloak(status: int, body) -> DownstreamKeycloak:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body) if body is not None else httpx.Response(status)

    return DownstreamKeycloak(get_settings(), transport=httpx.MockTransport(answer))


async def test_success_returns_the_tokens():
    tokens = await keycloak(200, {"access_token": "a", "refresh_token": "r"}).refresh("x")
    assert tokens["refresh_token"] == "r"


async def test_invalid_grant_means_the_session_ended():
    with pytest.raises(SessionEnded):
        await keycloak(400, {"error": "invalid_grant"}).refresh("x")


@pytest.mark.parametrize(
    "status,body",
    [(502, None), (500, {"error": "server_error"}), (401, {"error": "invalid_client"})],
)
async def test_everything_else_is_temporary(status, body):
    with pytest.raises(KeycloakUnavailable):
        await keycloak(status, body).refresh("x")


async def test_the_browser_is_sent_to_the_public_issuer_with_offline_access():
    url = keycloak(200, {}).authorize_url(state="s", redirect_uri="https://id.test/cb")
    assert url.startswith(get_settings().oidc_issuer.rstrip("/") + "/protocol/openid-connect/auth?")
    assert "client_id=am-mcp" in url and "offline_access" in url
