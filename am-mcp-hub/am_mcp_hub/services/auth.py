from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Collection

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import httpx

from am_mcp_hub.core.config import get_settings
from am_mcp_hub.core.database import get_db_session
from am_mcp_hub.models.db import Organization, User
from am_mcp_hub.services import mcp_tokens, rate_limit
from am_mcp_hub.services.hub_session import session_token_from_request
from am_mcp_hub.services.role_catalog import (
    ROLE_AM_ADMIN,
    ROLE_AM_VIEWER,
    is_am_admin,
    normalize_roles,
)

# Legacy names kept for imports; prefer am-admin / am-viewer via role_catalog.
ROLE_PLATFORM_ADMIN = ROLE_AM_ADMIN
ROLE_VIEWER = ROLE_AM_VIEWER
ENVS = ("dev", "preprod", "prod")
USER_LIMIT = 120  # MCP calls a minute for one signed-in user
BAD_CALL_LIMIT = 300  # calls a minute without a valid token from one address
ALL_SCOPES = ("mcp:read", "mcp:create", "mcp:tools")


def env_writer_role(env: str) -> str:
    return f"env_writer:{env}"


@dataclass(frozen=True, slots=True)
class AuthContext:
    subject: str
    org_slug: str
    email: str | None = None
    token: str | None = None
    roles: tuple[str, ...] = ()
    scopes: tuple[str, ...] = ()


def parse_role_map(raw: str) -> dict[str, list[str]]:
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, list[str]] = {}
    for key, val in data.items():
        if isinstance(val, str):
            roles = [val]
        elif isinstance(val, list):
            roles = [str(x) for x in val]
        else:
            continue
        out[str(key).strip().lower()] = roles
    return out


def resolve_roles(
    *,
    subject: str,
    email: str | None,
    is_admin_token: bool = False,
    is_bypass: bool = False,
    role_map_raw: str = "",
) -> tuple[str, ...]:
    if is_admin_token or is_bypass:
        return normalize_roles((ROLE_AM_ADMIN,))
    role_map = parse_role_map(role_map_raw)
    found: list[str] = []
    if email:
        found = list(role_map.get(email.strip().lower()) or [])
    if not found:
        found = list(role_map.get(subject.strip().lower()) or [])
    if not found:
        return normalize_roles((ROLE_AM_VIEWER,))
    return normalize_roles(found)


def is_platform_admin(ctx: AuthContext) -> bool:
    return is_am_admin(ctx.roles)


def can_write_env(ctx: AuthContext, env: str) -> bool:
    if is_platform_admin(ctx):
        return True
    return env_writer_role(env) in ctx.roles


def can_write_catalog(ctx: AuthContext) -> bool:
    return is_platform_admin(ctx)


async def _ensure_user(session: AsyncSession, ctx: AuthContext) -> User:
    settings = get_settings()
    org = (
        await session.execute(select(Organization).where(Organization.slug == ctx.org_slug))
    ).scalar_one_or_none()
    if org is None:
        org = Organization(slug=ctx.org_slug, name=ctx.org_slug)
        session.add(org)
        await session.flush()
    user = (
        await session.execute(
            select(User).where(User.org_id == org.id, User.subject == ctx.subject)
        )
    ).scalar_one_or_none()
    if user is None:
        user = User(org_id=org.id, subject=ctx.subject, email=ctx.email)
        session.add(user)
        await session.flush()
    return user


def _bearer_token(request: Request) -> str:
    auth = request.headers.get("Authorization") or ""
    # Inspector often sends bare "Bearer" with no token; treat as unauthenticated.
    if auth.lower().startswith("bearer"):
        return auth[6:].lstrip(" :").strip()
    return ""


