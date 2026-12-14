"""AI tools get their own tokens, and every way of ending access works."""

from __future__ import annotations

import pytest

from am_identity.main import app
from am_platform_security import get_token_validator

from conftest_mcp import client, keycloak  # noqa: F401
from mcp_fakes import (
    FakeValidator,
    authorize,
    connect,
    decide,
    keycloak_return,
    query_of,
    refresh,
    refresh_concurrently,
    register,
)


@pytest.fixture
def issued(client):
    return connect(client)


def again(client, issued, token=None):
    return refresh(client, issued["client_id"], token or issued["refresh_token"])


def test_token_is_ours_not_the_users_session(issued):
    assert issued["access_token"].startswith("amt_")
    assert issued["refresh_token"].startswith("amr_")
    assert "kc-" not in issued["access_token"] + issued["refresh_token"]
    assert issued["expires_in"] == 900
    assert issued["scope"] == "openid profile mcp:read"


def test_approval_sends_the_browser_to_keycloak_first(client):
    client_id = register(client).json()["client_id"]
    consent = query_of(authorize(client, client_id).headers["location"])["consent_token"]
    url = decide(client, consent).json()["redirect_url"]
    assert url.startswith("https://kc.test/auth?")
    assert "/oauth/keycloak/callback" in url


def test_someone_else_signing_in_at_keycloak_is_refused(client, keycloak):
    client_id = register(client).json()["client_id"]
    consent = query_of(authorize(client, client_id).headers["location"])["consent_token"]
    url = decide(client, consent).json()["redirect_url"]
    keycloak.signs_in_as = "attacker"
    back = keycloak_return(client, url)
    assert query_of(back.headers["location"])["error"] == "access_denied"
    assert keycloak.revoked, "the unwanted Keycloak session must be ended"


def test_cancelling_at_keycloak_tells_the_tool(client):
    client_id = register(client).json()["client_id"]
    consent = query_of(authorize(client, client_id).headers["location"])["consent_token"]
    url = decide(client, consent).json()["redirect_url"]
    back = keycloak_return(client, url, error="access_denied")
    assert query_of(back.headers["location"]) == {"error": "access_denied", "state": "xyz"}


def test_keycloak_return_cannot_be_replayed(client):
    client_id = register(client).json()["client_id"]
    consent = query_of(authorize(client, client_id).headers["location"])["consent_token"]
    url = decide(client, consent).json()["redirect_url"]
    assert keycloak_return(client, url).status_code == 302
    assert keycloak_return(client, url).status_code == 400


def test_refresh_rotates_and_reuse_kills_the_grant(client, issued):
    second = again(client, issued).json()
    assert second["refresh_token"] != issued["refresh_token"]
    assert again(client, issued).status_code == 400
    assert again(client, issued, second["refresh_token"]).status_code == 400


def test_another_client_cannot_use_the_refresh_token(client, issued):
    other = register(client).json()["client_id"]
    assert refresh(client, other, issued["refresh_token"]).json()["error"] == "invalid_grant"
    assert again(client, issued).status_code == 200


def test_unknown_refresh_token_is_invalid_grant(client, issued):
    r = again(client, issued, "amr_nope")
    assert (r.status_code, r.json()["error"]) == (400, "invalid_grant")


def test_revoke_stops_refresh(client, issued, sign_in_as, keycloak):
    sign_in_as("user-1")
    listed = client.get("/users/me/oauth-clients").json()["clients"]
    assert [c["client_id"] for c in listed] == [issued["client_id"]]
    client.delete(f"/users/me/oauth-clients/{issued['client_id']}")
    assert again(client, issued).json()["error"] == "invalid_grant"
    assert client.get("/users/me/oauth-clients").json()["clients"] == []
    assert keycloak.revoked


def test_one_user_cannot_revoke_anothers_grant(client, issued, sign_in_as):
    sign_in_as("user-2")
    client.delete(f"/users/me/oauth-clients/{issued['client_id']}")
    assert again(client, issued).status_code == 200


def test_sign_out_everywhere_disconnects_tools(client, issued, sign_in_as):
    sign_in_as("user-1")
    assert client.delete("/users/me/login-sessions").status_code == 204
    assert again(client, issued).json()["error"] == "invalid_grant"


def test_ended_keycloak_session_gives_invalid_grant(client, issued, keycloak):
    keycloak.session_ends()
    r = again(client, issued)
    assert (r.status_code, r.json()["error"]) == (400, "invalid_grant")
    keycloak.recovers()
    assert again(client, issued).status_code == 400


def test_keycloak_outage_keeps_the_grant(client, issued, keycloak):
    keycloak.goes_down()
    r = again(client, issued)
    assert (r.status_code, r.json()["error"]) == (503, "temporarily_unavailable")
    keycloak.recovers()
    assert again(client, issued).status_code == 200


def test_two_refreshes_at_once_give_one_winner(client, issued, keycloak):
    keycloak.delay = 0.3
    codes = refresh_concurrently(client, issued["client_id"], issued["refresh_token"])
    assert sorted(codes) == [200, 400]
    assert keycloak.refreshes == 1


@pytest.mark.parametrize(
    "path,body",
    [
        (
            "/auth/change-password",
            {"email": "User-1@example.com", "current_password": "Old-pass-1234", "new_password": "New-pass-1234"},
        ),
        ("/auth/password-reset/confirm", {"token": "t" * 20, "new_password": "New-pass-1234"}),
        ("/users/me/request-deletion", {"feedback": "bye"}),
    ],
)
def test_account_changes_disconnect_tools(client, issued, sign_in_as, path, body):
    sign_in_as("user-1")
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    assert again(client, issued).json()["error"] == "invalid_grant"


class BrokenKeys:
    def validate(self, token: str, **_):
        raise RuntimeError("signing keys not reachable")


def test_refresh_survives_a_token_that_cannot_be_checked_once(client, issued, keycloak):
    app.dependency_overrides[get_token_validator] = BrokenKeys
    assert again(client, issued).status_code == 503
    app.dependency_overrides[get_token_validator] = FakeValidator
    assert again(client, issued).status_code == 200
    assert keycloak.refreshes == 2
