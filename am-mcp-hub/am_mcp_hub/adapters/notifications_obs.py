"""Notifications (Novu, am-engage) and Observability (Tempo) domain adapters."""

from __future__ import annotations

from typing import Any

from am_mcp_hub.adapters._http_bridge import domain_tool, rest_json

_NOTIF_READ = ("team-apps", "am-ops", "am-admin")
_NOTIF_WRITE = ("am-ops", "am-admin")
_OBS_READ = ("access-grafana-viewer", "team-platform", "am-ops", "am-admin")


def build_notifications_and_tempo_tools() -> list[dict[str, Any]]:
    async def novu_list_workflows(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "NOVU_API_URL",
            "/v1/workflows",
            default_base_url="https://api.novu.co",
            token_env="NOVU_API_KEY",
            auth_scheme="ApiKey",
            params={"page": args.get("page", 0), "limit": args.get("limit", 20)},
        )

    async def novu_trigger(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "POST",
            "NOVU_API_URL",
            "/v1/events/trigger",
            default_base_url="https://api.novu.co",
            token_env="NOVU_API_KEY",
            auth_scheme="ApiKey",
            json_body={
                "name": args.get("workflow_id"),
                "to": args.get("to"),
                "payload": args.get("payload") or {},
            },
        )

    async def novu_subscriber_get(args: dict[str, Any]) -> dict[str, Any]:
        sub_id = str(args.get("subscriber_id") or "").strip()
        if not sub_id:
            return {"ok": False, "error": "subscriber_id is required"}
        return await rest_json(
            "GET",
            "NOVU_API_URL",
            f"/v1/subscribers/{sub_id}",
            default_base_url="https://api.novu.co",
            token_env="NOVU_API_KEY",
            auth_scheme="ApiKey",
        )

    async def engage_campaigns(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "AM_ENGAGE_URL", "/api/campaigns", token_env="AM_ENGAGE_API_KEY")

    async def tempo_search_traces(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "TEMPO_URL",
            "/api/search",
            default_base_url="http://tempo.observability.svc.cluster.local:3200",
            params={"q": args.get("query", "{}"), "limit": args.get("limit", 20)},
        )

    async def tempo_get_trace(args: dict[str, Any]) -> dict[str, Any]:
        trace_id = str(args.get("trace_id") or "").strip()
        if not trace_id:
            return {"ok": False, "error": "trace_id is required"}
        return await rest_json(
            "GET",
            "TEMPO_URL",
            f"/api/traces/{trace_id}",
            default_base_url="http://tempo.observability.svc.cluster.local:3200",
        )

    return [
        domain_tool(
            "novu_list_workflows",
            "List Novu notification workflows",
            novu_list_workflows,
            {"page": {"type": "integer"}, "limit": {"type": "integer"}},
            plugin="notifications",
            required_roles=_NOTIF_READ,
        ),
        domain_tool(
            "novu_subscriber_get",
            "Get a Novu subscriber profile by subscriber_id",
            novu_subscriber_get,
            {"subscriber_id": {"type": "string"}},
            plugin="notifications",
            required_roles=_NOTIF_READ,
        ),
        domain_tool(
            "novu_trigger",
            "Trigger a Novu notification event",
            novu_trigger,
            {
                "workflow_id": {"type": "string"},
                "to": {"type": "object"},
                "payload": {"type": "object"},
            },
            plugin="notifications",
            required_roles=_NOTIF_WRITE,
            is_write=True,
        ),
        domain_tool(
            "engage_campaigns",
            "List AM Engage notification campaigns",
            engage_campaigns,
            plugin="notifications",
            required_roles=_NOTIF_READ,
        ),
        domain_tool(
            "tempo_search_traces",
            "Search distributed traces in Grafana Tempo via TraceQL",
            tempo_search_traces,
            {"query": {"type": "string"}, "limit": {"type": "integer"}},
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "tempo_get_trace",
            "Fetch a full trace by trace_id from Grafana Tempo",
            tempo_get_trace,
            {"trace_id": {"type": "string"}},
            plugin="observability",
            required_roles=_OBS_READ,
        ),
    ]
