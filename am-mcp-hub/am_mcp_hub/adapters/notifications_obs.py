"""Notifications (Novu, am-engage) and Observability (Tempo, Grafana, Loki, Prometheus, Langfuse) adapters."""

from __future__ import annotations

import base64
import os
from typing import Any

from am_mcp_hub.adapters._http_bridge import domain_tool, rest_json

_NOTIF_READ = ("team-apps", "am-ops", "am-admin")
_NOTIF_WRITE = ("am-ops", "am-admin")
_OBS_READ = ("access-grafana-viewer", "access-grafana-editor", "access-grafana-admin", "team-platform", "am-ops", "am-admin")


def _langfuse_headers() -> dict[str, str]:
    pk = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    sk = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    if not (pk and sk):
        return {}
    token = base64.b64encode(f"{pk}:{sk}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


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

    async def tempo_health(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "TEMPO_URL", "/ready", default_base_url="http://tempo.observability.svc.cluster.local:3200")

    async def tempo_list_tags(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "TEMPO_URL", "/api/v2/search/tags", default_base_url="http://tempo.observability.svc.cluster.local:3200")

    async def tempo_tag_values(args: dict[str, Any]) -> dict[str, Any]:
        tag = str(args.get("tag") or "").strip()
        if not tag:
            return {"ok": False, "error": "tag is required"}
        return await rest_json("GET", "TEMPO_URL", f"/api/v2/search/tag/{tag}/values", default_base_url="http://tempo.observability.svc.cluster.local:3200")

    async def tempo_metrics_query(args: dict[str, Any]) -> dict[str, Any]:
        q = str(args.get("query") or "").strip()
        if not q:
            return {"ok": False, "error": "query (TraceQL metrics) is required"}
        return await rest_json("GET", "TEMPO_URL", "/api/metrics/query_range", default_base_url="http://tempo.observability.svc.cluster.local:3200", params={"q": q})

    async def grafana_list_dashboards(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "GRAFANA_URL",
            "/api/search",
            token_env="GRAFANA_SERVICE_ACCOUNT_TOKEN",
            params={"type": "dash-db", "query": args.get("query", ""), "limit": args.get("limit", 50)},
        )

    async def grafana_get_dashboard(args: dict[str, Any]) -> dict[str, Any]:
        uid = str(args.get("uid") or "").strip()
        if not uid:
            return {"ok": False, "error": "uid is required"}
        return await rest_json(
            "GET",
            "GRAFANA_URL",
            f"/api/dashboards/uid/{uid}",
            token_env="GRAFANA_SERVICE_ACCOUNT_TOKEN",
        )

    async def grafana_list_datasources(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "GRAFANA_URL",
            "/api/datasources",
            token_env="GRAFANA_SERVICE_ACCOUNT_TOKEN",
        )

    async def grafana_list_alerts(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "GRAFANA_URL",
            "/api/v1/provisioning/alert-rules",
            token_env="GRAFANA_SERVICE_ACCOUNT_TOKEN",
        )

    async def grafana_query_logs(args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip()
        if not query:
            return {"ok": False, "error": "query (LogQL) is required"}
        params: dict[str, Any] = {"query": query, "limit": args.get("limit", 100)}
        for k in ("start", "end", "direction"):
            if args.get(k) is not None:
                params[k] = args[k]
        ds_uid = str(args.get("datasource_uid") or "").strip()
        if ds_uid:
            return await rest_json(
                "GET",
                "GRAFANA_URL",
                f"/api/datasources/proxy/uid/{ds_uid}/loki/api/v1/query_range",
                token_env="GRAFANA_SERVICE_ACCOUNT_TOKEN",
                params=params,
            )
        return await rest_json(
            "GET",
            "LOKI_URL",
            "/loki/api/v1/query_range",
            default_base_url="http://loki.observability.svc.cluster.local:3100",
            params=params,
        )

    async def grafana_query_metrics(args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip()
        if not query:
            return {"ok": False, "error": "query (PromQL) is required"}
        ds_uid = str(args.get("datasource_uid") or "").strip()
        params: dict[str, Any] = {"query": query}
        for k in ("start", "end", "step"):
            if args.get(k) is not None:
                params[k] = args[k]
        endpoint = "query_range" if ("start" in params and "end" in params) else "query"
        if ds_uid:
            return await rest_json(
                "GET",
                "GRAFANA_URL",
                f"/api/datasources/proxy/uid/{ds_uid}/api/v1/{endpoint}",
                token_env="GRAFANA_SERVICE_ACCOUNT_TOKEN",
                params=params,
            )
        return await rest_json(
            "GET",
            "PROMETHEUS_URL",
            f"/api/v1/{endpoint}",
            default_base_url="http://prometheus-server.observability.svc.cluster.local:80",
            params=params,
        )

    async def prometheus_query(args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip()
        if not query:
            return {"ok": False, "error": "query (PromQL) is required"}
        return await rest_json(
            "GET",
            "PROMETHEUS_URL",
            "/api/v1/query",
            default_base_url="http://prometheus-server.observability.svc.cluster.local:80",
            params={"query": query},
        )

    async def prometheus_query_range(args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip()
        if not query:
            return {"ok": False, "error": "query (PromQL) is required"}
        return await rest_json(
            "GET",
            "PROMETHEUS_URL",
            "/api/v1/query_range",
            default_base_url="http://prometheus-server.observability.svc.cluster.local:80",
            params={
                "query": query,
                "start": args.get("start"),
                "end": args.get("end"),
                "step": args.get("step", "60s"),
            },
        )

    async def prometheus_alerts(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "PROMETHEUS_URL",
            "/api/v1/alerts",
            default_base_url="http://prometheus-server.observability.svc.cluster.local:80",
        )

    async def prometheus_targets(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "PROMETHEUS_URL",
            "/api/v1/targets",
            default_base_url="http://prometheus-server.observability.svc.cluster.local:80",
        )

    async def langfuse_list_traces(args: dict[str, Any]) -> dict[str, Any]:
        params = {k: args[k] for k in ("limit", "page", "name", "userId", "tags") if args.get(k) is not None}
        return await rest_json(
            "GET",
            "LANGFUSE_BASE_URL",
            "/api/public/traces",
            extra_headers=_langfuse_headers(),
            params=params,
        )

    async def langfuse_get_trace(args: dict[str, Any]) -> dict[str, Any]:
        tid = str(args.get("trace_id") or "").strip()
        if not tid:
            return {"ok": False, "error": "trace_id is required"}
        return await rest_json(
            "GET",
            "LANGFUSE_BASE_URL",
            f"/api/public/traces/{tid}",
            extra_headers=_langfuse_headers(),
        )

    async def langfuse_list_observations(args: dict[str, Any]) -> dict[str, Any]:
        params = {k: args[k] for k in ("traceId", "type", "limit", "page") if args.get(k) is not None}
        return await rest_json(
            "GET",
            "LANGFUSE_BASE_URL",
            "/api/public/observations",
            extra_headers=_langfuse_headers(),
            params=params,
        )

    async def langfuse_list_prompts(args: dict[str, Any]) -> dict[str, Any]:
        params = {k: args[k] for k in ("limit", "page", "name") if args.get(k) is not None}
        return await rest_json(
            "GET",
            "LANGFUSE_BASE_URL",
            "/api/public/v2/prompts",
            extra_headers=_langfuse_headers(),
            params=params,
        )

    async def langfuse_list_scores(args: dict[str, Any]) -> dict[str, Any]:
        params = {k: args[k] for k in ("limit", "page", "name") if args.get(k) is not None}
        return await rest_json(
            "GET",
            "LANGFUSE_BASE_URL",
            "/api/public/scores",
            extra_headers=_langfuse_headers(),
            params=params,
        )

    async def grafana_save_dashboard(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("POST", "GRAFANA_URL", "/api/dashboards/db", token_env="GRAFANA_SERVICE_ACCOUNT_TOKEN", json_body=args)

    async def grafana_delete_dashboard(args: dict[str, Any]) -> dict[str, Any]:
        uid = str(args.get("uid") or "").strip()
        if not uid:
            return {"ok": False, "error": "uid is required"}
        return await rest_json("DELETE", "GRAFANA_URL", f"/api/dashboards/uid/{uid}", token_env="GRAFANA_SERVICE_ACCOUNT_TOKEN")

    async def grafana_list_folders(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "GRAFANA_URL", "/api/folders", token_env="GRAFANA_SERVICE_ACCOUNT_TOKEN")

    async def grafana_create_annotation(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("POST", "GRAFANA_URL", "/api/annotations", token_env="GRAFANA_SERVICE_ACCOUNT_TOKEN", json_body=args)

    async def prometheus_rules(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "PROMETHEUS_URL", "/api/v1/rules", default_base_url="http://prometheus-server.observability.svc.cluster.local:80")

    async def prometheus_labels(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "PROMETHEUS_URL", "/api/v1/labels", default_base_url="http://prometheus-server.observability.svc.cluster.local:80")

    async def prometheus_series(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "PROMETHEUS_URL", "/api/v1/series", default_base_url="http://prometheus-server.observability.svc.cluster.local:80", params={"match[]": args.get("match", "{}")})

    async def langfuse_get_observation(args: dict[str, Any]) -> dict[str, Any]:
        oid = str(args.get("observation_id") or "").strip()
        if not oid:
            return {"ok": False, "error": "observation_id is required"}
        return await rest_json("GET", "LANGFUSE_BASE_URL", f"/api/public/observations/{oid}", extra_headers=_langfuse_headers())

    async def langfuse_list_sessions(args: dict[str, Any]) -> dict[str, Any]:
        params = {k: args[k] for k in ("limit", "page") if args.get(k) is not None}
        return await rest_json("GET", "LANGFUSE_BASE_URL", "/api/public/sessions", extra_headers=_langfuse_headers(), params=params)

    async def langfuse_create_prompt(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("POST", "LANGFUSE_BASE_URL", "/api/public/v2/prompts", extra_headers=_langfuse_headers(), json_body=args)

    async def langfuse_create_score(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("POST", "LANGFUSE_BASE_URL", "/api/public/scores", extra_headers=_langfuse_headers(), json_body=args)

    async def langfuse_list_datasets(args: dict[str, Any]) -> dict[str, Any]:
        params = {k: args[k] for k in ("limit", "page") if args.get(k) is not None}
        return await rest_json("GET", "LANGFUSE_BASE_URL", "/api/public/v2/datasets", extra_headers=_langfuse_headers(), params=params)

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
        domain_tool("tempo_health", "Check Grafana Tempo readiness/status", tempo_health, plugin="observability", required_roles=_OBS_READ),
        domain_tool("tempo_list_tags", "List available span/resource tag names in Tempo", tempo_list_tags, plugin="observability", required_roles=_OBS_READ),
        domain_tool("tempo_tag_values", "List values for a Tempo tag name", tempo_tag_values, {"tag": {"type": "string"}}, plugin="observability", required_roles=_OBS_READ),
        domain_tool("tempo_metrics_query", "Run a TraceQL metrics query against Tempo", tempo_metrics_query, {"query": {"type": "string"}}, plugin="observability", required_roles=_OBS_READ),
        domain_tool(
            "grafana_list_dashboards",
            "Search/list Grafana dashboards",
            grafana_list_dashboards,
            {"query": {"type": "string"}, "limit": {"type": "integer"}},
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "grafana_get_dashboard",
            "Get a Grafana dashboard JSON by uid",
            grafana_get_dashboard,
            {"uid": {"type": "string"}},
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "grafana_list_datasources",
            "List configured Grafana datasources (Loki, Prometheus, Tempo)",
            grafana_list_datasources,
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "grafana_list_alerts",
            "List Grafana alert rules",
            grafana_list_alerts,
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "grafana_query_logs",
            "Query Loki logs via Grafana datasource proxy or LOKI_URL using LogQL",
            grafana_query_logs,
            {
                "query": {"type": "string"},
                "datasource_uid": {"type": "string"},
                "limit": {"type": "integer"},
                "start": {"type": "string"},
                "end": {"type": "string"},
            },
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "grafana_query_metrics",
            "Query PromQL metrics via Grafana datasource proxy or PROMETHEUS_URL",
            grafana_query_metrics,
            {
                "query": {"type": "string"},
                "datasource_uid": {"type": "string"},
                "start": {"type": "string"},
                "end": {"type": "string"},
                "step": {"type": "string"},
            },
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "prometheus_query",
            "Execute an instant PromQL query against Prometheus",
            prometheus_query,
            {"query": {"type": "string"}},
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "prometheus_query_range",
            "Execute a range PromQL query against Prometheus",
            prometheus_query_range,
            {"query": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"}, "step": {"type": "string"}},
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "prometheus_alerts",
            "List active Prometheus alerts",
            prometheus_alerts,
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "prometheus_targets",
            "List Prometheus scrape targets and health",
            prometheus_targets,
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "langfuse_list_traces",
            "List LLM traces from Langfuse",
            langfuse_list_traces,
            {"limit": {"type": "integer"}, "page": {"type": "integer"}, "name": {"type": "string"}, "userId": {"type": "string"}},
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "langfuse_get_trace",
            "Get a full Langfuse trace by trace_id",
            langfuse_get_trace,
            {"trace_id": {"type": "string"}},
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "langfuse_list_observations",
            "List Langfuse spans/generations/observations",
            langfuse_list_observations,
            {"traceId": {"type": "string"}, "type": {"type": "string"}, "limit": {"type": "integer"}},
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "langfuse_list_prompts",
            "List managed prompts in Langfuse",
            langfuse_list_prompts,
            {"limit": {"type": "integer"}, "page": {"type": "integer"}, "name": {"type": "string"}},
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool(
            "langfuse_list_scores",
            "List evaluation scores in Langfuse",
            langfuse_list_scores,
            {"limit": {"type": "integer"}, "page": {"type": "integer"}, "name": {"type": "string"}},
            plugin="observability",
            required_roles=_OBS_READ,
        ),
        domain_tool("grafana_save_dashboard", "Create or update a Grafana dashboard", grafana_save_dashboard, {"dashboard": {"type": "object"}}, plugin="observability", required_roles=("access-grafana-editor", "access-grafana-admin", "am-ops", "am-admin"), is_write=True),
        domain_tool("grafana_delete_dashboard", "Delete a Grafana dashboard by UID", grafana_delete_dashboard, {"uid": {"type": "string"}}, plugin="observability", required_roles=("access-grafana-admin", "am-ops", "am-admin"), is_write=True),
        domain_tool("grafana_list_folders", "List Grafana folders", grafana_list_folders, plugin="observability", required_roles=_OBS_READ),
        domain_tool("grafana_create_annotation", "Create a Grafana annotation", grafana_create_annotation, {"text": {"type": "string"}, "tags": {"type": "array"}}, plugin="observability", required_roles=("access-grafana-editor", "access-grafana-admin", "am-ops", "am-admin"), is_write=True),
        domain_tool("prometheus_rules", "List Prometheus alerting & recording rules", prometheus_rules, plugin="observability", required_roles=_OBS_READ),
        domain_tool("prometheus_labels", "List Prometheus metric label names", prometheus_labels, plugin="observability", required_roles=_OBS_READ),
        domain_tool("prometheus_series", "Find Prometheus time series by label matcher", prometheus_series, {"match": {"type": "string"}}, plugin="observability", required_roles=_OBS_READ),
        domain_tool("langfuse_get_observation", "Get a single Langfuse observation/span", langfuse_get_observation, {"observation_id": {"type": "string"}}, plugin="observability", required_roles=_OBS_READ),
        domain_tool("langfuse_list_sessions", "List Langfuse sessions", langfuse_list_sessions, {"limit": {"type": "integer"}, "page": {"type": "integer"}}, plugin="observability", required_roles=_OBS_READ),
        domain_tool("langfuse_create_prompt", "Create a prompt version in Langfuse", langfuse_create_prompt, {"name": {"type": "string"}, "prompt": {"type": "string"}}, plugin="observability", required_roles=("team-apps", "team-platform", "am-ops", "am-admin"), is_write=True),
        domain_tool("langfuse_create_score", "Post an evaluation score in Langfuse", langfuse_create_score, {"traceId": {"type": "string"}, "name": {"type": "string"}, "value": {"type": "number"}}, plugin="observability", required_roles=("team-apps", "team-platform", "am-ops", "am-admin"), is_write=True),
        domain_tool("langfuse_list_datasets", "List Langfuse evaluation datasets", langfuse_list_datasets, {"limit": {"type": "integer"}, "page": {"type": "integer"}}, plugin="observability", required_roles=_OBS_READ),
    ]
