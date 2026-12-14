"""Internal: the MCP hub checks a tool token here. Tools never see the downstream token."""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from am_identity.services.downstream import (
    DownstreamKeycloak,
    KeycloakUnavailable,
    get_downstream_keycloak,
    renew_with,
)
from am_identity.services.oauth_store import OAuthStore, get_oauth_store
from am_platform_security import (
    AuthContext,
    TokenValidator,
    get_token_validator,
    require_service_account,
)

router = APIRouter(prefix="/internal", tags=["internal"])

_HUB_ONLY = require_service_account(allowed_client_ids={"am-mcp-hub"})
_INACTIVE: dict[str, Any] = {"active": False}


class VerifyRequest(BaseModel):
    token: str = Field(min_length=1, max_length=512)
    resource: str = Field(default="", max_length=2048)


@router.post("/mcp-tokens/verify")
async def verify_mcp_token(
    payload: VerifyRequest,
    _: AuthContext = Depends(_HUB_ONLY),
    store: OAuthStore = Depends(get_oauth_store),
    keycloak: DownstreamKeycloak = Depends(get_downstream_keycloak),
    validator: TokenValidator = Depends(get_token_validator),
) -> dict[str, Any]:
    grant = await store.find_grant_by_access(payload.token)
    if not grant or (grant.audience and grant.audience != payload.resource.rstrip("/")):
        return _INACTIVE

    try:
        # Refresh only when under a minute remains.
        grant = await store.renew_downstream(
            grant.id, renew_with(keycloak, validator, run_in_threadpool), min_remaining=60
        )
    except KeycloakUnavailable:
        grant = await store.find_grant_by_access(payload.token)
        if not grant or grant.downstream_expires_at <= time.time():
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, detail="Sign-in check is unavailable"
            )
    if not grant:
        return _INACTIVE

    return {
        "active": True,
        "sub": grant.user_id,
        "email": grant.email,
        "roles": json.loads(grant.roles),
        "scope": grant.scope,
        "downstream_token": store.box.open(grant.downstream_access)["token"],
        "expires_in": max(0, int(grant.downstream_expires_at - time.time())),
    }
