"""Fakes and helpers for AI-tool sign-in tests. Keycloak is the only thing faked."""

from __future__ import annotations

import asyncio
import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlparse

from am_identity.services.downstream import KeycloakUnavailable, SessionEnded
from am_platform_security import AuthContext

REDIRECT = "http://127.0.0.1:4321/callback"
VERIFIER = "test-pkce-verifier-1234567890-abcdefghijklmnop"
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
)


class FakeProvider:
    async def exchange_handoff(self, code: str) -> dict:
        user = {"good-handoff": "user-1", "other-handoff": "user-2"}[code]
        return {"access_token": f"web-{user}", "refresh_token": "web-refresh", "expires_in": 3600}

    async def logout_user_sessions(self, user_id: str) -> None:
        return None

    async def change_password(self, **_) -> dict:
        return {"status": "password_updated"}

    async def confirm_password_reset(self, **_) -> dict:
        return {"status": "password_updated", "user_id": "user-1"}

    async def set_user_attributes(self, user_id: str, attributes: dict) -> None:
        return None


class FakeValidator:
    def validate(self, token: str, **_) -> AuthContext:
        user = token.split("-", 1)[1].split(".")[0]
        return AuthContext(
            subject=user,
            roles=["am-user"],
            claims={"email": f"{user}@example.com", "sub": user},
            access_token=token,
        )


class FakeKeycloak:
    """Stands in for the `am-mcp` client on Keycloak."""

    def __init__(self) -> None:
        self.signs_in_as = "user-1"
        self.failure: Exception | None = None
        self.delay = 0.0
        self.refreshes = 0
        self.rotates = True
        self.live: set[str] = set()
        self.issued = 0
        self.revoked: list[str] = []

    def authorize_url(self, *, state: str, redirect_uri: str) -> str:
        return f"https://kc.test/auth?state={state}&redirect_uri={redirect_uri}"

    async def issue_for_user(self, user_id: str) -> dict:
        if self.failure:
            raise self.failure
        return self._tokens()

    async def exchange_code(self, code: str, redirect_uri: str) -> dict:
        return self._tokens()

    async def refresh(self, refresh_token: str) -> dict:
        await asyncio.sleep(self.delay)
        if self.failure:
            raise self.failure
        if self.rotates and refresh_token not in self.live:
            raise SessionEnded()  # an old token ends the session, as Keycloak does
        self.live.discard(refresh_token)
        self.refreshes += 1
        return self._tokens()

    async def revoke(self, refresh_token: str) -> None:
        self.revoked.append(refresh_token)

    def _tokens(self) -> dict:
        self.issued += 1
        self.live.add(f"kc-refresh-{self.issued}")
        return {
            "access_token": f"kc-{self.signs_in_as}",
            "refresh_token": f"kc-refresh-{self.issued}",
            "expires_in": 3600,
        }

    def session_ends(self) -> None:
        self.failure = SessionEnded()

    def goes_down(self) -> None:
        self.failure = KeycloakUnavailable()

    def recovers(self) -> None:
        self.failure = None


def query_of(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def register(client, uri: str = REDIRECT):
    return client.post("/oauth/register", json={"client_name": "Claude Code", "redirect_uris": [uri]})


def authorize(client, client_id, *, redirect_uri=REDIRECT, handoff="good-handoff", **extra):
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "state": "xyz",
        **extra,
    }
    if handoff:
        params["handoff"] = handoff
    return client.get("/oauth/authorize", params=params, follow_redirects=False)


def decide(client, consent_token, decision="allow", tier="read"):
    return client.post(
        "/oauth/authorize/consent",
        json={"consent_token": consent_token, "decision": decision, "access_tier": tier},
    )


def keycloak_return(client, redirect_url, **params):
    """The browser coming back from the Keycloak sign-in."""
    state = query_of(redirect_url)["state"]
    params = params or {"code": "kc-code"}
    return client.get(
        "/oauth/keycloak/callback", params={"state": state, **params}, follow_redirects=False
    )


def exchange(client, client_id, code, verifier=VERIFIER):
    return client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )


def connect(client, *, handoff="good-handoff", tier="read", client_id=None) -> dict:
    """The whole flow: register, sign in, consent, token."""
    client_id = client_id or register(client).json()["client_id"]
    consent = query_of(authorize(client, client_id, handoff=handoff).headers["location"])
    allowed = decide(client, consent["consent_token"], tier=tier).json()["redirect_url"]
    code = query_of(allowed)["code"]
    return {"client_id": client_id, **exchange(client, client_id, code).json()}


def refresh(client, client_id, refresh_token):
    return client.post(
        "/oauth/token",
        data={"grant_type": "refresh_token", "client_id": client_id, "refresh_token": refresh_token},
    )


def refresh_concurrently(client, client_id, refresh_token, times=2) -> list[int]:
    with ThreadPoolExecutor(times) as pool:
        calls = [pool.submit(refresh, client, client_id, refresh_token) for _ in range(times)]
        return [call.result().status_code for call in calls]
