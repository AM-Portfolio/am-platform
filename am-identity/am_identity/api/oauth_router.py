from __future__ import annotations

import base64
import hashlib
import ipaddress
import logging
import os
import secrets
import socket
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse
import httpx
from pydantic import BaseModel, Field

from am_identity.core.config import get_settings
from am_identity.deps import get_identity_provider
from am_identity.email.rate_limit import enforce_limit, enforce_rate_limit, limit_ip
from am_identity.providers.interface import IIdentityProvider
from am_identity.services.downstream import (
    DownstreamKeycloak,
    KeycloakUnavailable,
    SessionEnded,
    get_downstream_keycloak,
    renew_with,
)
from am_identity.services.oauth_store import OAuthStore, TokenPair, get_oauth_store
from am_platform_security import (
    AuthContext,
    TokenValidator,
    get_token_validator,
    require_auth_context,
)

router = APIRouter(tags=["oauth"])
logger = logging.getLogger(__name__)

_CODE_TTL_SECONDS = 300
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}

_TIER_SCOPES = {
    "read": "openid profile mcp:read",
    "create_read": "openid profile mcp:read mcp:create",
    "full": "openid profile mcp:read mcp:create mcp:tools",
}


class DynamicClientRegisterRequest(BaseModel):
    client_name: str = Field(default="MCP Client", min_length=1, max_length=120)
    redirect_uris: list[str] = Field(min_length=1)
    grant_types: list[str] = Field(
        default_factory=lambda: ["authorization_code", "refresh_token"]
    )
    response_types: list[str] = Field(default_factory=lambda: ["code"])
    token_endpoint_auth_method: str = "none"
    scope: str = "openid profile mcp:read mcp:tools"


def _public_identity_base(request: Request) -> str:
    configured = os.getenv("IDENTITY_PUBLIC_URL", "").strip().rstrip("/")
    if configured:
        return configured
    return str(request.base_url).rstrip("/")


def _auth_ui_base() -> str:
    return os.getenv("AUTH_UI_BASE_URL", "https://am-dev.asrax.in").strip().rstrip("/")


def _verify_pkce_s256(code_verifier: str, code_challenge: str) -> bool:
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return secrets.compare_digest(computed, code_challenge)


def _redirect_allowed(uri: str) -> bool:
    """https, loopback http, or Cursor's app scheme (older Cursor builds)."""
    parsed = urlparse(uri)
    if parsed.fragment:
        return False
    if parsed.scheme == "https":
        return bool(parsed.hostname)
    if parsed.scheme == "http":
        return parsed.hostname in _LOOPBACK_HOSTS
    return parsed.scheme == "cursor"


def _redirect_matches(uri: str, registered: list[str]) -> bool:
    """Exact match, except loopback http may use any port (RFC 8252 section 7.3)."""
    if uri in registered:
        return True
    wanted = urlparse(uri)
    if wanted.scheme != "http" or wanted.hostname not in _LOOPBACK_HOSTS or "@" in wanted.netloc:
        return False
    for candidate in map(urlparse, registered):
        if (
            candidate.scheme == "http"
            and candidate.hostname == wanted.hostname
            and candidate._replace(netloc="") == wanted._replace(netloc="")
        ):
            return True
    return False


def _resolve_resource(resource: str | None) -> str:
    """The MCP server the tool wants. Restricted to the configured list."""
    allowed = [
        r.strip().rstrip("/")
        for r in get_settings().mcp_allowed_resources.split(",")
        if r.strip()
    ]
    wanted = (resource or "").strip().rstrip("/")
    if not allowed:
        return wanted
    if not wanted:
        return allowed[0]
    if wanted not in allowed:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Unknown resource")
    return wanted


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/openid-configuration")
async def oauth_authorization_server_metadata(request: Request) -> dict[str, Any]:
    base = _public_identity_base(request)
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "scopes_supported": ["openid", "profile", "mcp:read", "mcp:create", "mcp:tools"],
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
        "code_challenge_methods_supported": ["S256"],
        "client_id_metadata_document_supported": True,
    }


