"""Domain MCP plugins for am-mcp-hub."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from am_mcp_hub.services.role_catalog import ROLE_AM_ADMIN, canonicalize_roles, is_am_admin


@dataclass(frozen=True, slots=True)
class PluginSpec:
    id: str
    path: str
    connect_roles: tuple[str, ...]
    tool_prefixes: tuple[str, ...] = ()
    tool_names: tuple[str, ...] = ()
    upstream_slugs: tuple[str, ...] = ()
    host_slugs: tuple[str, ...] = ()
    enabled: bool = True


_DEFAULT_PLUGINS: tuple[PluginSpec, ...] = (
    PluginSpec(
        id="platform",
        path="platform",
        connect_roles=("am-viewer", "team-platform", "am-ops", "am-admin"),
        tool_prefixes=("hub_", "catalog_", "list_", "get_", "task_", "litellm_"),
        tool_names=("hub_status", "plugin_status"),
        upstream_slugs=(),
        host_slugs=("asrax", "am-mcp-hub", "litellm"),
    ),
    PluginSpec(
        id="vault",
        path="vault",
        connect_roles=("team-platform", "am-ops", "am-admin"),
        tool_prefixes=("vault_",),
        tool_names=("vault_health",),
        host_slugs=("vault",),
    ),
    PluginSpec(
        id="marketing",
        path="marketing",
        connect_roles=("marketing", "access-asrax-studio", "am-ops", "am-admin"),
        tool_prefixes=("mkt_", "studio_", "postiz_", "linkedin_", "meta_", "youtube_", "stitch_"),
        upstream_slugs=("mkt-agent", "asrax-studio", "postiz"),
        host_slugs=(
            "linkedin",
            "linkedin-profiles",
            "meta",
            "youtube",
            "stitch",
        ),
    ),
    PluginSpec(
        id="developer",
        path="developer",
        connect_roles=("team-apps", "team-platform", "access-qa-portal", "access-bytebase-user", "access-bytebase-dba", "am-ops", "am-admin"),
        tool_prefixes=("github_", "gitnexus_", "qa_", "tools_", "tool_agent_", "dev_agent_", "postman_", "growthbook_", "bytebase_"),
        tool_names=("github_whoami", "qa_agent_health", "tool_agent_health"),
        upstream_slugs=("am-dev-agent", "am-qa-agent", "am-tool-agent", "gitnexus"),
        host_slugs=("github", "gitnexus", "am-dev-agent", "am-qa-agent", "am-tool-agent", "postman", "growthbook", "bytebase"),
    ),
    PluginSpec(
        id="finance",
        path="finance",
        connect_roles=("am-user", "team-apps", "am-ops", "am-admin"),
        tool_prefixes=("fin_", "api_am_"),
        upstream_slugs=("am-fin-agent", "am-mcp-server"),
        host_slugs=("am-fin-agent", "am-mcp-server"),
    ),
    PluginSpec(
        id="market-data",
        path="market-data",
        connect_roles=("team-apps", "am-ops", "am-admin"),
        tool_prefixes=("upstox_",),
        host_slugs=("upstox",),
    ),
    PluginSpec(
        id="product",
        path="product",
        connect_roles=("team-apps", "am-ops", "am-admin"),
        tool_prefixes=("product_", "asrax_product_"),
        host_slugs=("am-asrax-product",),
    ),
    PluginSpec(
        id="notifications",
        path="notifications",
        connect_roles=("team-apps", "am-ops", "am-admin"),
        tool_prefixes=("novu_", "engage_"),
        host_slugs=("novu", "am-engage"),
    ),
    PluginSpec(
        id="data",
        path="data",
        connect_roles=("team-data", "access-corp-docs", "am-ops", "am-admin"),
        tool_prefixes=("google_", "gws_", "gemini_"),
        upstream_slugs=("google-workspace",),
        host_slugs=(
            "google-workspace",
            "gmail",
            "google-drive",
            "google-oauth",
            "gemini-media",
        ),
    ),
    PluginSpec(
        id="support",
        path="support",
        connect_roles=("access-support", "am-ops", "am-admin"),
        tool_prefixes=("support_", "zoho_"),
        upstream_slugs=("am-support-agent",),
        host_slugs=("am-support-agent", "zoho", "zoho-cliq"),
    ),
    PluginSpec(
        id="workflows",
        path="workflows",
        connect_roles=("am-ops", "team-platform", "access-qa-portal", "am-admin"),
        tool_prefixes=("temporal_", "n8n_"),
        host_slugs=("temporal", "n8n", "n8n-preprod"),
    ),
    PluginSpec(
        id="observability",
        path="observability",
        connect_roles=(
            "am-ops",
            "team-platform",
            "access-grafana-viewer",
            "access-grafana-editor",
            "access-grafana-admin",
            "am-admin",
        ),
        tool_prefixes=("langfuse_", "grafana_", "prometheus_", "tempo_"),
        tool_names=("grafana_health", "prometheus_health", "langfuse_health"),
        host_slugs=("langfuse", "grafana", "prometheus", "tempo"),
    ),
    PluginSpec(
        id="release",
        path="release",
        connect_roles=("access-release", "team-apps", "am-ops", "am-admin"),
        tool_prefixes=("play_console_", "codemagic_"),
        host_slugs=("play-console", "codemagic"),
    ),
    PluginSpec(
        id="billing",
        path="billing",
        connect_roles=("am-ops", "am-admin"),
        tool_prefixes=("subscription_", "lago_"),
        host_slugs=("subscription",),
    ),
    PluginSpec(
        id="identity",
        path="identity",
        connect_roles=("am-admin", "am-ops"),
        tool_prefixes=("keycloak_", "openfga_"),
        host_slugs=("keycloak", "keycloak-kind-nonprod", "openfga"),
    ),
    PluginSpec(
        id="infra",
        path="infra",
        connect_roles=(
            "am-ops",
            "team-platform",
            "access-kafka-ui",
            "access-minio-read",
            "access-minio-write",
            "am-admin",
        ),
        tool_prefixes=("argocd_", "kafka_", "minio_", "cloudflare_", "gcloud_", "supops_"),
        tool_names=("argocd_version", "minio_health", "kafka_ping"),
        upstream_slugs=("supops",),
        host_slugs=(
            "argocd",
            "argocd-prod",
            "kafka",
            "minio",
            "cloudflare",
            "google-cloud",
            "supops",
        ),
    ),
    PluginSpec(
        id="jarvis",
        path="jarvis",
        connect_roles=(
            "jarvis-viewer",
            "jarvis-operator",
            "jarvis-approver",
            "jarvis-admin",
            "jarvis-prod-approver",
            "am-admin",
        ),
        tool_prefixes=("jarvis_",),
        upstream_slugs=("jarvis-api",),
        host_slugs=("jarvis-api",),
    ),
    PluginSpec(
        id="corp",
        path="corp",
        connect_roles=("team-apps", "access-corp-docs", "am-ops", "am-admin"),
        tool_prefixes=("corp_", "asrax_corp_", "openproject_"),
        upstream_slugs=(),
        host_slugs=("am-asrax-corp", "openproject", "karakeep"),
    ),
)

# Slugs that must map to a plugin for inventory completeness (excludes vault secrets).
INVENTORIED_SLUGS: frozenset[str] = frozenset(
    {
        "github",
        "gitnexus",
        "litellm",
        "google-workspace",
        "mkt-agent",
        "asrax-studio",
        "postiz",
        "am-dev-agent",
        "am-qa-agent",
        "am-mcp-server",
        "am-fin-agent",
        "am-support-agent",
        "am-tool-agent",
        "am-engage",
        "am-asrax-corp",
        "novu",
        "tempo",
        "jarvis-api",
        "temporal",
        "langfuse",
        "grafana",
        "prometheus",
        "subscription",
        "keycloak",
        "keycloak-kind-nonprod",
        "supops",
        "argocd",
        "argocd-prod",
        "kafka",
        "minio",
        "cloudflare",
        "bytebase",
        "growthbook",
        "openproject",
        "postman",
        "linkedin",
        "linkedin-profiles",
        "meta",
        "youtube",
        "zoho",
        "zoho-cliq",
        "gemini-media",
        "gmail",
        "google-drive",
        "google-cloud",
        "google-oauth",
        "play-console",
        "upstox",
        "n8n",
        "n8n-preprod",
        "stitch",
        "codemagic",
        "karakeep",
        "asrax",
        "am-mcp-hub",
        "am-asrax-product",
    }
)

_LAPTOP_ONLY_SECRETS: frozenset[str] = frozenset({"vault", "vault-kind-nonprod"})


def _disabled_from_env() -> set[str]:
    raw = os.getenv("HUB_DISABLED_PLUGINS", "").strip()
    if not raw:
        return set()
    return {p.strip().lower() for p in raw.split(",") if p.strip()}


def list_plugins(*, include_disabled: bool = False) -> list[PluginSpec]:
    disabled = _disabled_from_env()
    out: list[PluginSpec] = []
    for spec in _DEFAULT_PLUGINS:
        enabled = spec.enabled and spec.id not in disabled
        if include_disabled or enabled:
            if enabled == spec.enabled:
                out.append(spec)
            else:
                out.append(
                    PluginSpec(
                        id=spec.id,
                        path=spec.path,
                        connect_roles=spec.connect_roles,
                        tool_prefixes=spec.tool_prefixes,
                        tool_names=spec.tool_names,
                        upstream_slugs=spec.upstream_slugs,
                        host_slugs=spec.host_slugs,
                        enabled=enabled,
                    )
                )
    return out


def get_plugin(plugin_id: str) -> PluginSpec | None:
    want = (plugin_id or "").strip().lower()
    for spec in list_plugins(include_disabled=True):
        if spec.id == want or spec.path == want:
            return spec
    return None


def can_connect(roles: Iterable[str], plugin_id: str) -> bool:
    spec = get_plugin(plugin_id)
    if spec is None or not spec.enabled:
        return False
    if is_am_admin(roles):
        return True
    user = set(canonicalize_roles(roles))
    needed = set(canonicalize_roles(spec.connect_roles))
    return bool(user & needed)


def _tool_matches(spec: PluginSpec, tool: dict[str, Any]) -> bool:
    plugin_tag = str(tool.get("plugin") or "").strip().lower()
    if plugin_tag:
        return plugin_tag == spec.id
    name = str(tool.get("name") or "")
    if name in spec.tool_names:
        return True
    for prefix in spec.tool_prefixes:
        if name.startswith(prefix):
            return True
    upstream = str(tool.get("upstream_slug") or "").strip()
    if upstream and upstream in spec.upstream_slugs:
        return True
    return False


def filter_tools(tools: list[dict[str, Any]], plugin_id: str) -> list[dict[str, Any]]:
    spec = get_plugin(plugin_id)
    if spec is None or not spec.enabled:
        return []
    return [t for t in tools if _tool_matches(spec, t)]


def plugin_for_slug(slug: str) -> str | None:
    s = (slug or "").strip().lower()
    if s in _LAPTOP_ONLY_SECRETS:
        return None
    for spec in _DEFAULT_PLUGINS:
        if s in spec.upstream_slugs or s in spec.host_slugs:
            return spec.id
    return None


def inventoried_slugs_missing_plugin() -> list[str]:
    missing: list[str] = []
    for slug in sorted(INVENTORIED_SLUGS):
        if plugin_for_slug(slug) is None:
            missing.append(slug)
    return missing


_PLUGIN_DEFAULTS_HINT = (
    "Defaults: keycloak realm by env ('am-dev-realm' / 'am-preprod-realm' / 'am-realm'), "
    "vault mount='apps', cloudflare zone='asrax.in'. Prefer read-only tools before write tools."
)


def build_mcp_instructions(plugin_id: str | None = None) -> str:
    """Return concise tool-routing instructions for MCP initialize."""
    if plugin_id:
        spec = get_plugin(plugin_id)
        prefixes = ", ".join(spec.tool_prefixes) if spec and spec.tool_prefixes else "all"
        return (
            f"Scoped AM MCP Hub plugin '{plugin_id}' (prefixes: {prefixes}). "
            f"{_PLUGIN_DEFAULTS_HINT}"
        )
    routes = "; ".join(
        f"{spec.id}: {', '.join(spec.tool_prefixes or spec.tool_names)}"
        for spec in list_plugins()
        if spec.tool_prefixes or spec.tool_names
    )
    return (
        "AM MCP Hub routes tools by domain plugin. "
        "Prefer per-plugin endpoints (/mcp/<plugin>) for focused work. "
        f"Domain prefixes -> {routes}. {_PLUGIN_DEFAULTS_HINT}"
    )
