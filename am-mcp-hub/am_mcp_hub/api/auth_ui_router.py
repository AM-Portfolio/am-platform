"""Browser OIDC / Asrax Login endpoints (`/auth/login`, `/auth/callback`, `/auth/logout`)."""

from __future__ import annotations

import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from am_mcp_hub.core.config import get_settings, identity_api_base
from am_mcp_hub.services.hub_session import (
    OAUTH_STATE_COOKIE,
    SESSION_COOKIE,
    sign_payload,
    verify_payload,
)

router = APIRouter(prefix="/auth", tags=["ui"])


def _public_base(request: Request) -> str:
    settings = get_settings()
    return (settings.public_base_url or str(request.base_url)).rstrip("/")


def _auth_ui_base() -> str:
    id_url = (get_settings().identity_url or "").strip().rstrip("/")
    return id_url[: -len("/identity")] if id_url.endswith("/identity") else id_url


def _safe_next(next_path: str | None) -> str:
    if not next_path or not next_path.startswith("/") or next_path.startswith("//"):
        return "/admin/"
    return next_path


@router.get("/login")
async def auth_login(request: Request, next: str = Query(default="/admin/")):
    base = _public_base(request)
    target_next = _safe_next(next)
    nonce = secrets.token_urlsafe(16)
    callback_url = f"{base}/auth/callback?{urlencode({'state': nonce})}"
    login_url = f"{_auth_ui_base()}/login?{urlencode({'redirect': callback_url})}"

    resp = RedirectResponse(url=login_url, status_code=302)
    resp.set_cookie(
        key=OAUTH_STATE_COOKIE,
        value=sign_payload({"state": nonce, "next": target_next}, ttl_seconds=300),
        httponly=True,
        secure=base.startswith("https://"),
        samesite="lax",
        path="/auth",
        max_age=300,
    )
    return resp


@router.get("/callback")
async def auth_callback(
    request: Request,
    state: str = Query(default=""),
    handoff: str = Query(default=""),
    code: str = Query(default=""),
):
    state_data = verify_payload(request.cookies.get(OAUTH_STATE_COOKIE))
    handoff_code = (handoff or code).strip()
    if not state_data or not state or state_data.get("state") != state or not handoff_code:
        raise HTTPException(status_code=400, detail="Invalid or expired login state")

    id_base = identity_api_base(get_settings())
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.post(
                f"{id_base}/auth/handoff/exchange",
                json={"code": handoff_code},
                headers={"User-Agent": "am-mcp-hub/0.1"},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Identity service unavailable") from exc

    if res.status_code != 200:
        raise HTTPException(status_code=401, detail="Asrax login exchange failed")

    tokens = res.json()
    access_token = str(tokens.get("access_token") or "").strip()
    if not access_token:
        raise HTTPException(status_code=401, detail="Identity returned no access_token")

    ttl = min(int(tokens.get("expires_in") or 3600), 86400)
    base = _public_base(request)
    resp = RedirectResponse(url=_safe_next(state_data.get("next")), status_code=302)
    resp.delete_cookie(key=OAUTH_STATE_COOKIE, path="/auth")
    resp.set_cookie(
        key=SESSION_COOKIE,
        value=sign_payload({"access_token": access_token}, ttl_seconds=ttl),
        httponly=True,
        secure=base.startswith("https://"),
        samesite="lax",
        path="/",
        max_age=ttl,
    )
    return resp


@router.get("/logout")
async def auth_logout():
    resp = RedirectResponse(url="/", status_code=302)
    resp.delete_cookie(key=SESSION_COOKIE, path="/")
    resp.delete_cookie(key=OAUTH_STATE_COOKIE, path="/auth")
    return resp
