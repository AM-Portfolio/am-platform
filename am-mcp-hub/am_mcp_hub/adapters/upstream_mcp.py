"""Generic Upstream MCP Proxy adapter with RBAC, scope inference, and JWT forwarding."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin

import httpx
from am_mcp_core import normalize_env

_CACHE_TTL_SECONDS = 60.0
_TOOLS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}

_READ_PREFIXES = (
    "list_", "get_", "read_", "search_", "query_", "describe_", "show_", "check_",
    "filter_", "find_", "health", "ready", "live", "calculate_", "ask_",
)
_CREATE_PREFIXES = ("create_", "draft_", "generate_", "start_", "trigger_", "run_")
_WRITE_PREFIXES = (
    "write_", "update_", "upsert_", "delete_", "remove_", "assign_", "reset_",
    "revoke_", "approve_", "execute_", "sync_", "rollback_", "save_", "send_",
    "activate_", "deactivate_", "cancel_", "place_", "modify_", "put_", "post_", "patch_",
)
_WRITE_SUFFIXES = ("_post", "_put", "_patch", "_delete")


@dataclass(frozen=True, slots=True)
class UpstreamServerConfig:
    slug: str
    url: str
    prefix: str
    visibility: str = "internal"
    required_roles: tuple[str, ...] = ("am-admin",)
    auth_mode: str = "forward_user_jwt"
    auth_env: str | None = None
    enabled: bool = True
    plugin: str = "platform"


def _env_host(active_env: str) -> str:
    return "am.asrax.in" if active_env == "prod" else f"am-{active_env}.asrax.in"


def _sub_host(prefix: str, active_env: str) -> str:
    return f"{prefix}.asrax.in" if active_env == "prod" else f"{prefix}-{active_env}.asrax.in"


def build_default_upstreams(env: str | None = None) -> tuple[UpstreamServerConfig, ...]:
    """Build env-scoped upstream MCP server configs (HTTPS defaults, overridable via Vault)."""
    active_env = normalize_env(env or os.getenv("HUB_ENV") or os.getenv("APP_ENV") or "dev")
    am_host = _env_host(active_env)
    return (
        UpstreamServerConfig(
            slug="mkt-agent",
            url=os.getenv("MKT_AGENT_MCP_URL", f"https://{_sub_host('mkt-agent', active_env)}/mkt/mcp"),
            prefix="mkt",
            visibility="subscriber",
            required_roles=("marketing", "am-ops", "am-admin"),
            plugin="marketing",
        ),
        UpstreamServerConfig(
            slug="asrax-studio",
            url=os.getenv("STUDIO_MCP_URL", f"https://{_sub_host('studio', active_env)}/mcp"),
            prefix="studio",
            visibility="subscriber",
            required_roles=("marketing", "access-asrax-studio", "am-ops", "am-admin"),
            plugin="marketing",
        ),
        UpstreamServerConfig(
            slug="am-dev-agent",
            url=os.getenv("DEV_AGENT_MCP_URL", f"https://{am_host}/api/v1/dev-agent/mcp"),
            prefix="dev_agent",
            visibility="internal",
            required_roles=("team-apps", "team-platform", "am-ops", "am-admin"),
            plugin="developer",
        ),
        UpstreamServerConfig(
            slug="am-qa-agent",
            url=os.getenv("QA_AGENT_MCP_URL", f"https://{_sub_host('qa', active_env)}/qa/mcp"),
            prefix="qa",
            visibility="internal",
            required_roles=("access-qa-portal", "team-apps", "am-ops", "am-admin"),
            plugin="developer",
        ),
        UpstreamServerConfig(
            slug="am-mcp-server",
            url=os.getenv("AM_MCP_SERVER_URL", f"https://{am_host}/mcp"),
            prefix="",
            visibility="subscriber",
            required_roles=("am-user", "team-apps", "am-ops", "am-admin"),
            plugin="finance",
        ),
        UpstreamServerConfig(
            slug="postiz",
            url=os.getenv("POSTIZ_MCP_URL", f"https://{_sub_host('postiz', active_env)}/mcp"),
            prefix="postiz",
            visibility="subscriber",
            required_roles=("marketing", "am-ops", "am-admin"),
            auth_mode="bearer_env",
            auth_env="POSTIZ_API_KEY",
            plugin="marketing",
        ),
        UpstreamServerConfig(
            slug="am-fin-agent",
            url=os.getenv("FIN_AGENT_MCP_URL", f"https://{am_host}/ai/mcp"),
            prefix="fin",
            visibility="subscriber",
            required_roles=("am-user", "team-apps", "am-ops", "am-admin"),
            plugin="finance",
        ),
        UpstreamServerConfig(
            slug="am-support-agent",
            url=os.getenv("SUPPORT_AGENT_MCP_URL", f"https://{_sub_host('support', active_env)}/mcp"),
            prefix="support",
            visibility="internal",
            required_roles=("access-support", "am-ops", "am-admin"),
            plugin="support",
        ),
        UpstreamServerConfig(
            slug="am-tool-agent",
            url=os.getenv("TOOL_AGENT_MCP_URL", f"https://{am_host}/tools/mcp"),
            prefix="tools",
            visibility="internal",
            required_roles=("team-apps", "am-ops", "am-admin"),
            plugin="developer",
        ),
        UpstreamServerConfig(
            slug="jarvis-api",
            url=os.getenv("JARVIS_MCP_URL", f"https://{_sub_host('jarvis', active_env)}/mcp"),
            prefix="jarvis",
            visibility="internal",
            required_roles=(
                "jarvis-viewer",
                "jarvis-operator",
                "jarvis-approver",
                "jarvis-admin",
                "jarvis-prod-approver",
                "am-admin",
            ),
            plugin="jarvis",
        ),
        UpstreamServerConfig(
            slug="gitnexus",
            url=os.getenv("GITNEXUS_MCP_URL", "https://gitnexus.asrax.in/api/mcp"),
            prefix="gitnexus",
            visibility="internal",
            required_roles=("team-apps", "team-platform", "am-ops", "am-admin"),
            plugin="developer",
        ),
        UpstreamServerConfig(
            slug="supops",
            url=os.getenv("SUPOPS_MCP_URL", "https://sup.asrax.in/api/mcp"),
            prefix="supops",
            visibility="internal",
            required_roles=("team-platform", "am-ops", "am-admin"),
            auth_mode="bearer_env",
            auth_env="SUPOPS_MCP_TOKEN",
            plugin="infra",
        ),
    )


DEFAULT_UPSTREAMS: tuple[UpstreamServerConfig, ...] = build_default_upstreams("dev")


def load_upstreams() -> list[UpstreamServerConfig]:
    raw = os.getenv("HUB_UPSTREAM_SERVERS", "").strip()
    if not raw:
        return [u for u in build_default_upstreams() if u.enabled]
    try:
        items = json.loads(raw)
        out: list[UpstreamServerConfig] = []
        for item in items:
            if not isinstance(item, dict) or not item.get("enabled", True):
                continue
            out.append(
                UpstreamServerConfig(
                    slug=str(item["slug"]),
                    url=str(item["url"]),
                    prefix=str(item["prefix"]) if item.get("prefix") is not None else str(item["slug"]),
                    visibility=str(item.get("visibility") or "internal"),
                    required_roles=tuple(item.get("required_roles") or ("am-admin",)),
                    auth_mode=str(item.get("auth_mode") or "forward_user_jwt"),
                    auth_env=str(item["auth_env"]) if item.get("auth_env") else None,
                    enabled=True,
                    plugin=str(item.get("plugin") or "platform"),
                )
            )
        return out
    except (json.JSONDecodeError, KeyError, TypeError):
        return [u for u in DEFAULT_UPSTREAMS if u.enabled]


def infer_required_scope(tool_name: str) -> str:
    lower = tool_name.lower()
    if lower.endswith(_WRITE_SUFFIXES) or lower.startswith(_WRITE_PREFIXES):
        return "mcp:write"
    if lower.startswith(_CREATE_PREFIXES):
        return "mcp:create"
    if lower.endswith("_get") or lower.startswith(_READ_PREFIXES):
        return "mcp:read"
    return "mcp:tools"


def _auth_headers(upstream: UpstreamServerConfig, user_token: str | None) -> dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "am-mcp-hub/1.0",
    }
    if upstream.auth_mode == "forward_user_jwt" and user_token:
        headers["Authorization"] = f"Bearer {user_token}"
    elif upstream.auth_mode == "bearer_env" and upstream.auth_env:
        secret = os.getenv(upstream.auth_env, "").strip()
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
    return headers


def _parse_mcp_response(resp: httpx.Response) -> dict[str, Any]:
    headers = getattr(resp, "headers", None) or {}
    ctype = (headers.get("content-type") or "").lower()
    text = getattr(resp, "text", "") or ""
    if "text/event-stream" in ctype or text.lstrip().startswith("event:"):
        for line in text.splitlines():
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload:
                    try:
                        parsed = json.loads(payload)
                        if isinstance(parsed, dict):
                            return parsed
                    except json.JSONDecodeError:
                        continue
        return {}
    parsed = resp.json()
    return parsed if isinstance(parsed, dict) else {}


def _cache_key(upstream: UpstreamServerConfig, user_token: str | None) -> str:
    if upstream.auth_mode == "forward_user_jwt":
        tok_hash = hashlib.sha256((user_token or "").encode()).hexdigest()[:12]
        return f"{upstream.slug}:{tok_hash}"
    return upstream.slug


async def _sse_rpc(
    upstream: UpstreamServerConfig,
    method: str,
    params: dict[str, Any],
    user_token: str | None,
    *,
    timeout: float = 10.0,
) -> dict[str, Any]:
    headers = _auth_headers(upstream, user_token)
    sse_headers = {k: v for k, v in headers.items() if k != "Content-Type"}
    sse_headers["Accept"] = "text/event-stream"

    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("GET", upstream.url, headers=sse_headers) as resp:
            if resp.status_code != 200:
                return {"error": {"code": resp.status_code, "message": f"SSE status {resp.status_code}"}}
            event_name = ""
            data_lines: list[str] = []
            msg_url: str | None = None
            post_task: asyncio.Task | None = None

            async def _send_sequence(target_url: str) -> None:
                await client.post(
                    target_url,
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {},
                            "clientInfo": {"name": "am-mcp-hub", "version": "1.0"},
                        },
                    },
                )
                await client.post(
                    target_url,
                    headers=headers,
                    json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
                )
                await client.post(
                    target_url,
                    headers=headers,
                    json={"jsonrpc": "2.0", "id": 2, "method": method, "params": params},
                )

            try:
                async for line in resp.aiter_lines():
                    if line == "":
                        payload = "\n".join(data_lines).strip()
                        data_lines.clear()
                        if not payload:
                            event_name = ""
                            continue
                        if event_name == "endpoint" and msg_url is None:
                            msg_url = urljoin(upstream.url, payload)
                            post_task = asyncio.create_task(_send_sequence(msg_url))
                            await asyncio.sleep(0)
                        elif event_name in ("", "message"):
                            try:
                                msg = json.loads(payload)
                            except json.JSONDecodeError:
                                msg = None
                            if isinstance(msg, dict) and msg.get("id") == 2:
                                return msg
                        event_name = ""
                    elif line.startswith("event:"):
                        event_name = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].lstrip())
            finally:
                if post_task and not post_task.done():
                    post_task.cancel()
    return {}


async def _http_rpc(
    upstream: UpstreamServerConfig,
    method: str,
    params: dict[str, Any],
    user_token: str | None,
    *,
    timeout: float = 15.0,
) -> httpx.Response:
    headers = _auth_headers(upstream, user_token)
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(upstream.url, headers=headers, json=payload)
        if resp.status_code == 400 and ("initialize" in resp.text.lower() or "session" in resp.text.lower()):
            init_resp = await client.post(
                upstream.url,
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 0,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "am-mcp-hub", "version": "1.0"},
                    },
                },
            )
            sid = init_resp.headers.get("mcp-session-id") or init_resp.headers.get("Mcp-Session-Id")
            sess_headers = dict(headers)
            if sid:
                sess_headers["Mcp-Session-Id"] = sid
            await client.post(
                upstream.url,
                headers=sess_headers,
                json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            )
            resp = await client.post(upstream.url, headers=sess_headers, json=payload)
        return resp


async def fetch_upstream_tools(
    upstream: UpstreamServerConfig,
    user_token: str | None = None,
) -> list[dict[str, Any]]:
    now = time.time()
    key = _cache_key(upstream, user_token)
    cached = _TOOLS_CACHE.get(key)
    if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]

    try:
        if upstream.url.rstrip("/").endswith("/sse"):
            data = await _sse_rpc(upstream, "tools/list", {}, user_token, timeout=5.0)
        else:
            resp = await _http_rpc(upstream, "tools/list", {}, user_token, timeout=15.0)
            if resp.status_code != 200:
                return []
            data = _parse_mcp_response(resp)
        raw_tools = (data.get("result") or {}).get("tools") or []
        if not isinstance(raw_tools, list):
            return []
        _TOOLS_CACHE[key] = (now, raw_tools)
        return raw_tools
    except Exception:
        return []


async def call_upstream_tool(
    upstream: UpstreamServerConfig,
    original_name: str,
    arguments: dict[str, Any],
    user_token: str | None = None,
) -> dict[str, Any]:
    try:
        if upstream.url.rstrip("/").endswith("/sse"):
            body = await _sse_rpc(
                upstream,
                "tools/call",
                {"name": original_name, "arguments": arguments},
                user_token,
                timeout=20.0,
            )
            if not body:
                return {"ok": False, "error": "Empty SSE response"}
        else:
            resp = await _http_rpc(
                upstream,
                "tools/call",
                {"name": original_name, "arguments": arguments},
                user_token,
                timeout=20.0,
            )
            if resp.status_code >= 400:
                return {"ok": False, "status": resp.status_code, "error": resp.text[:500]}
            body = _parse_mcp_response(resp)
        if "error" in body:
            return {"ok": False, "error": body["error"]}
        return {"ok": True, "result": body.get("result")}
    except httpx.HTTPError as exc:
        return {"ok": False, "error": str(exc)}


async def build_upstream_tools(user_token: str | None = None) -> list[dict[str, Any]]:
    upstreams = load_upstreams()
    results = await asyncio.gather(
        *(fetch_upstream_tools(u, user_token=user_token) for u in upstreams),
        return_exceptions=True,
    )
    tools: list[dict[str, Any]] = []
    for upstream, raw_tools in zip(upstreams, results):
        if isinstance(raw_tools, Exception) or not isinstance(raw_tools, list):
            continue
        for item in raw_tools:
            orig_name = str(item.get("name") or "").strip()
            if not orig_name:
                continue
            prefixed = f"{upstream.prefix}_{orig_name}" if upstream.prefix else orig_name

            async def _handler(
                args: dict[str, Any],
                _u: UpstreamServerConfig = upstream,
                _name: str = orig_name,
            ) -> dict[str, Any]:
                return await call_upstream_tool(_u, _name, args, user_token=user_token)

            required_scope = infer_required_scope(orig_name)
            tools.append(
                {
                    "name": prefixed,
                    "description": f"[{upstream.slug}] {item.get('description') or orig_name}",
                    "inputSchema": item.get("inputSchema")
                    or {"type": "object", "properties": {}, "additionalProperties": True},
                    "handler": _handler,
                    "visibility": upstream.visibility,
                    "required_roles": upstream.required_roles,
                    "required_scope": required_scope,
                    "is_write": required_scope in ("mcp:write", "mcp:create"),
                    "plugin": upstream.plugin,
                    "upstream_slug": upstream.slug,
                }
            )
    return tools
