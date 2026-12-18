"""Per-environment URL and naming helpers for am-mcp-hub and amctl."""

from __future__ import annotations

ENVS: tuple[str, ...] = ("dev", "preprod", "prod")

DEFAULT_HUB_URLS: dict[str, str] = {
    "dev": "https://am-dev.asrax.in",
    "preprod": "https://am-preprod.asrax.in",
    "prod": "https://am.asrax.in",
}


def normalize_env(env: str | None, *, default: str = "dev") -> str:
    """Normalize an environment name to one of dev/preprod/prod."""
    candidate = str(env or "").strip().lower()
    if candidate in ENVS:
        return candidate
    return default if default in ENVS else "dev"


def hub_server_name(env: str) -> str:
    """Return canonical IDE MCP server key for an environment."""
    return f"am-mcp-hub-{normalize_env(env)}"


def hub_mcp_url(env: str, *, base_url: str | None = None) -> str:
    """Return the /hub/mcp endpoint URL for the given environment."""
    norm = normalize_env(env)
    root = (base_url or DEFAULT_HUB_URLS[norm]).strip().rstrip("/")
    if root.endswith("/hub/mcp") or root.endswith("/mcp"):
        return root
    return f"{root}/hub/mcp"


def cluster_service_url(
    service: str,
    namespace_prefix: str,
    port: int,
    *,
    path: str = "/mcp",
    env: str = "dev",
) -> str:
    """Build an env-scoped in-cluster Kubernetes service URL."""
    norm = normalize_env(env)
    clean_path = path if path.startswith("/") else f"/{path}"
    return f"http://{service}-{norm}.{namespace_prefix}-{norm}.svc.cluster.local:{port}{clean_path}"
