"""Shared env, per-env RBAC policy, and IDE config helpers for am-mcp-hub and amctl."""

from am_mcp_core.envs import (
    DEFAULT_HUB_URLS,
    ENVS,
    cluster_service_url,
    hub_mcp_url,
    hub_server_name,
    normalize_env,
)
from am_mcp_core.ide_config import build_hub_mcp_entries
from am_mcp_core.roles import (
    ROLE_ALIASES,
    ROLE_AM_ADMIN,
    ROLE_AM_OPS,
    ROLE_AM_USER,
    ROLE_AM_VIEWER,
    ROLE_JARVIS_ADMIN,
    ROLE_JARVIS_APPROVER,
    ROLE_JARVIS_OPERATOR,
    ROLE_JARVIS_PROD_APPROVER,
    ROLE_JARVIS_VIEWER,
    ROLE_SERVICE,
    AuthDecision,
    authorize_request,
    canonicalize_roles,
    is_env_action_allowed,
)

__all__ = [
    "AuthDecision",
    "DEFAULT_HUB_URLS",
    "ENVS",
    "ROLE_ALIASES",
    "ROLE_AM_ADMIN",
    "ROLE_AM_OPS",
    "ROLE_AM_USER",
    "ROLE_AM_VIEWER",
    "ROLE_JARVIS_ADMIN",
    "ROLE_JARVIS_APPROVER",
    "ROLE_JARVIS_OPERATOR",
    "ROLE_JARVIS_PROD_APPROVER",
    "ROLE_JARVIS_VIEWER",
    "ROLE_SERVICE",
    "authorize_request",
    "build_hub_mcp_entries",
    "canonicalize_roles",
    "cluster_service_url",
    "hub_mcp_url",
    "hub_server_name",
    "is_env_action_allowed",
    "normalize_env",
]
