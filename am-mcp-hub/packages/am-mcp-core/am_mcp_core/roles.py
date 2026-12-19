"""Shared Keycloak role constants and per-env read/write policy."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from am_mcp_core.envs import normalize_env

_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True, slots=True)
class AuthDecision:
    allowed: bool
    reason: str
    env: str
    roles: tuple[str, ...]
    is_write: bool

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

_DEV_RW_ROLES = frozenset(
    {
        "team-apps",
        "team-platform",
        "team-data",
        "marketing",
        "access-qa-portal",
        "access-bytebase-dba",
        "access-minio-write",
        "access-release",
        "access-grafana-editor",
        "access-grafana-admin",
        "access-asrax-studio",
        ROLE_JARVIS_OPERATOR,
        ROLE_JARVIS_APPROVER,
        ROLE_JARVIS_ADMIN,
    }
)


def canonicalize_roles(roles: Iterable[str]) -> tuple[str, ...]:
    """Map role aliases to canonical Keycloak role names without injecting defaults."""
    out: list[str] = []
    for raw in roles:
        name = str(raw or "").strip().lower()
        if not name or name in ("offline_access", "uma_authorization") or name.startswith("default-roles-"):
            continue
        canonical = ROLE_ALIASES.get(name, name)
        if canonical not in out:
            out.append(canonical)
    return tuple(out)


def is_env_action_allowed(
    env: str,
    roles: Iterable[str],
    plugin: str,
    *,
    is_write: bool = False,
) -> bool:
    """Enforce per-env (dev/preprod/prod) read/write policy across roles and plugins."""
    norm_env = normalize_env(env)
    norm_roles = set(canonicalize_roles(roles))
    if not norm_roles:
        return False
    if ROLE_AM_ADMIN in norm_roles:
        return True

    # Live users (am-user) are strictly isolated to prod finance (am-fin-agent) only.
    if norm_roles == {ROLE_AM_USER}:
        return norm_env == "prod" and plugin == "finance"

    if ROLE_AM_USER in norm_roles and plugin == "finance" and norm_env == "prod" and len(norm_roles) == 1:
        return True

    # Non-admin roles: enforce environment write gates.
    if not is_write:
        if ROLE_AM_USER in norm_roles and len(norm_roles) > 1:
            # Staff accounts that also carry am-user follow their staff roles, except dev/preprod am-user-only.
            pass
        return True

    if norm_env == "dev":
        if ROLE_AM_OPS in norm_roles and plugin != "identity":
            return True
        return bool(norm_roles & _DEV_RW_ROLES)

    if norm_env == "preprod":
        if ROLE_AM_OPS in norm_roles and plugin != "identity":
            return True
        if plugin == "jarvis" and bool(norm_roles & {ROLE_JARVIS_APPROVER, ROLE_JARVIS_ADMIN}):
            return True
        if plugin == "marketing" and "marketing" in norm_roles:
            return True
        return False

    # prod: strict write gate (am-admin already returned True above)
    if plugin == "jarvis" and bool(norm_roles & {ROLE_JARVIS_PROD_APPROVER, ROLE_JARVIS_ADMIN}):
        return True
    if ROLE_AM_OPS in norm_roles and plugin in {"support", "billing", "notifications"}:
        return True
    return False


def authorize_request(
    env: str,
    roles: Iterable[str],
    resource: str,
    *,
    method: str = "GET",
    is_write: bool | None = None,
) -> AuthDecision:
    """Framework-agnostic RBAC decision for both MCP plugins and HTTP API gateways (am-gateways)."""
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
