"""Shared HTTP/REST helper and tool factory for Vault-backed domain adapters."""

from __future__ import annotations

import os
from typing import Any, Awaitable, Callable

import httpx

ToolHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


def domain_tool(
    name: str,
    description: str,
    handler: ToolHandler,
    properties: dict[str, Any] | None = None,
    *,
    plugin: str,
    required_roles: tuple[str, ...],
    is_write: bool = False,
    visibility: str = "internal",
) -> dict[str, Any]:
    """Build a standard RBAC-tagged MCP tool definition."""
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties or {},
            "additionalProperties": True,
        },
        "handler": handler,
        "visibility": visibility,
        "required_roles": required_roles,
        "required_scope": "mcp:write" if is_write else "mcp:tools",
        "is_write": is_write,
        "plugin": plugin,
    }


async def rest_json(
    method: str,
    base_url_env: str,
    path: str,
    *,
    default_base_url: str = "",
    token_env: str = "",
    auth_scheme: str = "Bearer",
    extra_headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Execute a Vault-env-configured REST call and return a safe structured result."""
    base = (os.getenv(base_url_env) or default_base_url).strip().rstrip("/")
    if not base:
        return {"ok": False, "error": f"{base_url_env} is not configured"}

    headers: dict[str, str] = {"Accept": "application/json"}
    if token_env:
        tok = (os.getenv(token_env) or "").strip()
        if not tok:
            return {"ok": False, "error": f"{token_env} is not configured in Vault/env"}
        if auth_scheme.lower() == "raw":
            headers["Authorization"] = tok
        elif auth_scheme.lower() == "x-api-key":
            headers["X-Api-Key"] = tok
        elif auth_scheme.lower() == "x-n8n-api-key":
            headers["X-N8N-API-KEY"] = tok
        elif auth_scheme.lower() == "x-vault-token":
            headers["X-Vault-Token"] = tok
        else:
            headers["Authorization"] = f"{auth_scheme} {tok}"
    if extra_headers:
        headers.update(extra_headers)

    url = f"{base}{path if path.startswith('/') else '/' + path}"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(
                method.upper(),
                url,
                headers=headers,
                params=params,
                json=json_body,
            )
        content_type = resp.headers.get("content-type", "")
        data = resp.json() if "json" in content_type else {"text": resp.text[:2000]}
        return {"ok": resp.is_success, "status": resp.status_code, "data": data}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