@router.post("/oauth/register", status_code=status.HTTP_201_CREATED)
async def register_oauth_client(
    payload: DynamicClientRegisterRequest,
    request: Request,
    store: OAuthStore = Depends(get_oauth_store),
) -> dict[str, Any]:
    await enforce_rate_limit(request, name="oauth-register", limit=10, strict=True)
    if not all(_redirect_allowed(uri) for uri in payload.redirect_uris):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="redirect_uris must use https, or http on this computer",
        )
    client_id = f"mcp_{secrets.token_urlsafe(16)}"
    record = {
        "client_id": client_id,
        "client_name": payload.client_name,
        "redirect_uris": payload.redirect_uris,
        "grant_types": payload.grant_types,
        "response_types": payload.response_types,
        "token_endpoint_auth_method": "none",
        "scope": payload.scope,
        "created_at": int(time.time()),
    }
    await store.save_client(record)
    return record


def _is_safe_cimd_url(url: str) -> bool:
    """Block SSRF against loopback, private, link-local, or cluster-internal hosts."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith((".local", ".internal")):
        return False
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_reserved
                or ip.is_multicast
            ):
                return False
    except OSError:
        return False
    return True


async def _resolve_client(client_id: str, store: OAuthStore) -> dict[str, Any] | None:
    """A registered client, or one described by the metadata document at its https id."""
    if client_id.startswith("https://") and _is_safe_cimd_url(client_id):
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(client_id)
            if resp.status_code == 200 and len(resp.content) <= 65536:
                doc = resp.json()
                if isinstance(doc, dict) and isinstance(doc.get("redirect_uris"), list):
                    record = {
                        "client_id": client_id,
                        "client_name": str(doc.get("client_name") or client_id),
                        "redirect_uris": [str(u) for u in doc["redirect_uris"]],
                    }
                    await store.save_client(record)
                    return record
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Client metadata not readable: %s", type(exc).__name__)
    return await store.get_client(client_id)


class OAuthConsentDecisionRequest(BaseModel):
    consent_token: str = Field(min_length=1)
    decision: str = Field(default="deny")
    access_tier: str = Field(default="read")


@router.get("/oauth/authorize")
async def oauth_authorize(
    request: Request,
    client_id: str = Query(...),
    redirect_uri: str = Query(...),
    response_type: str = Query("code"),
    code_challenge: str = Query(...),
    code_challenge_method: str = Query("S256"),
    state: str = Query(""),
    scope: str = Query("openid profile mcp:read mcp:tools"),
    resource: str | None = Query(None),
    handoff: str | None = Query(None),
    provider: IIdentityProvider = Depends(get_identity_provider),
    validator: TokenValidator = Depends(get_token_validator),
    store: OAuthStore = Depends(get_oauth_store),
):
    client = await _resolve_client(client_id, store)
    if (
        not client
        or not _redirect_matches(redirect_uri, client["redirect_uris"])
        or not _redirect_allowed(redirect_uri)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid client_id or redirect_uri",
        )
    if response_type != "code" or code_challenge_method != "S256" or not code_challenge:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PKCE S256 authorization_code flow required",
        )
    target = _resolve_resource(resource)

    if not handoff:
        base = _public_identity_base(request)
        param_map = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": response_type,
            "code_challenge": code_challenge,
            "code_challenge_method": code_challenge_method,
            "state": state,
            "scope": scope,
        }
        if resource:
            param_map["resource"] = resource
        params = urlencode(param_map)
        return_to = f"{base}/oauth/authorize?{params}"
        login_url = f"{_auth_ui_base()}/login?{urlencode({'redirect': return_to})}"
        return RedirectResponse(url=login_url, status_code=status.HTTP_302_FOUND)

    tokens_model = await provider.exchange_handoff(handoff)
    tokens = (
        tokens_model.model_dump()
        if hasattr(tokens_model, "model_dump")
        else dict(tokens_model)
    )

    # Who is approving comes from the verified token, never from what the caller says.
    context = await run_in_threadpool(validator.validate, str(tokens.get("access_token") or ""))
    consent_token = await store.put_pending(
        "consent",
        {
            "client_id": client_id,
            "client_name": client.get("client_name") or client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": code_challenge,
            "state": state,
            "resource": target,
            "user_id": context.subject,
            "email": str(context.claims.get("email") or ""),
            "roles": context.roles,
        },
        ttl=_CODE_TTL_SECONDS,
    )
    consent_url = f"{_auth_ui_base()}/oauth/consent?{urlencode({'consent_token': consent_token})}"
    return RedirectResponse(url=consent_url, status_code=status.HTTP_302_FOUND)


@router.get("/oauth/consent/{consent_token}")
async def get_oauth_consent_session(
    consent_token: str,
    store: OAuthStore = Depends(get_oauth_store),
) -> dict[str, Any]:
    entry = await store.peek_pending("consent", consent_token)
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Consent session not found or expired",
        )
    redirect = urlparse(entry["redirect_uri"])
    return {
        "client_id": entry["client_id"],
        "client_name": entry["client_name"],
        "resource": entry["resource"] or "Asrax MCP Gateway",
        "user_email": entry["email"] or entry["user_id"],
        "redirect_host": redirect.hostname or redirect.scheme,
    }


@router.post("/oauth/authorize/consent")
async def oauth_authorize_consent(
    payload: OAuthConsentDecisionRequest,
    validator: TokenValidator = Depends(get_token_validator),
    store: OAuthStore = Depends(get_oauth_store),
    keycloak: DownstreamKeycloak = Depends(get_downstream_keycloak),
) -> dict[str, str]:
    entry = await store.take_pending("consent", payload.consent_token)
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Consent session expired; please restart authorization",
        )

    if payload.decision != "allow":
        return {"redirect_url": _back_to_tool(entry, error="access_denied")}

    granted_scope = _TIER_SCOPES.get(payload.access_tier, _TIER_SCOPES["read"])
    try:
        tokens = await keycloak.issue_for_user(entry["user_id"])
        context = await run_in_threadpool(validator.validate, tokens["access_token"])
    except (SessionEnded, KeycloakUnavailable, HTTPException):
        return {"redirect_url": _back_to_tool(entry, error="temporarily_unavailable")}

    if context.subject != entry["user_id"]:
        if tokens.get("refresh_token"):
            await keycloak.revoke(tokens["refresh_token"])
        return {"redirect_url": _back_to_tool(entry, error="access_denied")}

    auth_code = await store.put_pending(
        "code",
        {
            **entry,
            "scope": granted_scope,
            "roles": context.roles,
            "downstream": {
                key: tokens.get(key) for key in ("access_token", "refresh_token", "expires_in")
            },
        },
        ttl=_CODE_TTL_SECONDS,
    )
    return {"redirect_url": _back_to_tool(entry, code=auth_code)}


def _keycloak_callback(request: Request) -> str:
    return f"{_public_identity_base(request)}/oauth/keycloak/callback"


def _back_to_tool(entry: dict[str, Any], **params: str) -> str:
    if entry["state"]:
        params["state"] = entry["state"]
    redirect_uri = entry["redirect_uri"]
    sep = "&" if "?" in redirect_uri else "?"
    return f"{redirect_uri}{sep}{urlencode(params)}"


@router.get("/oauth/keycloak/callback")
async def oauth_keycloak_callback(
    request: Request,
    state: str = Query(...),
    code: str | None = Query(None),
    validator: TokenValidator = Depends(get_token_validator),
    store: OAuthStore = Depends(get_oauth_store),
    keycloak: DownstreamKeycloak = Depends(get_downstream_keycloak),
):
    """The user signed in at Keycloak for the tool. Now the tool gets its code."""
    entry = await store.take_pending("keycloak", state)
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Sign-in expired; please restart from your tool",
        )

    def send(**params: str) -> RedirectResponse:
        return RedirectResponse(_back_to_tool(entry, **params), status_code=status.HTTP_302_FOUND)

    if not code:
        return send(error="access_denied")
    try:
        tokens = await keycloak.exchange_code(code, _keycloak_callback(request))
        context = await run_in_threadpool(validator.validate, tokens["access_token"])
    except SessionEnded:
        return send(error="access_denied")
    except (KeycloakUnavailable, HTTPException):
        return send(error="temporarily_unavailable")
    if context.subject != entry["user_id"]:
        await keycloak.revoke(tokens["refresh_token"])
        return send(error="access_denied")

    auth_code = await store.put_pending(
        "code",
        {
            **entry,
            "roles": context.roles,
            "downstream": {
                key: tokens.get(key) for key in ("access_token", "refresh_token", "expires_in")
            },
        },
        ttl=_CODE_TTL_SECONDS,
    )
    return send(code=auth_code)


def _token_error(error: str, description: str, code: int = 400) -> JSONResponse:
    return JSONResponse(
        {"error": error, "error_description": description},
        status_code=code,
        headers={"Cache-Control": "no-store"},
    )


def _token_response(pair: TokenPair) -> JSONResponse:
    return JSONResponse(
        {
            "access_token": pair.access_token,
            "refresh_token": pair.refresh_token,
            "token_type": "Bearer",
            "expires_in": pair.expires_in,
            "scope": pair.scope,
        },
        headers={"Cache-Control": "no-store"},
    )


@router.post("/oauth/token")
async def oauth_token(
    request: Request,
    validator: TokenValidator = Depends(get_token_validator),
    store: OAuthStore = Depends(get_oauth_store),
    keycloak: DownstreamKeycloak = Depends(get_downstream_keycloak),
):
    await enforce_rate_limit(request, name="oauth-token", limit=300, strict=True)

    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        payload = await request.json()
    else:
        raw = (await request.body()).decode("utf-8")
        parsed = parse_qs(raw, keep_blank_values=True)
        payload = {k: v[0] for k, v in parsed.items() if v}

    grant_type = str(payload.get("grant_type") or "")
    client_id = str(payload.get("client_id") or "")

    connection = None
    if grant_type == "refresh_token":
        connection = await store.grant_id_for(str(payload.get("refresh_token") or ""))
    await enforce_limit(
        f"identity:oauth-token:{client_id[:200]}:{connection or limit_ip(request)}", limit=30
    )

    if grant_type == "authorization_code":
        code = str(payload.get("code") or "")
        redirect_uri = payload.get("redirect_uri")
        verifier = str(payload.get("code_verifier") or "")
        if not (code and redirect_uri and client_id and verifier):
            return _token_error("invalid_request", "Missing authorization_code parameters")
        entry = await store.take_pending("code", code)
        if (
            not entry
            or entry["client_id"] != client_id
            or entry["redirect_uri"] != redirect_uri
            or not _verify_pkce_s256(verifier, entry["code_challenge"])
        ):
            return _token_error("invalid_grant", "Invalid authorization code or PKCE verifier")
        grant = await store.create_grant(
            user_id=entry["user_id"],
            client_id=client_id,
            email=entry["email"],
            roles=entry["roles"],
            scope=entry["scope"],
            audience=entry["resource"],
            downstream=entry["downstream"],
        )
        return _token_response(await store.issue_tokens(grant))

    if grant_type == "refresh_token":
        refresh_token = str(payload.get("refresh_token") or "")
        if not (refresh_token and client_id):
            return _token_error("invalid_request", "refresh_token and client_id are required")

        renew = renew_with(keycloak, validator, run_in_threadpool)
        try:
            pair = await store.rotate_refresh(refresh_token, client_id, renew)
        except KeycloakUnavailable:
            return _token_error("temporarily_unavailable", "Try again shortly", 503)
        if not pair:
            return _token_error("invalid_grant", "Refresh token is no longer valid")
        return _token_response(pair)

    return _token_error("unsupported_grant_type", "Unsupported grant_type")


@router.get("/users/me/oauth-clients")
async def list_user_oauth_clients(
    context: AuthContext = Depends(require_auth_context()),
    store: OAuthStore = Depends(get_oauth_store),
) -> dict[str, Any]:
    records = [await store.get_client(cid) for cid in await store.list_client_ids(context.subject)]
    return {"clients": [r for r in records if r]}


@router.delete("/users/me/oauth-clients/{client_id:path}")
async def revoke_user_oauth_client(
    client_id: str,
    context: AuthContext = Depends(require_auth_context()),
    store: OAuthStore = Depends(get_oauth_store),
    keycloak: DownstreamKeycloak = Depends(get_downstream_keycloak),
) -> dict[str, Any]:
    for refresh_token in await store.revoke(user_id=context.subject, client_id=client_id):
        await keycloak.revoke(refresh_token)
    return {"revoked": True, "client_id": client_id}
