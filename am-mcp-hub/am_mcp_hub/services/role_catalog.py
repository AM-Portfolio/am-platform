"""Keycloak-first MCP role catalog for am-mcp-hub."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class RoleInfo:
    name: str
    description: str
    assignable: bool = True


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

ROLE_CATALOG: dict[str, RoleInfo] = {
    ROLE_AM_ADMIN: RoleInfo(ROLE_AM_ADMIN, "Break-glass enterprise admin", True),
    ROLE_AM_OPS: RoleInfo(ROLE_AM_OPS, "Day-2 operators", True),
    ROLE_AM_VIEWER: RoleInfo(ROLE_AM_VIEWER, "Read-oriented staff", True),
    ROLE_AM_USER: RoleInfo(ROLE_AM_USER, "Standard signed-in user", True),
    ROLE_SERVICE: RoleInfo(ROLE_SERVICE, "Service-to-service", False),
    ROLE_JARVIS_VIEWER: RoleInfo(
        ROLE_JARVIS_VIEWER, "JARVIS read: agents, missions, sessions, traces", True
    ),
    ROLE_JARVIS_OPERATOR: RoleInfo(
        ROLE_JARVIS_OPERATOR, "JARVIS operate: start/stop missions in dev", True
    ),
    ROLE_JARVIS_APPROVER: RoleInfo(
        ROLE_JARVIS_APPROVER, "JARVIS approve preprod deploy / destructive in dev", True
    ),
    ROLE_JARVIS_ADMIN: RoleInfo(
        ROLE_JARVIS_ADMIN, "JARVIS admin: grants, routes, Vault paths", True
    ),
    ROLE_JARVIS_PROD_APPROVER: RoleInfo(
        ROLE_JARVIS_PROD_APPROVER, "JARVIS approve production actions only", True
    ),
    "team-platform": RoleInfo("team-platform", "Platform / infra eng", True),
    "team-apps": RoleInfo("team-apps", "Product / app eng", True),
    "team-data": RoleInfo("team-data", "Data / docs eng", True),
    "marketing": RoleInfo("marketing", "Marketing Studio and agent APIs", True),
    "access-asrax-studio": RoleInfo(
        "access-asrax-studio", "ASRAX Studio operators and designers", True
    ),
    "access-qa-portal": RoleInfo("access-qa-portal", "AM QA Portal", True),
    "access-corp-docs": RoleInfo("access-corp-docs", "Corp docs / corp MCP", True),
    "access-grafana-viewer": RoleInfo(
        "access-grafana-viewer", "Grafana read", True
    ),
    "access-grafana-editor": RoleInfo(
        "access-grafana-editor", "Grafana edit", True
    ),
    "access-grafana-admin": RoleInfo(
        "access-grafana-admin", "Grafana admin", True
    ),
    "access-bytebase-user": RoleInfo(
        "access-bytebase-user", "Bytebase user", True
    ),
    "access-bytebase-dba": RoleInfo("access-bytebase-dba", "Bytebase DBA", True),
    "access-minio-read": RoleInfo("access-minio-read", "MinIO read", True),
    "access-minio-write": RoleInfo("access-minio-write", "MinIO write", True),
    "access-kafka-ui": RoleInfo("access-kafka-ui", "Kafka UI / ops checks", True),
    "access-release": RoleInfo("access-release", "Mobile/app release engineers", True),
    "access-support": RoleInfo("access-support", "Support agent and desk operators", True),
}

ROLE_ALIASES: dict[str, str] = {
    "platform_admin": ROLE_AM_ADMIN,
    "admin": ROLE_AM_ADMIN,
    "super_admin": ROLE_AM_ADMIN,
    "operator": ROLE_AM_OPS,
    "viewer": ROLE_AM_VIEWER,
    "mkt_pro": "marketing",
    "qa_operator": "access-qa-portal",
}

HUMAN_ASSIGNABLE_ROLES: frozenset[str] = frozenset(
    name for name, info in ROLE_CATALOG.items() if info.assignable
)


def canonicalize_roles(roles: Iterable[str]) -> tuple[str, ...]:
    """Map aliases to Keycloak names without injecting defaults."""
    out: list[str] = []
    for raw in roles:
        name = str(raw or "").strip().lower()
        if not name or name in ("offline_access", "uma_authorization") or name.startswith("default-roles-"):
            continue
        canonical = ROLE_ALIASES.get(name, name)
        if canonical not in out:
            out.append(canonical)
    return tuple(out)


def normalize_roles(roles: Iterable[str]) -> tuple[str, ...]:
    """User-facing role set: aliases resolved + am-viewer for staff (never for am-user-only)."""
    out = list(canonicalize_roles(roles))
    if out == ["am-user"]:
        return tuple(out)
    if ROLE_AM_ADMIN not in out and ROLE_AM_VIEWER not in out:
        out.append(ROLE_AM_VIEWER)
    return tuple(out)


def is_am_admin(roles: Iterable[str]) -> bool:
    return ROLE_AM_ADMIN in set(canonicalize_roles(roles))
