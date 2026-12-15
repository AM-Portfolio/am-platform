"""Each connected AI tool has its own Keycloak session, through the `am-mcp` client."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlencode

import httpx

from am_identity.core.config import IdentitySettings, get_settings

logger = logging.getLogger(__name__)


class SessionEnded(Exception):
    """Keycloak says the tool's session is over. The grant must be revoked."""


class KeycloakUnavailable(Exception):
    """Anything else. The grant stays, the caller may retry."""


class TokensUnchecked(KeycloakUnavailable):
    """Keycloak refreshed, but the result could not be checked. The new tokens must be kept."""

    def __init__(self, tokens: dict[str, Any]) -> None:
        super().__init__("token not verifiable")
        self.tokens = tokens


class DownstreamKeycloak:
    def __init__(
        self, settings: IdentitySettings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._settings = settings
        self._transport = transport

    def authorize_url(self, *, state: str, redirect_uri: str) -> str:
        """Where the user's browser goes to give the tool its own session."""
        query = urlencode(
            {
                "client_id": self._settings.mcp_client_id,
                "response_type": "code",
                "redirect_uri": redirect_uri,
                "scope": "openid offline_access",
                "state": state,
            }
        )
        issuer = self._settings.oidc_issuer.rstrip("/")
        return f"{issuer}/protocol/openid-connect/auth?{query}"

    async def issue_for_user(self, user_id: str) -> dict[str, Any]:
        """Mint an offline Keycloak session server-side without exposing Keycloak."""
        return await self._token(
            grant_type="urn:ietf:params:oauth:grant-type:token-exchange",
            requested_subject=user_id,
            scope="openid offline_access",
        )

    async def exchange_code(self, code: str, redirect_uri: str) -> dict[str, Any]:
        return await self._token(
            grant_type="authorization_code", code=code, redirect_uri=redirect_uri
        )

    async def refresh(self, refresh_token: str) -> dict[str, Any]:
        return await self._token(grant_type="refresh_token", refresh_token=refresh_token)

    async def revoke(self, refresh_token: str) -> None:
        url = self._settings.oidc_token_url.rsplit("/", 1)[0] + "/revoke"
        try:
            response = await self._post(
                url, {"token": refresh_token, "token_type_hint": "refresh_token"}
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("Keycloak session not ended: %s", type(exc).__name__)

    async def _post(self, url: str, form: dict[str, str]) -> httpx.Response:
        form = {
            "client_id": self._settings.identity_client_id,
            "client_secret": self._settings.identity_client_secret,
            **form,
        }
        async with httpx.AsyncClient(
            timeout=10.0, verify=self._settings.verify_ssl, transport=self._transport
        ) as client:
            return await client.post(url, data=form)

    async def _token(self, **form: str) -> dict[str, Any]:
        try:
            response = await self._post(self._settings.oidc_token_url, form)
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise KeycloakUnavailable(type(exc).__name__) from exc
        if response.status_code == 200 and body.get("access_token"):
            return body
        if response.status_code == 400 and body.get("error") == "invalid_grant":
            raise SessionEnded()
        raise KeycloakUnavailable(f"status {response.status_code}")


def renew_with(keycloak, validator, run_blocking):
    """Refresh a tool's Keycloak session and re-read what the user may do."""

    async def renew(refresh_token: str) -> dict[str, Any]:
        tokens = await keycloak.refresh(refresh_token)
        try:
            context = await run_blocking(validator.validate, tokens["access_token"])
        except Exception as exc:  # noqa: BLE001 - cannot check it: retry later
            raise TokensUnchecked(tokens) from exc
        return {**tokens, "roles": context.roles, "email": context.claims.get("email")}

    return renew


def get_downstream_keycloak() -> DownstreamKeycloak:
    return DownstreamKeycloak(get_settings())
