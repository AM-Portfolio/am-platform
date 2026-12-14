import base64
import hashlib
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from am_identity.main import app


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def test_oauth_metadata_and_dcr_pkce_flow(monkeypatch):
    client = TestClient(app)

    meta = client.get("/.well-known/oauth-authorization-server")
    assert meta.status_code == 200
    body = meta.json()
    assert body["code_challenge_methods_supported"] == ["S256"]
    assert body["registration_endpoint"].endswith("/oauth/register")

    reg = client.post(
        "/oauth/register",
        json={
            "client_name": "Claude Code",
            "redirect_uris": ["http://127.0.0.1:4321/callback"],
        },
    )
    assert reg.status_code == 201
    client_id = reg.json()["client_id"]

    verifier = "test-pkce-verifier-1234567890"
    challenge = _pkce_challenge(verifier)

    # Unauthenticated authorize redirects to am-auth-ui /login
    unauth = client.get(
        "/oauth/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:4321/callback",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz",
        },
        follow_redirects=False,
    )
    assert unauth.status_code == 302
    assert "/login?" in unauth.headers["location"]

    # With valid handoff code, redirects back to client with authorization code
    async def _fake_exchange(_req, code):
        if code == "good-handoff":
            return {
                "access_token": "jwt-access-123",
                "refresh_token": "jwt-refresh-456",
                "expires_in": 3600,
                "user_id": "user-1",
            }
        return None

    monkeypatch.setattr(
        "am_identity.api.oauth_router._exchange_handoff",
        _fake_exchange,
    )

    auth_resp = client.get(
        "/oauth/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:4321/callback",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz",
            "handoff": "good-handoff",
        },
        follow_redirects=False,
    )
    assert auth_resp.status_code == 302
    parsed = urlparse(auth_resp.headers["location"])
    qs = parse_qs(parsed.query)
    assert qs["state"] == ["xyz"]
    auth_code = qs["code"][0]

    # Wrong verifier fails
    bad_tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": auth_code,
            "redirect_uri": "http://127.0.0.1:4321/callback",
            "client_id": client_id,
            "code_verifier": "wrong-verifier",
        },
    )
    assert bad_tok.status_code == 400

    # Valid verifier succeeds (Note: auth_code was not popped on failed attempt? Wait: it WAS popped!)
    # Re-issue a fresh code for the happy-path exchange
    auth_resp2 = client.get(
        "/oauth/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": "http://127.0.0.1:4321/callback",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz",
            "handoff": "good-handoff",
        },
        follow_redirects=False,
    )
    auth_code2 = parse_qs(urlparse(auth_resp2.headers["location"]).query)["code"][0]

    good_tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": auth_code2,
            "redirect_uri": "http://127.0.0.1:4321/callback",
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert good_tok.status_code == 200
    tok_json = good_tok.json()
    assert tok_json["access_token"] == "jwt-access-123"
    assert tok_json["token_type"] == "Bearer"
