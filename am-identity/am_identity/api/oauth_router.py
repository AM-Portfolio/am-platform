from __future__ import annotations

import base64
import hashlib
import ipaddress
import os
import secrets
import socket
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
import httpx
from pydantic import BaseModel, Field

from am_identity.deps import get_identity_provider
from am_identity.email.rate_limit import enforce_rate_limit
from am_identity.providers.interface import IIdentityProvider
from am_platform_security import AuthContext, require_auth_context

router = APIRouter(tags=["oauth"])

_CODE_TTL_SECONDS = 300
_CLIENTS: dict[str, dict[str, Any]] = {}
_AUTH_CODES: dict[str, dict[str, Any]] = {}
_CONSENT_SESSIONS: dict[str, dict[str, Any]] = {}
_USER_GRANTS: dict[str, set[str]] = {}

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


def _prune_expired_codes() -> None:
    now = time.time()
    expired = [k for k, v in _AUTH_CODES.items() if v["expires_at"] <= now]
    for k in expired:
        _AUTH_CODES.pop(k, None)


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/openid-configuration")
async def oauth_authorization_server_metadata(request: Request) -> dict[str, Any]:
    base = _public_identity_base(request)
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "scopes_supported": ["openid", "profile", "mcp:read", "mcp:tools"],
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
) -> dict[str, Any]:
    enforce_rate_limit(request, name="oauth-register", limit=10)
    for uri in payload.redirect_uris:
        if not (uri.startswith("https://") or uri.startswith("http://")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="redirect_uris must use http or https",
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
    _CLIENTS[client_id] = record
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


async def _resolve_client(client_id: str) -> dict[str, Any] | None:
    if client_id in _CLIENTS:
        return _CLIENTS[client_id]
    if client_id.startswith("https://"):
        if not _is_safe_cimd_url(client_id):
            return None
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(client_id)
                if resp.status_code == 200 and len(resp.content) <= 65536:
                    doc = resp.json()
                    if isinstance(doc, dict) and isinstance(
                        doc.get("redirect_uris"), list
                    ):
                        _CLIENTS[client_id] = {
                            "client_id": client_id,
                            "client_name": str(doc.get("client_name") or client_id),
                            "redirect_uris": [
                                str(u) for u in doc["redirect_uris"]
                            ],
                        }
                        return _CLIENTS[client_id]
        except Exception:
            return None
    return None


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
):
    client = await _resolve_client(client_id)
    if not client or redirect_uri not in client["redirect_uris"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid client_id or redirect_uri",
        )
    if response_type != "code" or code_challenge_method != "S256" or not code_challenge:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PKCE S256 authorization_code flow required",
        )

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

    _prune_expired_codes()
    consent_token = secrets.token_urlsafe(24)
    _CONSENT_SESSIONS[consent_token] = {
        "client_id": client_id,
        "client_name": client.get("client_name") or client_id,
        "redirect_uri": redirect_uri,
        "code_challenge": code_challenge,
        "state": state,
        "resource": resource or "",
        "tokens": tokens,
        "expires_at": time.time() + _CODE_TTL_SECONDS,
    }
    consent_url = f"{_auth_ui_base()}/oauth/consent?{urlencode({'consent_token': consent_token})}"
    return RedirectResponse(url=consent_url, status_code=status.HTTP_302_FOUND)


@router.get("/oauth/consent/{consent_token}")
async def get_oauth_consent_session(consent_token: str) -> dict[str, Any]:
    entry = _CONSENT_SESSIONS.get(consent_token)
    if not entry or entry["expires_at"] <= time.time():
        _CONSENT_SESSIONS.pop(consent_token, None)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Consent session not found or expired",
        )
    tokens = entry["tokens"]
    return {
        "client_id": entry["client_id"],
        "client_name": entry["client_name"],
        "resource": entry["resource"] or "Asrax MCP Gateway",
        "user_email": str(tokens.get("email") or tokens.get("user_id") or ""),
    }