async def resolve_auth(request: Request, session: AsyncSession) -> AuthContext:
    settings = get_settings()
    token = _bearer_token(request) or session_token_from_request(request)

    # AI-tool tokens never reach the REST API, whatever the user's roles.
    if token.startswith(mcp_tokens.PREFIX):
        raise HTTPException(
            status_code=403, detail="AI tool tokens work on the MCP endpoint only"
        )

    if settings.hub_dev_bypass_auth and not token:
        roles = resolve_roles(
            subject="dev-user",
            email=None,
            is_bypass=True,
            role_map_raw=settings.hub_role_map,
        )
        ctx = AuthContext(
            subject="dev-user",
            org_slug=settings.default_org_slug,
            email=None,
            roles=roles,
            scopes=ALL_SCOPES,
        )
        await _ensure_user(session, ctx)
        await session.commit()
        return ctx

    if settings.hub_admin_token and token == settings.hub_admin_token:
        roles = resolve_roles(
            subject="admin",
            email=None,
            is_admin_token=True,
            role_map_raw=settings.hub_role_map,
        )
        ctx = AuthContext(
            subject="admin",
            org_slug=settings.default_org_slug,
            email=None,
            token=token,
            roles=roles,
            scopes=ALL_SCOPES,
        )
        await _ensure_user(session, ctx)
        await session.commit()
        return ctx

    if not token:
        base = (settings.public_base_url or str(request.base_url)).rstrip("/")
        raise HTTPException(
            status_code=401,
            detail="Bearer token required",
            headers={
                "WWW-Authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource"'
            },
        )

    # Validate token against am-identity /users/me (fallback /auth/me). Fail closed on errors.
    subject = ""
    email = None
    identity_roles: list[str] = []
    scopes: tuple[str, ...] = ("mcp:read", "mcp:tools")
    base = (settings.public_base_url or str(request.base_url)).rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            from am_mcp_hub.core.config import identity_api_base

            id_base = identity_api_base(settings)
            resp = await client.get(
                f"{id_base}/users/me",
                headers={"Authorization": f"Bearer {token}", "User-Agent": "am-mcp-hub/0.1"},
            )
            if resp.status_code == 404:
                resp = await client.get(
                    f"{id_base}/auth/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
            if resp.status_code != 200:
                raise HTTPException(
                    status_code=401,
                    detail="Invalid or expired Bearer token",
                    headers={
                        "WWW-Authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource"'
                    },
                )
            data = resp.json()
            subject = str(data.get("sub") or data.get("id") or "").strip()
            if not subject:
                raise HTTPException(
                    status_code=401,
                    detail="Token missing subject",
                    headers={
                        "WWW-Authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource"'
                    },
                )
            email = data.get("email")
            raw_roles = data.get("roles")
            if isinstance(raw_roles, list):
                identity_roles = [str(r).strip().lower() for r in raw_roles if str(r).strip()]
            raw_scope = data.get("scope")
            if isinstance(raw_scope, str) and raw_scope.strip():
                scopes = tuple(raw_scope.split())
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503,
            detail="Identity service unavailable",
        ) from exc

    email_s = email if isinstance(email, str) else None
    mapped_roles = resolve_roles(
        subject=subject,
        email=email_s,
        role_map_raw=settings.hub_role_map,
    )
    merged_roles = normalize_roles([*mapped_roles, *identity_roles])
    ctx = AuthContext(
        subject=subject,
        org_slug=settings.default_org_slug,
        email=email_s,
        token=token,
        roles=merged_roles,
        scopes=scopes,
    )
    await _ensure_user(session, ctx)
    await session.commit()
    return ctx


async def require_auth(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> AuthContext:
    return await resolve_auth(request, session)


async def require_mcp_auth(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> AuthContext:
    """For the MCP endpoint: AI-tool tokens and everything `require_auth` accepts, rate limited.

    Signed-in calls are limited per user, because AI vendors call from shared addresses.
    The address limit counts failed calls only, so junk can never lock out a valid caller.
    """
    token = _bearer_token(request)
    limiter = rate_limit.get_limiter()
    bad_calls = f"hub:noauth:{rate_limit.client_ip(request)}"
    try:
        ctx = await _mcp_context(request, session, token)
    except HTTPException as exc:
        if exc.status_code == 401:
            _refuse_if(await limiter.check(bad_calls, BAD_CALL_LIMIT))
        raise
    _refuse_if(await limiter.check(f"hub:user:{ctx.subject}", USER_LIMIT))
    return ctx


def _refuse_if(wait: int | None) -> None:
    if wait:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(wait)},
        )


