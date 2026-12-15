import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from am_mcp_hub.adapters.registry import is_tool_allowed
from am_mcp_hub.main import app
from am_mcp_hub.services.auth import AuthContext, resolve_auth


def test_is_tool_allowed_default_deny_and_scopes():
    viewer = AuthContext(
        subject="user-1",
        org_slug="asrax",
        roles=("viewer",),
        scopes=("mcp:read", "mcp:tools"),
    )
    read_only = AuthContext(
        subject="user-2",
        org_slug="asrax",
        roles=("platform_admin",),
        scopes=("mcp:read",),
    )
    admin = AuthContext(
        subject="admin-1",
        org_slug="asrax",
        roles=("platform_admin",),
        scopes=("mcp:read", "mcp:tools"),
    )

    internal_tool = {"name": "hub_status"}  # defaults to internal + mcp:tools
    public_read = {
        "name": "list_skills",
        "visibility": "public",
        "required_roles": (),
        "required_scope": "mcp:read",
    }
    paid_tool = {
        "name": "mkt_studio_run",
        "visibility": "subscriber",
        "required_roles": ("mkt_pro",),
        "required_scope": "mcp:tools",
    }

    assert is_tool_allowed(viewer, public_read) is True
    assert is_tool_allowed(viewer, internal_tool) is False
    assert is_tool_allowed(viewer, paid_tool) is False

    assert is_tool_allowed(read_only, public_read) is True
    assert is_tool_allowed(read_only, internal_tool) is False

    assert is_tool_allowed(admin, internal_tool) is True
    assert is_tool_allowed(admin, paid_tool) is True


@pytest.mark.asyncio
async def test_resolve_auth_fails_closed_on_identity_http_error(monkeypatch):
    class _BrokenClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            raise httpx.ConnectError("identity down")

    monkeypatch.setattr("am_mcp_hub.services.auth.httpx.AsyncClient", _BrokenClient)

    class _FakeReq:
        headers = {"Authorization": "Bearer arbitrary-unverified-token"}
        base_url = "https://mcp-dev.asrax.in/"

    with pytest.raises(HTTPException) as exc:
        await resolve_auth(_FakeReq(), session=None)  # type: ignore[arg-type]
    assert exc.value.status_code == 503


def test_viewer_cannot_list_or_call_internal_tools(monkeypatch):
    class _OkResp:
        status_code = 200

        def json(self):
            return {
                "sub": "ext-user-1",
                "email": "ext@example.com",
                "roles": ["viewer"],
            }

    class _OkClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            return _OkResp()

    monkeypatch.setattr("am_mcp_hub.services.auth.httpx.AsyncClient", _OkClient)

    with TestClient(app) as client:
        headers = {"Authorization": "Bearer valid-ext-token"}

        listed = client.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert listed.status_code == 200
        names = {t["name"] for t in listed.json()["result"]["tools"]}
        # Staff-read catalog is allowed for am-viewer; write-tier tasks are not.
        assert "list_skills" in names
        assert "hub_status" in names
        assert "task_claim" not in names

        called = client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "task_claim", "arguments": {"task_id": "x"}},
            },
        )
        assert called.status_code == 200
        err = called.json().get("error") or {}
        assert err.get("code") in {-32003, -32601}