@router.post("/oauth/authorize/consent")
async def oauth_authorize_consent(
    payload: OAuthConsentDecisionRequest,
) -> dict[str, str]:
    entry = _CONSENT_SESSIONS.pop(payload.consent_token, None)
    if not entry or entry["expires_at"] <= time.time():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Consent session expired; please restart authorization",
        )

    redirect_uri = entry["redirect_uri"]
    state = entry["state"]
    sep = "&" if "?" in redirect_uri else "?"

    if payload.decision != "allow":
        err_params = {"error": "access_denied"}
        if state:
            err_params["state"] = state
        return {"redirect_url": f"{redirect_uri}{sep}{urlencode(err_params)}"}

    granted_scope = _TIER_SCOPES.get(payload.access_tier, _TIER_SCOPES["read"])
    _prune_expired_codes()
    auth_code = secrets.token_urlsafe(32)
    _AUTH_CODES[auth_code] = {
        "client_id": entry["client_id"],
        "redirect_uri": redirect_uri,
        "code_challenge": entry["code_challenge"],
        "scope": granted_scope,
        "tokens": entry["tokens"],
        "expires_at": time.time() + _CODE_TTL_SECONDS,
    }

    tokens = entry["tokens"]
    subject = str(tokens.get("user_id") or tokens.get("sub") or "")
    if subject:
        _USER_GRANTS.setdefault(subject, set()).add(entry["client_id"])

    callback_params = {"code": auth_code}
    if state:
        callback_params["state"] = state
    return {"redirect_url": f"{redirect_uri}{sep}{urlencode(callback_params)}"}


@router.post("/oauth/token")
async def oauth_token(
    request: Request,
    provider: IIdentityProvider = Depends(get_identity_provider),
) -> dict[str, Any]:
    enforce_rate_limit(request, name="oauth-token", limit=30)
    _prune_expired_codes()

    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        payload = await request.json()
    else:
        raw = (await request.body()).decode("utf-8")
        parsed = parse_qs(raw, keep_blank_values=True)
        payload = {k: v[0] for k, v in parsed.items() if v}

    grant_type = str(payload.get("grant_type") or "")
    code = payload.get("code")
    redirect_uri = payload.get("redirect_uri")
    client_id = payload.get("client_id")
    code_verifier = payload.get("code_verifier")
    refresh_token = payload.get("refresh_token")

    if grant_type == "authorization_code":
        if not code or not redirect_uri or not client_id or not code_verifier:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing authorization_code parameters",
            )
        entry = _AUTH_CODES.pop(code, None)
        if (
            not entry
            or entry["client_id"] != client_id
            or entry["redirect_uri"] != redirect_uri
            or not _verify_pkce_s256(code_verifier, entry["code_challenge"])
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid authorization code or PKCE verifier",
            )
        tokens = entry["tokens"]
        return {
            "access_token": tokens.get("access_token"),
            "refresh_token": tokens.get("refresh_token"),
            "token_type": "Bearer",
            "expires_in": tokens.get("expires_in", 3600),
            "scope": entry["scope"],
        }

    if grant_type == "refresh_token":
        if not refresh_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing refresh_token",
            )
        refreshed = await provider.refresh_token(refresh_token)
        refreshed_data = (
            refreshed.model_dump()
            if hasattr(refreshed, "model_dump")
            else dict(refreshed)
        )
        return {
            "access_token": refreshed_data.get("access_token"),
            "refresh_token": refreshed_data.get("refresh_token", refresh_token),
            "token_type": "Bearer",
            "expires_in": refreshed_data.get("expires_in", 3600),
        }

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported grant_type",
    )


@router.get("/users/me/oauth-clients")
async def list_user_oauth_clients(
    context: AuthContext = Depends(require_auth_context()),
) -> dict[str, Any]:
    ids = _USER_GRANTS.get(context.subject, set())
    return {
        "clients": [_CLIENTS[cid] for cid in ids if cid in _CLIENTS],
    }


@router.delete("/users/me/oauth-clients/{client_id}")
async def revoke_user_oauth_client(
    client_id: str,
    context: AuthContext = Depends(require_auth_context()),
) -> dict[str, Any]:
    ids = _USER_GRANTS.get(context.subject)
    if ids:
        ids.discard(client_id)
    return {"revoked": True, "client_id": client_id}
