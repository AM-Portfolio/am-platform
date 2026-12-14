"""Tests for generic /auth/idp/{provider}/* brokering and /auth/handoff/{mint,exchange}."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from am_identity.api.auth_router import router
from am_identity.core.config import IdentitySettings as Settings
from am_identity.providers.keycloak_provider import KeycloakIdentityProvider
from fastapi import FastAPI


def _settings(**overrides) -> Settings:
    base = {
        "KEYCLOAK_URL": "https://auth-dev.asrax.in",
        "KEYCLOAK_REALM": "am-dev-realm",
        "GOOGLE_CLIENT_ID": "test-google-client",
        "ALLOWED_GOOGLE_REDIRECT_URIS": "https://am-dev.asrax.in,https://corp-dev.asrax.in",
        "AUTH_UI_BASE_URL": "https://am-dev.asrax.in",
        "ALLOWED_IDP_PROVIDERS": "google,facebook,instagram,x",
        "HANDOFF_TTL_SECONDS": 60,
    }
    base.update(overrides)
    return Settings(**base)


@pytest.mark.asyncio
async def test_build_idp_auth_url_allows_configured_providers_and_rejects_unknown() -> None:
    provider = KeycloakIdentityProvider(_settings())
    for name in ("google", "facebook", "instagram", "x"):
        out = await provider.build_idp_auth_url(name, "https://am-dev.asrax.in/auth/callback")
        assert f"kc_idp_hint={name}" in out["auth_url"]
        assert out["state"]

    with pytest.raises(HTTPException) as exc:
        await provider.build_idp_auth_url("unknown_broker", "https://am-dev.asrax.in/auth/callback")
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_handoff_mint_and_single_use_exchange() -> None:
    provider = KeycloakIdentityProvider(_settings())
    minted = await provider.mint_handoff(
        access_token="access-jwt-1",
        refresh_token="refresh-jwt-1",
    )
    code = minted["handoff"]
    assert code
    assert minted["expires_in"] == 60

    tokens = await provider.exchange_handoff(code)
    assert tokens["access_token"] == "access-jwt-1"
    assert tokens["refresh_token"] == "refresh-jwt-1"

    # Replay must fail with 401
    with pytest.raises(HTTPException) as exc:
        await provider.exchange_handoff(code)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_handoff_expired_code_rejected() -> None:
    provider = KeycloakIdentityProvider(_settings(HANDOFF_TTL_SECONDS=-1))
    minted = await provider.mint_handoff(access_token="access-jwt-2")
    with pytest.raises(HTTPException) as exc:
        await provider.exchange_handoff(minted["handoff"])
    assert exc.value.status_code == 401


def test_router_idp_and_handoff_roundtrip() -> None:
    from am_identity.deps import get_identity_provider

    provider = KeycloakIdentityProvider(_settings())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_identity_provider] = lambda: provider
    client = TestClient(app)

    idp_resp = client.post(
        "/auth/idp/facebook/url",
        json={"redirect_uri": "https://am-dev.asrax.in/auth/callback"},
    )
    assert idp_resp.status_code == 200
    assert "kc_idp_hint=facebook" in idp_resp.json()["auth_url"]

    mint_unauth = client.post("/auth/handoff/mint", json={})
    assert mint_unauth.status_code == 401

    mint_resp = client.post(
        "/auth/handoff/mint",
        headers={"Authorization": "Bearer jwt-access-router"},
        json={"refresh_token": "jwt-refresh-router"},
    )
    assert mint_resp.status_code == 200
    code = mint_resp.json()["handoff"]

    ex_resp = client.post("/auth/handoff/exchange", json={"code": code})
    assert ex_resp.status_code == 200
    assert ex_resp.json()["access_token"] == "jwt-access-router"
    assert ex_resp.json()["refresh_token"] == "jwt-refresh-router"

    replay_resp = client.post("/auth/handoff/exchange", json={"code": code})
    assert replay_resp.status_code == 401