async def _mcp_context(request: Request, session: AsyncSession, token: str) -> AuthContext:
    if not token.startswith(mcp_tokens.PREFIX):
        return await resolve_auth(request, session)

    settings = get_settings()
    base = (settings.public_base_url or str(request.base_url)).rstrip("/")
    try:
        verified = await mcp_tokens.verify_mcp_token(token, f"{base}/mcp")
    except mcp_tokens.McpCheckUnavailable as exc:
        raise HTTPException(status_code=503, detail="Identity service unavailable") from exc
    if verified is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired Bearer token",
            headers={
                "WWW-Authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource"'
            },
        )
    role_map = parse_role_map(settings.hub_role_map)
    has_explicit_map = bool(
        (verified.email and verified.email.strip().lower() in role_map)
        or verified.subject.strip().lower() in role_map
    )
    mapped = (
        resolve_roles(
            subject=verified.subject, email=verified.email, role_map_raw=settings.hub_role_map
        )
        if has_explicit_map or not verified.roles
        else ()
    )
    ctx = AuthContext(
        subject=verified.subject,
        org_slug=settings.default_org_slug,
        email=verified.email,
        token=verified.downstream_token,  # what upstream services receive
        roles=normalize_roles([*mapped, *verified.roles]),
        scopes=verified.scopes,
    )
    await _ensure_user(session, ctx)
    await session.commit()
    return ctx


def require_roles(*needed: str):
    """FastAPI dependency factory: require any of the given roles (or platform_admin)."""

    needed_set = set(needed)

    async def _dep(ctx: AuthContext = Depends(require_auth)) -> AuthContext:
        if is_platform_admin(ctx):
            return ctx
        if needed_set & set(ctx.roles):
            return ctx
        raise HTTPException(
            status_code=403,
            detail=f"requires one of roles: {sorted(needed_set)}",
        )

    return _dep


async def require_platform_admin(ctx: AuthContext = Depends(require_auth)) -> AuthContext:
    if not is_platform_admin(ctx):
        raise HTTPException(status_code=403, detail="requires platform_admin")
    return ctx


def is_env_writer(ctx: AuthContext) -> bool:
    return any(env_writer_role(env) in ctx.roles for env in ENVS)


async def require_console(request: Request, ctx: AuthContext = Depends(require_auth)) -> AuthContext:
    """Guard the asrax console API: platform_admin only, plus env writers on the env matrix."""
    if is_platform_admin(ctx):
        return ctx
    if request.url.path.endswith("/mcp-env-access") and is_env_writer(ctx):
        return ctx
    raise HTTPException(status_code=403, detail="requires platform_admin")


async def require_google_access(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Guard the Google Workspace proxy. Local dev bypass keeps working without a hub token."""
    if get_settings().hub_dev_bypass_auth:
        return
    ctx = await require_auth(request, session)
    if not (is_platform_admin(ctx) or "admin" in ctx.roles):
        raise HTTPException(status_code=403, detail="requires admin or platform_admin")


def require_env_write(env: str):
    async def _dep(ctx: AuthContext = Depends(require_auth)) -> AuthContext:
        want = (env or "").strip().lower()
        if want not in ENVS:
            raise HTTPException(status_code=400, detail=f"invalid env: {env!r}")
        if not can_write_env(ctx, want):
            raise HTTPException(
                status_code=403,
                detail=f"requires platform_admin or {env_writer_role(want)}",
            )
        return ctx

    return _dep


def assert_can_write_catalog(ctx: AuthContext) -> None:
    if not can_write_catalog(ctx):
        raise HTTPException(status_code=403, detail="requires platform_admin")


def assert_can_write_env(ctx: AuthContext, env: str) -> None:
    want = (env or "").strip().lower()
    if want not in ENVS:
        raise HTTPException(status_code=400, detail=f"invalid env: {env!r}")
    if not can_write_env(ctx, want):
        raise HTTPException(
            status_code=403,
            detail=f"requires platform_admin or {env_writer_role(want)}",
        )


def assert_roles(ctx: AuthContext, roles: Collection[str]) -> None:
    if is_platform_admin(ctx):
        return
    if set(roles) & set(ctx.roles):
        return
    raise HTTPException(status_code=403, detail=f"requires one of roles: {sorted(roles)}")
