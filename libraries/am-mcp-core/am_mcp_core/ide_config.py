"""Canonical per-env IDE mcp.json entry builder for amctl and setup tools."""

from __future__ import annotations

from typing import Any

from am_mcp_core.envs import ENVS, hub_mcp_url, hub_server_name


def build_hub_mcp_entries(
    envs: tuple[str, ...] = ENVS,
    *,
    base_urls: dict[str, str] | None = None,
    tokens: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Build per-env am-mcp-hub-{env} server entries for IDE mcp.json."""
    entries: dict[str, dict[str, Any]] = {}
    url_map = base_urls or {}
    token_map = tokens or {}
    for env in envs:
        name = hub_server_name(env)
        entry: dict[str, Any] = {
            "url": hub_mcp_url(env, base_url=url_map.get(env)),
        }
        tok = (token_map.get(env) or "").strip()
        if tok:
            entry["headers"] = {"Authorization": f"Bearer {tok}"}
        entries[name] = entry
    return entries
