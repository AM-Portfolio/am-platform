"""Tests for long-lived personal MCP tokens (`/users/me/mcp-tokens`)."""

from __future__ import annotations

import asyncio
import time

from sqlalchemy import update

from am_identity.db import database
from am_identity.db.models import OAuthGrant
from am_identity.main import app
from am_platform_security import AuthContext, get_security_settings, get_token_validator

from conftest_mcp import client, keycloak  # noqa: F401
from mcp_fakes import FakeValidator

SERVICE_ROLE = get_security_settings().service_role_name


class _Validator(FakeValidator):
    def __init__(self, sub: str = "user-1", email: str = "user1@asrax.in") -> None:
        self._sub = sub
        self._email = email

    def validate(self, token: str, **kwargs) -> AuthContext:
        if token.startswith("svc-"):
            name = token.removeprefix("svc-")
            return AuthContext(
                subject=name, client_id=name, roles=[SERVICE_ROLE], access_token=token
            )
        return AuthContext(
            subject=self._sub,
            roles=["am-admin"],
            access_token=token,
            claims={"sub": self._sub, "email": self._email},
        )


def _auth(monkeypatch, sub: str = "user-1", email: str = "user1@asrax.in"):
    monkeypatch.setattr(
        "am_identity.api.auth_deps.get_token_validator",
        lambda: _Validator(sub, email),
    )
    return {"Authorization": f"Bearer jwt.for.{sub}"}


def _verify(client, token: str, resource: str = ""):
    app.dependency_overrides[get_token_validator] = lambda: _Validator("user-1", "u1@asrax.in")
    return client.post(
        "/internal/mcp-tokens/verify",
        json={"token": token, "resource": resource},
        headers={"Authorization": "Bearer svc-am-mcp-hub"},
    )


