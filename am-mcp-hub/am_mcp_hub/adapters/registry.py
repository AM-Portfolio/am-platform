"""Tool adapters: return MCP tool definitions + call handlers. Secrets via env/Vault path metadata only."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

import httpx
from am_mcp_core import is_env_action_allowed

from am_mcp_hub.core.config import get_settings
from am_mcp_hub.adapters.upstream_mcp import build_upstream_tools
from am_mcp_hub.services import local_creds
from am_mcp_hub.services.auth import AuthContext, is_platform_admin
from am_mcp_hub.services.catalog import EnabledIntegration
from am_mcp_hub.services.plugin_registry import list_plugins
from am_mcp_hub.services.role_catalog import ROLE_AM_ADMIN, canonicalize_roles

_STAFF_READ = ("am-user", "am-viewer", "team-platform", "team-apps", "am-ops", "am-admin")
_DEV_WRITE = ("team-apps", "am-ops", "am-admin")
_OPS = ("am-ops", "team-platform", "am-admin")
_QA = ("access-qa-portal", "am-ops", "am-admin")

ToolHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


def is_tool_allowed(
    ctx: AuthContext,
    tool: dict[str, Any],
    *,
    env: str | None = None,
) -> bool:
    """Default-deny per-env RBAC + scope check for MCP tools."""
    required_scope = str(tool.get("required_scope") or "mcp:tools")
    if required_scope not in ctx.scopes:
        return False
    if is_platform_admin(ctx):
        return True
    active_env = env or get_settings().app_env
    plugin = str(tool.get("plugin") or "platform")
    is_write = required_scope in ("mcp:write", "mcp:create") or bool(tool.get("is_write"))
    user_roles = set(canonicalize_roles(ctx.roles))
    # Live users (am-user only) are strictly isolated to prod finance (am-fin-agent), even for public tools.
    if user_roles == {"am-user"} and not (active_env == "prod" and plugin == "finance"):
        return False
    visibility = str(tool.get("visibility") or "internal")
    if visibility == "public":
        return True
    required_roles = tuple(tool.get("required_roles") or (ROLE_AM_ADMIN,))
    required_norm = set(canonicalize_roles(required_roles))
    if not (user_roles & required_norm):
        return False
    return is_env_action_allowed(active_env, user_roles, plugin, is_write=is_write)


def _tool(
    name: str,
    description: str,
    handler: ToolHandler,
    properties: dict[str, Any] | None = None,
    *,
    visibility: str = "internal",
    required_roles: tuple[str, ...] = (ROLE_AM_ADMIN,),
    required_scope: str = "mcp:tools",
    plugin: str = "platform",
) -> dict[str, Any]:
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
        "required_scope": required_scope,
        "plugin": plugin,
    }


async def build_tools(
    enabled: list[EnabledIntegration],
    *,
    user_token: str | None = None,
) -> list[dict[str, Any]]:
    settings = get_settings()
    tools: list[dict[str, Any]] = []

    async def hub_status(_: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "enabled": [i.slug for i in enabled],
            "vault_refs": {
                i.slug: ("set" if i.vault_path else "missing") for i in enabled
            },
        }

    async def plugin_status(_: dict[str, Any]) -> dict[str, Any]:
        plugins = []
        for spec in list_plugins():
            plugins.append(
                {
                    "id": spec.id,
                    "enabled": spec.enabled,
                    "host_slugs": list(spec.host_slugs),
                    "upstream_slugs": list(spec.upstream_slugs),
                }
            )
        return {"ok": True, "plugins": plugins}

    tools.append(
        _tool(
            "hub_status",
            "List enabled AM MCP Hub integrations and whether Vault refs are set (no secret values)",
            hub_status,
            required_roles=_STAFF_READ,
            required_scope="mcp:read",
            plugin="platform",
        )
    )
    tools.append(
        _tool(
            "plugin_status",
            "List domain MCP plugins and mapped host/upstream slugs (configuration status)",
            plugin_status,
            required_roles=_STAFF_READ,
            required_scope="mcp:read",
            plugin="platform",
        )
    )

    from am_mcp_hub.services import laptop_catalog as catalog

    async def catalog_overview(_: dict[str, Any]) -> dict[str, Any]:
        return catalog.catalog_overview(settings)

    async def list_skills(_: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "skills": catalog.list_skills(settings)}

    async def get_skill(args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name") or "").strip()
        if not name:
            return {"ok": False, "error": "name is required"}
        got = catalog.get_skill(settings, name)
        if got is None:
            return {"ok": False, "error": f"skill not found: {name}"}
        return {"ok": True, **got}

    async def list_agents(_: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "agents": catalog.list_agents(settings)}

    async def get_agent(args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name") or args.get("rel") or "").strip()
        if not name:
            return {"ok": False, "error": "name or rel is required"}
        got = catalog.get_agent(settings, name)
        if got is None:
            return {"ok": False, "error": f"agent not found: {name}"}
        return {"ok": True, **got}

    async def list_rules(_: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "rules": catalog.list_rules(settings)}

    async def list_mcp_launchers(_: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "launchers": catalog.list_mcp_launchers(settings)}

    tools.extend(
        [
            _tool(
                "catalog_overview",
                "Counts and names for mounted asrax skills, agents, rules, and MCP launchers",
                catalog_overview,
                required_roles=_STAFF_READ,
                required_scope="mcp:read",
                plugin="platform",
            ),
            _tool(
                "list_skills",
                "List all SKILL.md entries from ~/.asrax and ~/.am (Docker mount)",
                list_skills,
                required_roles=_STAFF_READ,
                required_scope="mcp:read",
                plugin="platform",
            ),
            _tool(
                "get_skill",
                "Read full skill markdown + frontmatter by name",
                get_skill,
                {"name": {"type": "string", "description": "Skill folder / frontmatter name"}},
                required_roles=_STAFF_READ,
                required_scope="mcp:read",
                plugin="platform",
            ),
            _tool(
                "list_agents",
                "List agent markdown files from mounted asrax homes",
                list_agents,
                required_roles=_STAFF_READ,
                required_scope="mcp:read",
                plugin="platform",
            ),
            _tool(
                "get_agent",
                "Read one agent file by name or relative path",
                get_agent,
                {"name": {"type": "string"}, "rel": {"type": "string"}},
                required_roles=_STAFF_READ,
                required_scope="mcp:read",
                plugin="platform",
            ),
            _tool(
                "list_rules",
                "List Cursor rules (.mdc/.md) from mounted asrax homes",
                list_rules,
                required_roles=_DEV_WRITE,
                plugin="platform",
            ),
            _tool(
                "list_mcp_launchers",
                "List host *-mcp.cmd / .ps1 launchers (metadata; run on host or via am ai inspect)",
                list_mcp_launchers,
                required_roles=_DEV_WRITE,
                plugin="platform",
            ),
        ]
    )

    from am_mcp_hub.services import task_queue as tasks

    async def task_list(_: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "tasks": tasks.list_tasks(settings)}

    async def task_get(args: dict[str, Any]) -> dict[str, Any]:
        tid = str(args.get("task_id") or "").strip()
        if not tid:
            return {"ok": False, "error": "task_id is required"}
        try:
            return {"ok": True, "task": tasks.get_task(settings, tid)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    async def task_claim(args: dict[str, Any]) -> dict[str, Any]:
        tid = str(args.get("task_id") or "").strip()
        phase = str(args.get("phase") or "develop").strip()
        if not tid:
            return {"ok": False, "error": "task_id is required"}
        try:
            return tasks.claim_task(settings, tid, phase=phase)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    async def task_add_step(args: dict[str, Any]) -> dict[str, Any]:
        tid = str(args.get("task_id") or "").strip()
        title = str(args.get("title") or "").strip()
        if not tid or not title:
            return {"ok": False, "error": "task_id and title are required"}
        ok_raw = args.get("ok")
        ok = None if ok_raw is None else bool(ok_raw)
        try:
            return tasks.add_step(
                settings,
                tid,
                kind=str(args.get("kind") or "note"),
                title=title,
                detail=str(args.get("detail") or ""),
                tool_name=str(args.get("tool_name") or ""),
                ok=ok,
                provider_kind=str(args.get("provider_kind") or "ide"),
            )
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    async def task_set_analysis(args: dict[str, Any]) -> dict[str, Any]:
        tid = str(args.get("task_id") or "").strip()
        if not tid:
            return {"ok": False, "error": "task_id is required"}
        try:
            return {
                "ok": True,
                "task": tasks.set_analysis(
                    settings,
                    tid,
                    suggested_agent=str(args.get("suggested_agent") or ""),
                    suggested_profile=str(args.get("suggested_profile") or ""),
                    rationale=str(args.get("rationale") or ""),
                ),
            }
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    async def task_complete_phase(args: dict[str, Any]) -> dict[str, Any]:
        tid = str(args.get("task_id") or "").strip()
        phase = str(args.get("phase") or "").strip()
        if not tid or not phase:
            return {"ok": False, "error": "task_id and phase are required"}
        try:
            return {
                "ok": True,
                "task": tasks.complete_phase(
                    settings,
                    tid,
                    phase=phase,
                    ok=bool(args.get("ok", True)),
                    summary=str(args.get("summary") or ""),
                ),
            }
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    async def task_complete(args: dict[str, Any]) -> dict[str, Any]:
        tid = str(args.get("task_id") or "").strip()
        if not tid:
            return {"ok": False, "error": "task_id is required"}
        try:
            return {
                "ok": True,
                "task": tasks.complete_task(
                    settings,
                    tid,
                    summary=str(args.get("summary") or ""),
                    ok=bool(args.get("ok", True)),
                ),
            }
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    tools.extend(
        [
            _tool(
                "task_list",
                "List asrax work tasks",
                task_list,
                required_roles=_DEV_WRITE,
                required_scope="mcp:read",
                plugin="platform",
            ),
            _tool(
                "task_get",
                "Get one task by id",
                task_get,
                {"task_id": {"type": "string"}},
                required_roles=_DEV_WRITE,
                required_scope="mcp:read",
                plugin="platform",
            ),
            _tool(
                "task_claim",
                "Claim a task phase for IDE work",
                task_claim,
                {"task_id": {"type": "string"}, "phase": {"type": "string"}},
                required_roles=_DEV_WRITE,
                plugin="platform",
            ),
            _tool(
                "task_add_step",
                "Append a timeline step (tools/notes/results)",
                task_add_step,
                {
                    "task_id": {"type": "string"},
                    "kind": {"type": "string"},
                    "title": {"type": "string"},
                    "detail": {"type": "string"},
                    "tool_name": {"type": "string"},
                    "ok": {"type": "boolean"},
                },
                required_roles=_DEV_WRITE,
                plugin="platform",
            ),
            _tool(
                "task_set_analysis",
                "Update analysis suggestion on a task",
                task_set_analysis,
                {
                    "task_id": {"type": "string"},
                    "suggested_agent": {"type": "string"},
                    "suggested_profile": {"type": "string"},
                    "rationale": {"type": "string"},
                },
                required_roles=_DEV_WRITE,
                plugin="platform",
            ),
            _tool(
                "task_complete_phase",
                "Mark analyze/develop/review/test/report phase complete",
                task_complete_phase,
                {
                    "task_id": {"type": "string"},
                    "phase": {"type": "string"},
                    "ok": {"type": "boolean"},
                    "summary": {"type": "string"},
                },
                required_roles=_DEV_WRITE,
                plugin="platform",
            ),
            _tool(
                "task_complete",
                "Mark entire task done or failed",
                task_complete,
                {
                    "task_id": {"type": "string"},
                    "ok": {"type": "boolean"},
                    "summary": {"type": "string"},
                },
                required_roles=_DEV_WRITE,
                plugin="platform",
            ),
        ]
    )

    for integ in enabled:
        slug = integ.slug
        if integ.adapter_type == "github":

            async def github_whoami(
                args: dict[str, Any], _slug=slug, _path=integ.vault_path
            ) -> dict[str, Any]:
                token = (args.get("token") or "").strip()
                if not token:
                    token = local_creds.resolve_env_secret(
                        "GITHUB_TOKEN",
                        "GITHUB_PERSONAL_ACCESS_TOKEN",
                    )
                if not token:
                    return {
                        "ok": False,
                        "error": "No GitHub token: set GITHUB_TOKEN in ~/.asrax/credentials.env, pass token in args, or set org vault_path",
                        "vault_path": _path,
                        "integration": _slug,
                    }
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.get(
                        "https://api.github.com/user",
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Accept": "application/vnd.github+json",
                            "User-Agent": "am-mcp-hub",
                        },
                    )
                    return {"ok": resp.status_code < 300, "status": resp.status_code, "body": resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text}

            tools.append(
                _tool(
                    "github_whoami",
                    "GitHub /user (uses local GITHUB_TOKEN when token arg omitted)",
                    github_whoami,
                    {"token": {"type": "string"}},
                    required_roles=_DEV_WRITE,
                    plugin="developer",
                )
            )

        elif integ.adapter_type == "vault":

            async def vault_health(_: dict[str, Any]) -> dict[str, Any]:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(f"{settings.vault_addr.rstrip('/')}/v1/sys/health")
                    return {"ok": resp.status_code < 500, "status": resp.status_code, "body": resp.json()}

            tools.append(
                _tool(
                    "vault_health",
                    f"Vault sys/health against {settings.vault_addr} (no secret values)",
                    vault_health,
                    required_roles=_OPS,
                    required_scope="mcp:read",
                    plugin="platform",
                )
            )

        elif integ.adapter_type == "litellm":

            async def litellm_models(
                args: dict[str, Any], _path=integ.vault_path
            ) -> dict[str, Any]:
                key = (args.get("master_key") or "").strip()
                headers = {"Accept": "application/json"}
                if key:
                    headers["Authorization"] = f"Bearer {key}"
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.get(
                        f"{settings.litellm_url.rstrip('/')}/v1/models",
                        headers=headers,
                    )
                    data: Any
                    try:
                        data = resp.json()
                    except Exception:
                        data = resp.text
                    return {
                        "ok": resp.status_code < 300,
                        "status": resp.status_code,
                        "vault_path": _path,
                        "body": data,
                    }

            tools.append(
                _tool(
                    "litellm_list_models",
                    f"List models from {settings.litellm_url}",
                    litellm_models,
                    {"master_key": {"type": "string"}},
                    required_roles=_OPS,
                    required_scope="mcp:read",
                    plugin="platform",
                )
            )

        elif integ.adapter_type == "qa_agent":

            async def qa_health(_: dict[str, Any]) -> dict[str, Any]:
                base = settings.qa_agent_base_url.rstrip("/")
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(f"{base}/health")
                    return {"ok": resp.status_code < 500, "status": resp.status_code, "url": f"{base}/health", "body": resp.text[:2000]}

            tools.append(
                _tool(
                    "qa_agent_health",
                    "QA agent health endpoint",
                    qa_health,
                    required_roles=_QA,
                    required_scope="mcp:read",
                    plugin="developer",
                )
            )

        elif integ.adapter_type == "tool_agent":

            async def tool_health(_: dict[str, Any]) -> dict[str, Any]:
                base = settings.tool_agent_base_url.rstrip("/")
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(f"{base}/health")
                    return {"ok": resp.status_code < 500, "status": resp.status_code, "url": f"{base}/health", "body": resp.text[:2000]}

            tools.append(
                _tool(
                    "tool_agent_health",
                    "Tool agent health endpoint",
                    tool_health,
                    required_roles=_DEV_WRITE,
                    required_scope="mcp:read",
                    plugin="developer",
                )
            )

        elif integ.adapter_type == "grafana":

            async def grafana_health(_: dict[str, Any]) -> dict[str, Any]:
                base = settings.grafana_url.rstrip("/")
                url = f"{base}/api/health"
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(url)
                    body: Any
                    try:
                        body = resp.json()
                    except Exception:
                        body = resp.text[:2000]
                    return {"ok": resp.status_code < 500, "status": resp.status_code, "url": url, "body": body}

            tools.append(
                _tool(
                    "grafana_health",
                    f"Grafana /api/health against {settings.grafana_url}",
                    grafana_health,
                    required_roles=_OPS,
                    required_scope="mcp:read",
                    plugin="observability",
                )
            )

        elif integ.adapter_type == "prometheus":

            async def prometheus_health(_: dict[str, Any]) -> dict[str, Any]:
                base = settings.prometheus_url.rstrip("/")
                url = f"{base}/-/healthy"
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(url)
                    return {
                        "ok": resp.status_code < 500,
                        "status": resp.status_code,
                        "url": url,
                        "body": resp.text[:2000],
                    }

            tools.append(
                _tool(
                    "prometheus_health",
                    f"Prometheus /-/healthy against {settings.prometheus_url}",
                    prometheus_health,
                    required_roles=_OPS,
                    required_scope="mcp:read",
                    plugin="observability",
                )
            )

        elif integ.adapter_type == "langfuse":

            async def langfuse_health(_: dict[str, Any]) -> dict[str, Any]:
                base = settings.langfuse_url.rstrip("/")
                url = f"{base}/api/public/health"
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(url)
                    body: Any
                    try:
                        body = resp.json()
                    except Exception:
                        body = resp.text[:2000]
                    return {"ok": resp.status_code < 500, "status": resp.status_code, "url": url, "body": body}

            tools.append(
                _tool(
                    "langfuse_health",
                    f"Langfuse /api/public/health against {settings.langfuse_url}",
                    langfuse_health,
                    required_roles=_OPS,
                    required_scope="mcp:read",
                    plugin="observability",
                )
            )

        elif integ.adapter_type == "argocd":

            async def argocd_version(_: dict[str, Any]) -> dict[str, Any]:
                base = settings.argocd_url.rstrip("/")
                url = f"{base}/api/version"
                async with httpx.AsyncClient(timeout=15.0, verify=False) as client:
                    resp = await client.get(url)
                    body: Any
                    try:
                        body = resp.json()
                    except Exception:
                        body = resp.text[:2000]
                    return {"ok": resp.status_code < 500, "status": resp.status_code, "url": url, "body": body}

            tools.append(
                _tool(
                    "argocd_version",
                    f"Argo CD /api/version against {settings.argocd_url}",
                    argocd_version,
                    required_roles=_OPS,
                    required_scope="mcp:read",
                    plugin="infra",
                )
            )

        elif integ.adapter_type == "minio":

            async def minio_health(_: dict[str, Any]) -> dict[str, Any]:
                base = settings.minio_url.rstrip("/")
                url = f"{base}/minio/health/live"
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(url)
                    return {
                        "ok": resp.status_code < 500,
                        "status": resp.status_code,
                        "url": url,
                        "body": resp.text[:2000],
                    }

            tools.append(
                _tool(
                    "minio_health",
                    f"MinIO /minio/health/live against {settings.minio_url}",
                    minio_health,
                    required_roles=_OPS,
                    required_scope="mcp:read",
                    plugin="infra",
                )
            )

        elif integ.adapter_type == "kafka":

            async def kafka_ping(_: dict[str, Any]) -> dict[str, Any]:
                import asyncio

                raw = (settings.kafka_bootstrap or "").strip()
                host, _, port_s = raw.partition(":")
                port = int(port_s or "9092")
                if not host:
                    return {"ok": False, "error": "KAFKA_BOOTSTRAP unset"}
                try:
                    _reader, writer = await asyncio.wait_for(
                        asyncio.open_connection(host, port),
                        timeout=5.0,
                    )
                    writer.close()
                    try:
                        await writer.wait_closed()
                    except Exception:
                        pass
                    return {"ok": True, "host": host, "port": port, "bootstrap": raw}
                except Exception as exc:
                    return {"ok": False, "host": host, "port": port, "bootstrap": raw, "error": str(exc)}

            tools.append(
                _tool(
                    "kafka_ping",
                    f"TCP ping Kafka bootstrap {settings.kafka_bootstrap}",
                    kafka_ping,
                    required_roles=_OPS,
                    required_scope="mcp:read",
                    plugin="infra",
                )
            )

        elif integ.adapter_type == "google_workspace":
            from am_mcp_hub.adapters.google_workspace import append_google_workspace_tools

            await append_google_workspace_tools(tools, settings=settings, integ=integ)

    from am_mcp_hub.adapters.business_data import build_business_and_data_tools
    from am_mcp_hub.adapters.notifications_obs import build_notifications_and_tempo_tools
    from am_mcp_hub.adapters.ops_infra import build_ops_and_release_tools
    from am_mcp_hub.adapters.workflows_dev import build_workflows_and_dev_tools

    tools.extend(build_notifications_and_tempo_tools())
    tools.extend(build_workflows_and_dev_tools())
    tools.extend(build_ops_and_release_tools())
    tools.extend(build_business_and_data_tools())
    tools.extend(await build_upstream_tools(user_token=user_token))
    return tools
