"""Shared OpenFGA API + declarative RBAC/tools/service-account helpers for Admin UI and MCP tools."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
import yaml

try:
    from am_platform_security.openfga_client import get_authorizer, load_policy
except ImportError:  # pragma: no cover - container builds may omit libraries/am-platform-security
    get_authorizer = None  # type: ignore[assignment]
    load_policy = None  # type: ignore[assignment]


def _sec_dir() -> Path | None:
    try:
        import am_platform_security

        return Path(am_platform_security.__file__).resolve().parent
    except Exception:
        return None


def _load_yaml_section(filename: str, key: str) -> dict[str, Any]:
    sec_dir = _sec_dir()
    if sec_dir is None:
        return {}
    target = sec_dir / filename
    if not target.is_file():
        return {}
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    val = data.get(key)
    return val if isinstance(val, dict) else {}


def _openfga_conn() -> tuple[str, str, dict[str, str]]:
    api_url = os.getenv("OPENFGA_API_URL", "").strip().rstrip("/")
    store_id = os.getenv("OPENFGA_STORE_ID", "").strip()
    token = os.getenv("OPENFGA_API_TOKEN", "").strip()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return api_url, store_id, headers


async def list_openfga_tuples(
    *,
    user_filter: str = "",
    object_filter: str = "",
    limit: int = 500,
) -> dict[str, Any]:
    api_url, store_id, headers = _openfga_conn()
    if not api_url or not store_id:
        return {
            "connected": False,
            "api_url": api_url or None,
            "store_id": store_id or None,
            "error": "OPENFGA_API_URL or OPENFGA_STORE_ID not configured",
            "tuples": [],
        }
    tuples: list[dict[str, str]] = []
    token = ""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            while len(tuples) < limit:
                body: dict[str, Any] = {"page_size": min(100, limit - len(tuples))}
                if token:
                    body["continuation_token"] = token
                resp = await client.post(
                    f"{api_url}/stores/{store_id}/read",
                    headers=headers,
                    json=body,
                )
                resp.raise_for_status()
                data = resp.json()
                for item in data.get("tuples") or []:
                    key = item.get("key") or {}
                    u = str(key.get("user") or "")
                    r = str(key.get("relation") or "")
                    o = str(key.get("object") or "")
                    if user_filter and user_filter.lower() not in u.lower():
                        continue
                    if object_filter and object_filter.lower() not in o.lower():
                        continue
                    tuples.append({"user": u, "relation": r, "object": o})
                token = str(data.get("continuation_token") or "")
                if not token:
                    break
        return {
            "connected": True,
            "api_url": api_url,
            "store_id": store_id,
            "total_tuples": len(tuples),
            "tuples": tuples,
        }
    except Exception as exc:
        return {
            "connected": False,
            "api_url": api_url,
            "store_id": store_id,
            "error": str(exc),
            "tuples": [],
        }


async def check_openfga_access(
    *,
    roles: list[str],
    env: str,
    resource: str,
    is_write: bool = False,
    principal: str = "ui-check",
) -> dict[str, Any]:
    if get_authorizer is not None:
        engine = get_authorizer()
        allowed = engine.check(
            principal=principal,
            roles=roles,
            env=env,
            resource=resource,
            is_write=is_write,
        )
        return {
            "ok": True,
            "allowed": bool(allowed),
            "backend": type(engine).__name__,
            "env": env,
            "resource": resource,
            "is_write": is_write,
            "roles": roles,
        }

    api_url, store_id, headers = _openfga_conn()
    relation = "writer" if is_write else "reader"
    obj = f"service_env:{env.strip().lower()}/{resource.strip().lower()}"
    if api_url and store_id:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                for role in roles:
                    resp = await client.post(
                        f"{api_url}/stores/{store_id}/check",
                        headers=headers,
                        json={
                            "tuple_key": {
                                "user": f"role:{role.strip().lower()}#assignee",
                                "relation": relation,
                                "object": obj,
                            }
                        },
                    )
                    resp.raise_for_status()
                    if resp.json().get("allowed"):
                        return {
                            "ok": True,
                            "allowed": True,
                            "backend": "OpenFGAHTTP",
                            "env": env,
                            "resource": resource,
                            "is_write": is_write,
                            "roles": roles,
                        }
            return {
                "ok": True,
                "allowed": False,
                "backend": "OpenFGAHTTP",
                "env": env,
                "resource": resource,
                "is_write": is_write,
                "roles": roles,
            }
        except Exception:
            pass

    from am_mcp_core import is_env_action_allowed

    allowed = is_env_action_allowed(env, roles, resource, is_write=is_write)
    return {
        "ok": True,
        "allowed": bool(allowed),
        "backend": "am_mcp_core",
        "env": env,
        "resource": resource,
        "is_write": is_write,
        "roles": roles,
    }


async def mutate_openfga_tuple(
    *,
    action: str,
    user: str,
    relation: str,
    obj: str,
) -> dict[str, Any]:
    if action not in ("write", "delete"):
        return {"ok": False, "error": f"Invalid action {action!r}; must be 'write' or 'delete'"}
    api_url, store_id, headers = _openfga_conn()
    if not api_url or not store_id:
        return {"ok": False, "error": "OPENFGA_API_URL or OPENFGA_STORE_ID not configured"}
    tuple_key = {"user": user.strip(), "relation": relation.strip(), "object": obj.strip()}
    payload = (
        {"writes": {"tuple_keys": [tuple_key]}}
        if action == "write"
        else {"deletes": {"tuple_keys": [tuple_key]}}
    )
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{api_url}/stores/{store_id}/write",
            headers=headers,
            json=payload,
        )
        if resp.status_code >= 400:
            return {"ok": False, "status": resp.status_code, "error": resp.text}
    return {"ok": True, "action": action, "tuple": tuple_key}


def _fallback_plugins_from_registry() -> dict[str, Any]:
    from am_mcp_hub.services.plugin_registry import list_plugins

    out: dict[str, Any] = {}
    for p in list_plugins():
        out[p.id] = {
            "description": f"Connect roles: {', '.join(p.connect_roles)}",
            "upstreams": list(p.upstream_slugs),
            "tool_prefixes": list(p.tool_prefixes),
            "read_tools": list(p.tool_names),
            "write_tools": [],
        }
    return out


def _fallback_roles_from_catalog() -> dict[str, Any]:
    from am_mcp_hub.services.role_catalog import ROLE_CATALOG

    return {name: {} for name in ROLE_CATALOG}


def _fallback_service_accounts() -> dict[str, Any]:
    return {
        "am-dev-agent-svc": {
            "description": "AM Dev Agent autonomous service account",
            "vault_secret": "secret/data/<env>/services/am-dev-agent",
            "roles": {
                "dev": ["service", "team-apps", "team-platform"],
                "preprod": ["service", "team-apps", "team-platform"],
                "prod": ["service", "team-apps", "team-platform"],
            },
        },
        "jarvis-api-svc": {
            "description": "ASRAX Jarvis autonomous service account",
            "vault_secret": "secret/data/<env>/services/jarvis-api",
            "roles": {
                "dev": ["service", "jarvis-operator", "team-platform"],
                "preprod": ["service", "jarvis-approver", "team-platform"],
                "prod": ["service", "jarvis-prod-approver", "team-platform"],
            },
        },
        "am-qa-agents-svc": {
            "description": "AM QA Agents autonomous service account",
            "vault_secret": "secret/data/<env>/services/am-qa-agents",
            "roles": {
                "dev": ["service", "access-qa-portal"],
                "preprod": ["service", "access-qa-portal"],
                "prod": ["service", "access-qa-portal"],
            },
        },
        "am-mkt-agents-svc": {
            "description": "AM Marketing Agents autonomous service account",
            "vault_secret": "secret/data/<env>/services/am-mkt-agents",
            "roles": {
                "dev": ["service", "marketing"],
                "preprod": ["service", "marketing"],
                "prod": ["service", "marketing"],
            },
        },
        "am-support-agent-svc": {
            "description": "AM Support Agent autonomous service account",
            "vault_secret": "secret/data/<env>/services/am-support-agent",
            "roles": {
                "dev": ["service", "access-support"],
                "preprod": ["service", "access-support"],
                "prod": ["service", "access-support"],
            },
        },
    }


def load_rbac_catalogs() -> dict[str, Any]:
    import logging

    roles = load_policy() if load_policy is not None else _fallback_roles_from_catalog()
    service_accounts = _load_yaml_section("service-accounts.yaml", "service_accounts") or _fallback_service_accounts()
    plugins: dict[str, Any] = {}
    try:
        from am_platform_security.service_schema import load_all_services

        for sid, spec in load_all_services().items():
            plugins[sid] = {
                "description": spec.description,
                "upstreams": [u.slug for u in spec.upstreams],
                "tool_prefixes": list(spec.tool_prefixes),
                "read_tools": [t.name for t in spec.tools if t.mode == "read"],
                "write_tools": [t.name for t in spec.tools if t.mode in ("create", "write")],
            }
    except Exception as exc:
        logging.getLogger(__name__).warning("Falling back from services/*.yaml: %s", exc)
        plugins = _load_yaml_section("tools-catalog.yaml", "plugins") or _fallback_plugins_from_registry()
    return {
        "roles": roles,
        "service_accounts": service_accounts,
        "plugins": plugins,
    }
