"""Check AI-tool tokens with am-identity. Answers are cached for at most a minute."""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass

import httpx

from am_mcp_hub.core.config import get_settings

logger = logging.getLogger(__name__)

PREFIX = "amt_"
_CACHE_TTL = 60
_CACHE_SIZE = 2000
_REFUSED_TTL = 30

_transport: httpx.AsyncBaseTransport | None = None
_cache: dict[str, tuple[float, "VerifiedToken"]] = {}
_service_token: tuple[float, str] | None = None
_refused: dict[str, float] = {}
_now = time.monotonic


class McpCheckUnavailable(Exception):
    """The token could not be checked. The tool should keep it and retry."""


@dataclass(frozen=True, slots=True)
class VerifiedToken:
    subject: str
    email: str | None
    roles: tuple[str, ...]
    scopes: tuple[str, ...]
    downstream_token: str
    expires_in: int


def clear_cache() -> None:
    global _service_token
    _cache.clear()
    _refused.clear()
    _service_token = None


async def _get_service_token(client: httpx.AsyncClient) -> str:
    global _service_token
    if _service_token and _service_token[0] > _now():
        return _service_token[1]
    settings = get_settings()
    if not (settings.oidc_token_url and settings.hub_client_secret):
        raise McpCheckUnavailable("OIDC_TOKEN_URL or HUB_CLIENT_SECRET is not set")
    response = await client.post(
        settings.oidc_token_url,
        data={
            "grant_type": "client_credentials",
            "client_id": settings.hub_client_id,
            "client_secret": settings.hub_client_secret,
        },
    )
    response.raise_for_status()
    body = response.json()
    token = str(body["access_token"])
    _service_token = (_now() + int(body.get("expires_in") or 60) - 30, token)
    return token


async def _ask_identity(token: str, resource: str) -> dict:
    global _service_token
    from am_mcp_hub.core.config import identity_api_base

    url = f"{identity_api_base()}/internal/mcp-tokens/verify"
    try:
        async with httpx.AsyncClient(timeout=20.0, transport=_transport) as client:
            service = await _get_service_token(client)
            response = await client.post(
                url,
                json={"token": token, "resource": resource},
                headers={"Authorization": f"Bearer {service}"},
            )
            if response.status_code in (401, 403):
                _service_token = None
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise McpCheckUnavailable(type(exc).__name__) from exc


def _key(token: str, resource: str) -> str:
    return hashlib.sha256(f"{resource}\n{token}".encode()).hexdigest()


async def verify_mcp_token(token: str, resource: str) -> VerifiedToken | None:
    """None means the token is not valid. Raises McpCheckUnavailable when unsure."""
    key = _key(token, resource)
    cached = _cache.get(key)
    if cached and cached[0] > _now():
        return cached[1]
    _cache.pop(key, None)
    if _refused.get(key, 0) > _now():
        return None

    try:
        body = await _ask_identity(token, resource)
    except McpCheckUnavailable as exc:
        logger.error("MCP token check unavailable: %s", exc)
        raise
    if not body.get("active"):
        if len(_refused) >= _CACHE_SIZE:
            _refused.pop(next(iter(_refused)))
        _refused[key] = _now() + _REFUSED_TTL
        return None

    verified = VerifiedToken(
        subject=str(body["sub"]),
        email=body.get("email"),
        roles=tuple(str(r).strip().lower() for r in body.get("roles") or [] if str(r).strip()),
        scopes=tuple(str(body.get("scope") or "").split()),
        downstream_token=str(body["downstream_token"]),
        expires_in=int(body.get("expires_in") or 0),
    )
    ttl = min(_CACHE_TTL, verified.expires_in)
    if ttl > 0:
        if len(_cache) >= _CACHE_SIZE:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (_now() + ttl, verified)
    return verified
