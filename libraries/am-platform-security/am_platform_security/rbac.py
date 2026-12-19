"""Shared Keycloak role constants and per-env (dev/preprod/prod) RBAC policy."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from am_platform_security.openfga_client import (
    _clean_roles,
    get_authorizer,
)

ENVS: tuple[str, ...] = ("dev", "preprod", "prod")
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

ROLE_AM_ADMIN = "am-admin"
ROLE_AM_OPS = "am-ops"
ROLE_AM_VIEWER = "am-viewer"
ROLE_AM_USER = "am-user"
ROLE_SERVICE = "service"

ROLE_JARVIS_VIEWER = "jarvis-viewer"
ROLE_JARVIS_OPERATOR = "jarvis-operator"
ROLE_JARVIS_APPROVER = "jarvis-approver"
ROLE_JARVIS_ADMIN = "jarvis-admin"
ROLE_JARVIS_PROD_APPROVER = "jarvis-prod-approver"

ROLE_ALIASES: dict[str, str] = {
    "platform_admin": ROLE_AM_ADMIN,
    "admin": ROLE_AM_ADMIN,
    "super_admin": ROLE_AM_ADMIN,
    "operator": ROLE_AM_OPS,
    "viewer": ROLE_AM_VIEWER,
    "mkt_pro": "marketing",
    "qa_operator": "access-qa-portal",
}


@dataclass(frozen=True, slots=True)
class AuthDecision:
    allowed: bool
    reason: str
    env: str
    roles: tuple[str, ...]
    is_write: bool


def normalize_env(env: str | None, *, default: str = "dev") -> str:
    candidate = str(env or "").strip().lower()
    if candidate in ENVS:
        return candidate
    return default if default in ENVS else "dev"


def canonicalize_roles(roles: Iterable[str]) -> tuple[str, ...]:
    """Map role aliases and strip Keycloak built-in roles without injecting defaults."""
    return _clean_roles(roles)


def is_env_action_allowed(
    env: str,
    roles: Iterable[str],
    resource: str,
    *,
    is_write: bool = False,
    principal: str = "unknown",
) -> bool:
    """Delegate per-env (dev/preprod/prod) RBAC check to OpenFGA or YamlPolicyEngine."""
    norm_env = normalize_env(env)
    return get_authorizer().check(
        principal=principal,
        roles=roles,
        env=norm_env,
        resource=resource,
        is_write=is_write,
    )


def authorize_request(
    env: str,
    roles: Iterable[str],
    resource: str,
    *,
    method: str = "GET",
    is_write: bool | None = None,
) -> AuthDecision:
    """Framework-agnostic RBAC decision for API gateways (am-gateways) and MCP Hub."""
    norm_env = normalize_env(env)
    norm_roles = canonicalize_roles(roles)
    write_flag = (method.strip().upper() in _WRITE_METHODS) if is_write is None else bool(is_write)
    allowed = is_env_action_allowed(norm_env, norm_roles, resource, is_write=write_flag)
    if allowed:
        reason = "ok"
    elif not norm_roles:
        reason = "no_roles"
    elif set(norm_roles) == {ROLE_AM_USER}:
        reason = "live_user_restricted_to_prod_finance"
    elif write_flag:
        reason = f"write_denied_in_{norm_env}"
    else:
        reason = "forbidden"
    return AuthDecision(
        allowed=allowed,
        reason=reason,
        env=norm_env,
        roles=norm_roles,
        is_write=write_flag,
    )
