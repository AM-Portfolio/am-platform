"""Unit tests for am-mcp-hub browser OIDC / Asrax Login session and cookie auth."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from am_mcp_hub.core.config import get_settings
from am_mcp_hub.main import app
from am_mcp_hub.services import hub_session


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DEV_BYPASS_AUTH", "0")
    monkeypatch.setenv("HUB_SESSION_SECRET", "test-session-secret-32-bytes-long")
    monkeypatch.setenv("IDENTITY_URL", "https://am-dev.asrax.in/identity")
    monkeypatch.setenv("IDENTITY_INTERNAL_URL", "http://am-identity-dev:8080")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://mcp-dev.asrax.in")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'hub.db'}")
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()


def test_unauthenticated_api_returns_401(client):
    r = client.get("/api/v1/integrations")
    assert r.status_code == 401


def test_auth_login_redirects_to_asrax_login_and_sets_state_cookie(client):
    r = client.get("/auth/login?next=/admin/", follow_redirects=False)
    assert r.status_code == 302
    loc = r.headers["location"]
    assert loc.startswith("https://am-dev.asrax.in/login?")
    assert "mcp-dev.asrax.in%2Fauth%2Fcallback" in loc
    assert hub_session.OAUTH_STATE_COOKIE in r.cookies


def test_auth_callback_state_mismatch_returns_400(client):
    r = client.get("/auth/callback?state=wrong&handoff=abc", follow_redirects=False)
    assert r.status_code == 400


def test_auth_callback_exchanges_handoff_and_sets_session_cookie(client, monkeypatch):
    login_resp = client.get("/auth/login?next=/admin/", follow_redirects=False)
    state_cookie = login_resp.cookies[hub_session.OAUTH_STATE_COOKIE]
    loc = login_resp.headers["location"]
    from urllib.parse import parse_qs, urlparse

    cb = parse_qs(urlparse(loc).query)["redirect"][0]
    state = parse_qs(urlparse(cb).query)["state"][0]

    async def fake_post(self, url, **kwargs):
        assert url == "http://am-identity-dev:8080/auth/handoff/exchange"
        return httpx.Response(200, json={"access_token": "jwt.user.tok", "expires_in": 3600})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    client.cookies.set(hub_session.OAUTH_STATE_COOKIE, state_cookie)
    cb_resp = client.get(f"/auth/callback?state={state}&handoff=hc-123", follow_redirects=False)
    assert cb_resp.status_code == 302
    assert cb_resp.headers["location"] == "/admin/"
    assert hub_session.SESSION_COOKIE in cb_resp.cookies


def test_session_cookie_auth_enforces_roles_and_fails_closed(client, monkeypatch):
    async def fake_get_admin(self, url, **kwargs):
        if url.endswith("/users/me"):
            return httpx.Response(
                200,
                json={"sub": "u-1", "email": "admin@asrax.in", "roles": ["am-admin"]},
            )
        return httpx.Response(404)

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get_admin)
    cookie = hub_session.sign_payload({"access_token": "jwt.admin.tok"}, ttl_seconds=3600)
    client.cookies.set(hub_session.SESSION_COOKIE, cookie)
    me = client.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json()["email"] == "admin@asrax.in"
    assert "am-admin" in me.json()["roles"]

    # Non-admin role -> 403 on admin-only /api/v1/integrations
    async def fake_get_viewer(self, url, **kwargs):
        return httpx.Response(
            200,
            json={"sub": "u-2", "email": "viewer@asrax.in", "roles": ["am-viewer"]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get_viewer)
    forbidden = client.get("/api/v1/integrations")
    assert forbidden.status_code == 403

    # Tampered cookie -> 401
    client.cookies.set(hub_session.SESSION_COOKIE, cookie + "tampered")
    assert client.get("/api/v1/integrations").status_code == 401

    # Identity service error -> 503 fail closed
    async def fake_get_down(self, url, **kwargs):
        raise httpx.ConnectError("identity down")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get_down)
    client.cookies.set(hub_session.SESSION_COOKIE, cookie)
    assert client.get("/api/v1/me").status_code == 503


def test_amt_token_rejected_on_rest_api(client):
    r = client.get("/api/v1/integrations", headers={"Authorization": "Bearer amt_tool_only"})
    assert r.status_code == 403
