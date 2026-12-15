import pytest
from fastapi.testclient import TestClient

from am_mcp_hub.main import app
from am_mcp_hub.services.auth import AuthContext, require_mcp_auth


def _ctx(*roles: str) -> AuthContext:
    return AuthContext(
        subject="u1",
        org_slug="asrax",
        roles=roles,
        scopes=("mcp:read", "mcp:tools"),
        token="t",
    )


@pytest.fixture
def client_admin(monkeypatch):
    monkeypatch.setenv("HUB_UPSTREAM_SERVERS", "[]")
    app.dependency_overrides[require_mcp_auth] = lambda: _ctx("am-admin")
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def client_viewer(monkeypatch):
    monkeypatch.setenv("HUB_UPSTREAM_SERVERS", "[]")
    app.dependency_overrides[require_mcp_auth] = lambda: _ctx("am-viewer")
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_unknown_plugin_404(client_admin):
    resp = client_admin.post("/mcp/not-a-real-plugin", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert resp.status_code == 404


def test_viewer_cannot_connect_marketing(client_viewer):
    resp = client_viewer.post("/mcp/marketing", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert resp.status_code == 403


def test_platform_list_excludes_marketing_tools(client_admin):
    resp = client_admin.post(
        "/mcp/platform",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert resp.status_code == 200
    tools = resp.json()["result"]["tools"]
    names = [t["name"] for t in tools]
    assert "hub_status" in names or "plugin_status" in names
    assert not any(n.startswith("mkt_") for n in names)


def test_cross_plugin_call_unknown(client_admin):
    resp = client_admin.post(
        "/mcp/platform",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "mkt_does_not_exist_here", "arguments": {}},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("error", {}).get("code") == -32601
