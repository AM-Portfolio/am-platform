"""App-to-app handoff codes work across identity replicas."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from am_identity.core.config import IdentitySettings, get_settings
from am_identity.db import database
from am_identity.providers.keycloak_provider import KeycloakIdentityProvider
from am_identity.services.handoff_store import SharedHandoffs

pytestmark = pytest.mark.asyncio


@pytest.fixture
def two_replicas(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("IDENTITY_DATABASE_URL", f"sqlite+aiosqlite:///{(tmp_path / 'h.db').as_posix()}")
    get_settings.cache_clear()
    database.reset()
    yield [KeycloakIdentityProvider(get_settings(), handoffs=SharedHandoffs()) for _ in range(2)]
    database.reset()
    get_settings.cache_clear()


async def test_a_code_minted_on_one_replica_works_once_on_another(two_replicas):
    first, second = two_replicas
    code = (await first.mint_handoff(access_token="a", refresh_token="r"))["handoff"]
    assert (await second.exchange_handoff(code))["refresh_token"] == "r"
    with pytest.raises(HTTPException):
        await first.exchange_handoff(code)


async def test_handoff_still_works_when_the_database_is_down(monkeypatch):
    monkeypatch.setenv("APP_ENV", "preprod")
    monkeypatch.setenv("IDENTITY_DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/platform")
    monkeypatch.setenv("MCP_TOKEN_ENCRYPTION_KEY", "x" * 43 + "=")
    monkeypatch.setenv("MCP_TOKEN_PEPPER", "p")
    monkeypatch.setenv("MCP_ALLOWED_RESOURCES", "https://mcp.example/mcp")
    get_settings.cache_clear()
    database.reset()
    try:
        provider = KeycloakIdentityProvider(get_settings(), handoffs=SharedHandoffs())
        code = (await provider.mint_handoff(access_token="a"))["handoff"]
        assert (await provider.exchange_handoff(code))["access_token"] == "a"
    finally:
        database.reset()
        get_settings.cache_clear()
