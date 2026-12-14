"""Shared fixtures for AI-tool sign-in tests (imported by the test files)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from am_identity.core.config import get_settings
from am_identity.db import database
from am_identity.deps import get_identity_provider
from am_identity.email import rate_limit
from am_identity.main import app
from am_identity.services.downstream import get_downstream_keycloak
from am_platform_security import get_token_validator
from mcp_fakes import FakeKeycloak, FakeProvider, FakeValidator


@pytest.fixture
def keycloak():
    return FakeKeycloak()


@pytest.fixture
def client(monkeypatch, tmp_path, keycloak):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv(
        "IDENTITY_DATABASE_URL", f"sqlite+aiosqlite:///{(tmp_path / 'mcp.db').as_posix()}"
    )
    get_settings.cache_clear()
    database.reset()
    rate_limit._limiter._hits.clear()
    app.dependency_overrides[get_identity_provider] = FakeProvider
    app.dependency_overrides[get_token_validator] = FakeValidator
    app.dependency_overrides[get_downstream_keycloak] = lambda: keycloak
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    database.reset()
    get_settings.cache_clear()


@pytest.fixture
def sign_in_as(client, monkeypatch):
    """Make the signed-in user for /users/me/* calls."""
    monkeypatch.setattr("am_identity.api.auth_deps.get_token_validator", FakeValidator)

    def apply(user: str) -> None:
        client.headers["Authorization"] = f"Bearer web-{user}.header.signature"

    return apply
