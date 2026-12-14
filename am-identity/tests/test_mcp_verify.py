"""The hub asks identity whether a tool token is good, and gets a downstream token."""

from __future__ import annotations

import time

import pytest
from sqlalchemy import update

from am_identity.db import database
from am_identity.db.models import OAuthGrant, OAuthToken
from am_identity.main import app
from am_platform_security import AuthContext, get_security_settings, get_token_validator
from conftest_mcp import client, keycloak  # noqa: F401
from mcp_fakes import FakeValidator, connect, refresh, refresh_concurrently

SERVICE_ROLE = get_security_settings().service_role_name


class Callers(FakeValidator):
    def validate(self, token: str, **kwargs) -> AuthContext:
        if token.startswith("svc-"):
            name = token.removeprefix("svc-")
            return AuthContext(
                subject=name, client_id=name, roles=[SERVICE_ROLE], access_token=token
            )
        return super().validate(token, **kwargs)


@pytest.fixture
def issued(client):
    app.dependency_overrides[get_token_validator] = Callers
    return connect(client)


def verify(client, token, resource="", caller="svc-am-mcp-hub"):
    headers = {"Authorization": f"Bearer {caller}"} if caller else {}
    body = {"token": token, "resource": resource}
    return client.post("/internal/mcp-tokens/verify", json=body, headers=headers)


def change(client, model, **values):
    async def run():
        async with (await database.get_session_factory())() as session:
            await session.execute(update(model).values(**values))
            await session.commit()

    client.portal.call(run)


def test_a_good_token_returns_the_user_and_a_downstream_token(client, issued):
    body = verify(client, issued["access_token"]).json()
    assert body["active"] is True
    assert (body["sub"], body["email"]) == ("user-1", "user-1@example.com")
    assert body["roles"] == ["am-user"] and body["scope"] == "openid profile mcp:read"
    assert body["downstream_token"] == "kc-user-1" and body["expires_in"] > 60


@pytest.mark.parametrize("caller", [None, "web-user-1", "svc-some-other-service"])
def test_only_the_hub_may_verify(client, issued, caller):
    assert verify(client, issued["access_token"], caller=caller).status_code in (401, 403)


def test_unknown_and_refresh_tokens_are_inactive(client, issued):
    for token in ("amt_unknown", issued["refresh_token"], "kc-user-1"):
        assert verify(client, token).json() == {"active": False}


def test_wrong_audience_is_inactive(client, issued):
    change(client, OAuthGrant, audience="https://mcp.example/mcp")
    assert verify(client, issued["access_token"], "https://other.example/mcp").json() == {"active": False}
    assert verify(client, issued["access_token"], "https://mcp.example/mcp/").json()["active"]


def test_expired_token_is_inactive(client, issued):
    change(client, OAuthToken, expires_at=time.time() - 1)
    assert verify(client, issued["access_token"]).json() == {"active": False}


def test_cached_downstream_token_is_reused(client, issued, keycloak):
    verify(client, issued["access_token"])
    verify(client, issued["access_token"])
    assert keycloak.refreshes == 0


def test_stale_downstream_token_is_refreshed_and_roles_reread(client, issued, keycloak):
    change(client, OAuthGrant, downstream_expires_at=time.time() + 10, roles='["am-admin"]')
    assert verify(client, issued["access_token"]).json()["roles"] == ["am-user"]
    assert keycloak.refreshes == 1


def test_ended_session_makes_the_token_inactive(client, issued, keycloak):
    change(client, OAuthGrant, downstream_expires_at=0)
    keycloak.session_ends()
    assert verify(client, issued["access_token"]).json() == {"active": False}
    keycloak.recovers()
    assert verify(client, issued["access_token"]).json() == {"active": False}


def test_outage_uses_what_is_still_valid_then_answers_503(client, issued, keycloak):
    keycloak.goes_down()
    change(client, OAuthGrant, downstream_expires_at=time.time() + 30)
    assert verify(client, issued["access_token"]).json()["active"] is True
    change(client, OAuthGrant, downstream_expires_at=time.time() - 1)
    assert verify(client, issued["access_token"]).status_code == 503
    keycloak.recovers()
    assert verify(client, issued["access_token"]).json()["active"] is True


def test_concurrent_verifies_refresh_keycloak_once(client, issued, keycloak):
    from concurrent.futures import ThreadPoolExecutor

    change(client, OAuthGrant, downstream_expires_at=0)
    keycloak.delay = 0.3
    with ThreadPoolExecutor(2) as pool:
        calls = [pool.submit(verify, client, issued["access_token"]) for _ in range(2)]
        assert [c.result().json()["active"] for c in calls] == [True, True]
    assert keycloak.refreshes == 1


def test_tool_refresh_and_verify_never_reach_keycloak_together(client, issued, keycloak):
    from concurrent.futures import ThreadPoolExecutor

    change(client, OAuthGrant, downstream_expires_at=0)
    keycloak.delay = 0.3
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(verify, client, issued["access_token"])
        second = pool.submit(refresh, client, issued["client_id"], issued["refresh_token"])
        assert first.result().json()["active"] and second.result().status_code == 200
    assert keycloak.refreshes == 1


def test_unchecked_downstream_token_is_not_handed_out(client, issued, keycloak):
    class Broken(Callers):
        def validate(self, token: str, **kwargs) -> AuthContext:
            if token.startswith("kc-"):
                raise RuntimeError("signing keys not reachable")
            return super().validate(token, **kwargs)

    change(client, OAuthGrant, downstream_expires_at=0)
    app.dependency_overrides[get_token_validator] = Broken
    assert verify(client, issued["access_token"]).status_code == 503
    app.dependency_overrides[get_token_validator] = Callers
    assert verify(client, issued["access_token"]).json()["active"] is True
    assert keycloak.refreshes == 2