def test_create_list_verify_and_revoke_pat(client, keycloak, monkeypatch):
    r = client.post(
        "/users/me/mcp-tokens",
        json={"label": "cursor-laptop", "access_tier": "full", "ttl_days": 90},
        headers=_auth(monkeypatch, "user-1", "u1@asrax.in"),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["token"].startswith("amt_")
    assert body["label"] == "cursor-laptop"
    assert body["expires_in"] == 90 * 86400
    token_id = body["token_id"]

    # Listed without plaintext token
    listed = client.get("/users/me/mcp-tokens", headers=_auth(monkeypatch, "user-1", "u1@asrax.in"))
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 1
    assert items[0]["token_id"] == token_id
    assert items[0]["status"] == "active"
    assert "token" not in items[0]

    # Hub verification succeeds
    verified = _verify(client, body["token"])
    assert verified.status_code == 200
    assert verified.json()["active"] is True
    assert verified.json()["sub"] == "user-1"

    # Revoke ends grant and Keycloak session
    rev = client.delete(
        f"/users/me/mcp-tokens/{token_id}",
        headers=_auth(monkeypatch, "user-1", "u1@asrax.in"),
    )
    assert rev.status_code == 200
    assert rev.json()["revoked"] is True
    assert keycloak.revoked

    # Subsequent verify is inactive
    after = _verify(client, body["token"])
    assert after.status_code == 200
    assert after.json() == {"active": False}


def test_ttl_days_out_of_bounds_returns_422(client, monkeypatch):
    for bad in (0, 366, -5):
        r = client.post(
            "/users/me/mcp-tokens",
            json={"label": "bad", "ttl_days": bad},
            headers=_auth(monkeypatch),
        )
        assert r.status_code == 422


def test_unknown_resource_returns_400(client, monkeypatch):
    from am_identity.core.config import get_settings

    monkeypatch.setattr(get_settings(), "mcp_allowed_resources", "https://mcp-dev.asrax.in/mcp")
    r = client.post(
        "/users/me/mcp-tokens",
        json={"label": "bad-res", "resource": "https://evil.example/mcp"},
        headers=_auth(monkeypatch),
    )
    assert r.status_code == 400
    assert "Unknown resource" in r.json()["detail"]


def test_amt_token_cannot_mint_pat(client):
    r = client.post(
        "/users/me/mcp-tokens",
        json={"label": "nested", "ttl_days": 30},
        headers={"Authorization": "Bearer amt_not_a_jwt"},
    )
    assert r.status_code == 401


def test_cross_user_revoke_returns_404(client, monkeypatch):
    r = client.post(
        "/users/me/mcp-tokens",
        json={"label": "u1-tok"},
        headers=_auth(monkeypatch, "user-1", "u1@asrax.in"),
    )
    token_id = r.json()["token_id"]

    other = client.delete(
        f"/users/me/mcp-tokens/{token_id}",
        headers=_auth(monkeypatch, "user-2", "u2@asrax.in"),
    )
    assert other.status_code == 404

    listed = client.get("/users/me/mcp-tokens", headers=_auth(monkeypatch, "user-1", "u1@asrax.in"))
    assert listed.json()[0]["status"] == "active"


def test_expired_pat_is_rejected_on_verify(client, monkeypatch):
    r = client.post(
        "/users/me/mcp-tokens",
        json={"label": "short", "ttl_days": 1},
        headers=_auth(monkeypatch),
    )
    tok = r.json()["token"]

    real_time = time.time
    monkeypatch.setattr(time, "time", lambda: real_time() + 2 * 86400)
    res = _verify(client, tok)
    assert res.status_code == 200
    assert res.json() == {"active": False}


def test_keycloak_session_ended_revokes_pat(client, keycloak, monkeypatch):
    r = client.post(
        "/users/me/mcp-tokens",
        json={"label": "kc-ended"},
        headers=_auth(monkeypatch),
    )
    tok = r.json()["token"]

    async def expire_downstream():
        async with (await database.get_session_factory())() as session:
            await session.execute(update(OAuthGrant).values(downstream_expires_at=0.0))
            await session.commit()

    asyncio.run(expire_downstream())
    keycloak.session_ends()

    res = _verify(client, tok)
    assert res.status_code == 200
    assert res.json() == {"active": False}


class _ByRole(FakeValidator):
    """The bearer token names the caller's only role: `role-<name>`."""

    def validate(self, token: str, **kwargs) -> AuthContext:
        role = token.removeprefix("role-")
        return AuthContext(subject="admin-1", roles=[role], access_token=token)


def _make(client, monkeypatch, label: str, user: str = "user-1") -> str:
    r = client.post("/users/me/mcp-tokens", json={"label": label}, headers=_auth(monkeypatch, user))
    assert r.status_code == 201, r.text
    return r.json()["token_id"]


def _as_role(role: str):
    app.dependency_overrides[get_token_validator] = lambda: _ByRole()
    return {"Authorization": f"Bearer role-{role}"}


def test_admin_lists_and_revokes_another_users_token(client, keycloak, monkeypatch):
    token_id = _make(client, monkeypatch, "u1-tok")
    admin = _as_role("am-admin")

    listed = client.get("/admin/users/user-1/mcp-tokens", headers=admin)
    assert listed.status_code == 200, listed.text
    assert [t["token_id"] for t in listed.json()] == [token_id]

    wrong_owner = client.delete(f"/admin/users/user-2/mcp-tokens/{token_id}", headers=admin)
    assert wrong_owner.status_code == 404

    assert client.delete(f"/admin/users/user-1/mcp-tokens/{token_id}", headers=admin).status_code == 200
    assert keycloak.revoked
    assert client.get("/admin/users/user-1/mcp-tokens", headers=admin).json()[0]["status"] == "revoked"


def test_only_am_admin_may_manage_other_users_tokens(client, monkeypatch):
    token_id = _make(client, monkeypatch, "u1-tok")
    for role in ("am-user", "admin"):
        headers = _as_role(role)
        assert client.get("/admin/users/user-1/mcp-tokens", headers=headers).status_code == 403
        url = f"/admin/users/user-1/mcp-tokens/{token_id}"
        assert client.delete(url, headers=headers).status_code == 403


def test_active_token_cap(client, monkeypatch):
    monkeypatch.setattr("am_identity.api.pat_router.MAX_ACTIVE_TOKENS", 2)
    first = _make(client, monkeypatch, "one")
    _make(client, monkeypatch, "two")
    full = client.post("/users/me/mcp-tokens", json={"label": "three"}, headers=_auth(monkeypatch))
    assert full.status_code == 409
    client.delete(f"/users/me/mcp-tokens/{first}", headers=_auth(monkeypatch))
    _make(client, monkeypatch, "three")


def test_create_is_rate_limited_per_user(client, monkeypatch):
    for n in range(10):
        _make(client, monkeypatch, f"t{n}")
    over = client.post("/users/me/mcp-tokens", json={"label": "x"}, headers=_auth(monkeypatch))
    assert over.status_code == 429
    _make(client, monkeypatch, "other-user", user="user-2")


def test_disabling_a_user_ends_their_tokens(client, monkeypatch):
    from am_identity.deps import get_identity_provider
    from am_identity.services import tool_access

    ended = []

    class _Tools:
        async def end(self, *, user_id=None, email=None):
            ended.append(user_id)

    class _Provider:
        async def set_user_enabled(self, user_id, enabled):
            return {"id": user_id, "username": "u", "email": "u@asrax.in", "enabled": enabled, "roles": []}

    app.dependency_overrides[get_identity_provider] = _Provider
    app.dependency_overrides[tool_access.get_tool_access] = _Tools
    admin = _as_role("am-admin")
    for enabled in (True, False):
        r = client.post("/admin/users/user-1/enabled", json={"enabled": enabled}, headers=admin)
        assert r.status_code == 200, r.text
    assert ended == ["user-1"]
