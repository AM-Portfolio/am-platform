"""User-managed long-lived personal MCP tokens (`amt_*`) for IDE and VPS agents."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from am_identity.api.auth_deps import require_user_context
from am_identity.api.oauth_router import _TIER_SCOPES, _resolve_resource
from am_identity.email.rate_limit import enforce_rate_limit
from am_identity.services.downstream import (
    DownstreamKeycloak,
    KeycloakUnavailable,
    get_downstream_keycloak,
)
from am_identity.services.oauth_store import OAuthStore, get_oauth_store
from am_platform_security import AuthContext

router = APIRouter(prefix="/users/me", tags=["mcp-tokens"])

MAX_ACTIVE_TOKENS = 20


class CreateMcpTokenRequest(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    resource: str | None = Field(default=None, max_length=2048)
    access_tier: Literal["read", "create_read", "full"] = "full"
    ttl_days: int = Field(default=90, ge=1, le=365)


@router.post("/mcp-tokens", status_code=status.HTTP_201_CREATED)
async def create_mcp_token(
    body: CreateMcpTokenRequest,
    request: Request,
    context: AuthContext = Depends(require_user_context()),
    store: OAuthStore = Depends(get_oauth_store),
    keycloak: DownstreamKeycloak = Depends(get_downstream_keycloak),
) -> dict[str, Any]:
    await enforce_rate_limit(
        request, name="mcp-token-create", limit=10, key_suffix=context.subject, strict=True
    )
    existing = await store.list_pats(context.subject)
    if sum(t["status"] == "active" for t in existing) >= MAX_ACTIVE_TOKENS:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"You already have {MAX_ACTIVE_TOKENS} active tokens. Revoke one first.",
        )
    target = _resolve_resource(body.resource)
    scope = _TIER_SCOPES[body.access_tier]
    try:
        downstream = await keycloak.issue_for_user(context.subject)
    except KeycloakUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Sign-in provider is temporarily unavailable",
        ) from exc

    email = str(context.claims.get("email") or downstream.get("email") or "")
    roles = list(context.roles or downstream.get("roles") or [])
    summary, token = await store.create_pat(
        user_id=context.subject,
        email=email,
        roles=roles,
        scope=scope,
        audience=target,
        label=body.label.strip(),
        ttl_days=body.ttl_days,
        downstream=downstream,
    )
    return {**summary, "token": token}


@router.get("/mcp-tokens")
async def list_mcp_tokens(
    context: AuthContext = Depends(require_user_context()),
    store: OAuthStore = Depends(get_oauth_store),
) -> list[dict[str, Any]]:
    return await store.list_pats(context.subject)


@router.delete("/mcp-tokens/{token_id}")
async def revoke_mcp_token(
    token_id: str,
    context: AuthContext = Depends(require_user_context()),
    store: OAuthStore = Depends(get_oauth_store),
    keycloak: DownstreamKeycloak = Depends(get_downstream_keycloak),
) -> dict[str, Any]:
    return await revoke_token_of(context.subject, token_id, store, keycloak)


async def revoke_token_of(
    user_id: str, token_id: str, store: OAuthStore, keycloak: DownstreamKeycloak
) -> dict[str, Any]:
    """Revoke one user's token and end its Keycloak session."""
    refresh_tok = await store.revoke_pat(user_id, token_id)
    if refresh_tok is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="MCP token not found")
    try:
        await keycloak.revoke(refresh_tok)
    except KeycloakUnavailable:
        pass
    return {"revoked": True, "token_id": token_id}
