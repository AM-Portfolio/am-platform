from fastapi.testclient import TestClient

from am_mcp_hub.core.config import get_settings
from am_mcp_hub.main import app


def test_oauth_metadata_points_to_identity():
    client = TestClient(app)
    expected_identity = get_settings().identity_url.rstrip("/")

    prm = client.get("/.well-known/oauth-protected-resource")
    assert prm.status_code == 200
    assert prm.json()["authorization_servers"] == [expected_identity]

    asm = client.get("/.well-known/oauth-authorization-server")
    assert asm.status_code == 200
    assert asm.json()["authorization_endpoint"] == f"{expected_identity}/oauth/authorize"


def test_mcp_unauthenticated_returns_www_authenticate_header():
    client = TestClient(app)
    resp = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert resp.status_code == 401
    www_auth = resp.headers.get("www-authenticate", "")
    assert "Bearer" in www_auth
    assert "/.well-known/oauth-protected-resource" in www_auth
