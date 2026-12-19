"""Workflows (Temporal, n8n) and Developer (Postman, GrowthBook, Bytebase) adapters."""

from __future__ import annotations

from typing import Any

from am_mcp_hub.adapters._http_bridge import domain_tool, rest_json

_WF_READ = ("team-platform", "access-qa-portal", "am-ops", "am-admin")
_WF_WRITE = ("team-platform", "am-ops", "am-admin")
_DEV_READ = ("team-apps", "access-qa-portal", "am-ops", "am-admin")
_DEV_WRITE = ("team-apps", "am-ops", "am-admin")


def build_workflows_and_dev_tools() -> list[dict[str, Any]]:
    async def temporal_list_namespaces(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "TEMPORAL_HTTP_URL", "/api/v1/namespaces")

    async def temporal_describe_namespace(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        return await rest_json("GET", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}")

    async def temporal_create_namespace(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "").strip()
        if not ns:
            return {"ok": False, "error": "namespace is required"}
        return await rest_json(
            "POST",
            "TEMPORAL_HTTP_URL",
            f"/api/v1/namespaces/{ns}",
            json_body={"workflowExecutionRetentionPeriod": str(args.get("retention") or "604800s")},
        )

    async def temporal_pause_schedule(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        sid = str(args.get("schedule_id") or "").strip()
        if not sid:
            return {"ok": False, "error": "schedule_id is required"}
        return await rest_json("POST", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/schedules/{sid}/pause", json_body={"note": str(args.get("note") or "paused via am-mcp-hub")})

    async def temporal_unpause_schedule(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        sid = str(args.get("schedule_id") or "").strip()
        if not sid:
            return {"ok": False, "error": "schedule_id is required"}
        return await rest_json("POST", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/schedules/{sid}/unpause", json_body={"note": str(args.get("note") or "unpaused via am-mcp-hub")})

    async def temporal_list_workflows(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        return await rest_json(
            "GET",
            "TEMPORAL_HTTP_URL",
            f"/api/v1/namespaces/{ns}/workflows",
            params={"query": args.get("query", "")},
        )

    async def temporal_describe_workflow(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        wid = str(args.get("workflow_id") or "").strip()
        if not wid:
            return {"ok": False, "error": "workflow_id is required"}
        params = {"execution.runId": args["run_id"]} if args.get("run_id") else None
        return await rest_json("GET", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/workflows/{wid}", params=params)

    async def temporal_get_workflow_history(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        wid = str(args.get("workflow_id") or "").strip()
        if not wid:
            return {"ok": False, "error": "workflow_id is required"}
        params = {"execution.runId": args["run_id"]} if args.get("run_id") else None
        return await rest_json("GET", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/workflows/{wid}/history", params=params)

    async def temporal_query_workflow(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        wid = str(args.get("workflow_id") or "").strip()
        qtype = str(args.get("query_type") or "").strip()
        if not (wid and qtype):
            return {"ok": False, "error": "workflow_id and query_type are required"}
        return await rest_json(
            "POST",
            "TEMPORAL_HTTP_URL",
            f"/api/v1/namespaces/{ns}/workflows/{wid}/query/{qtype}",
            json_body={"queryArgs": args.get("args") or {}},
        )

    async def temporal_list_schedules(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        return await rest_json(
            "GET",
            "TEMPORAL_HTTP_URL",
            f"/api/v1/namespaces/{ns}/schedules",
            params={"maximumPageSize": args.get("page_size", 50)},
        )

    async def temporal_describe_schedule(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        sid = str(args.get("schedule_id") or "").strip()
        if not sid:
            return {"ok": False, "error": "schedule_id is required"}
        return await rest_json("GET", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/schedules/{sid}")

    async def temporal_start_workflow(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        wid = str(args.get("workflow_id") or "").strip()
        wtype = str(args.get("workflow_type") or "").strip()
        tq = str(args.get("task_queue") or "").strip()
        if not (wid and wtype and tq):
            return {"ok": False, "error": "workflow_id, workflow_type, and task_queue are required"}
        return await rest_json(
            "POST",
            "TEMPORAL_HTTP_URL",
            f"/api/v1/namespaces/{ns}/workflows/{wid}",
            json_body={
                "workflowType": {"name": wtype},
                "taskQueue": {"name": tq},
                "input": args.get("input") or {},
            },
        )

    async def temporal_signal_workflow(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        wid = str(args.get("workflow_id") or "").strip()
        sig = str(args.get("signal_name") or "").strip()
        if not (wid and sig):
            return {"ok": False, "error": "workflow_id and signal_name are required"}
        return await rest_json(
            "POST",
            "TEMPORAL_HTTP_URL",
            f"/api/v1/namespaces/{ns}/workflows/{wid}/signal/{sig}",
            json_body={"input": args.get("input") or {}},
        )

    async def temporal_cancel_workflow(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        wid = str(args.get("workflow_id") or "").strip()
        if not wid:
            return {"ok": False, "error": "workflow_id is required"}
        return await rest_json("POST", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/workflows/{wid}/cancel")

    async def temporal_terminate_workflow(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        wid = str(args.get("workflow_id") or "").strip()
        if not wid:
            return {"ok": False, "error": "workflow_id is required"}
        return await rest_json(
            "POST",
            "TEMPORAL_HTTP_URL",
            f"/api/v1/namespaces/{ns}/workflows/{wid}/terminate",
            json_body={"reason": str(args.get("reason") or "terminated via am-mcp-hub")},
        )

    async def temporal_trigger_schedule(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        sid = str(args.get("schedule_id") or "").strip()
        if not sid:
            return {"ok": False, "error": "schedule_id is required"}
        return await rest_json(
            "POST",
            "TEMPORAL_HTTP_URL",
            f"/api/v1/namespaces/{ns}/schedules/{sid}/trigger",
            json_body={"overlapPolicy": args.get("overlap_policy", "ALLOW_ALL")},
        )

    async def n8n_list_workflows(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "N8N_URL",
            "/api/v1/workflows",
            token_env="N8N_API_KEY",
            auth_scheme="x-n8n-api-key",
        )

    async def n8n_trigger_webhook(args: dict[str, Any]) -> dict[str, Any]:
        path = str(args.get("webhook_path") or "").strip().lstrip("/")
        if not path:
            return {"ok": False, "error": "webhook_path is required"}
        return await rest_json(
            "POST",
            "N8N_URL",
            f"/webhook/{path}",
            json_body=args.get("payload") or {},
        )

    async def postman_list_collections(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "POSTMAN_API_URL",
            "/collections",
            default_base_url="https://api.getpostman.com",
            token_env="POSTMAN_API_KEY",
            auth_scheme="x-api-key",
        )

    async def postman_list_environments(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "POSTMAN_API_URL",
            "/environments",
            default_base_url="https://api.getpostman.com",
            token_env="POSTMAN_API_KEY",
            auth_scheme="x-api-key",
        )

    async def growthbook_list_features(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "GROWTHBOOK_API_URL",
            "/api/v1/features",
            default_base_url="https://api.growthbook.io",
            token_env="GROWTHBOOK_SECRET_API_KEY",
        )

    async def growthbook_toggle_feature(args: dict[str, Any]) -> dict[str, Any]:
        fid = str(args.get("feature_id") or "").strip()
        if not fid:
            return {"ok": False, "error": "feature_id is required"}
        return await rest_json(
            "POST",
            "GROWTHBOOK_API_URL",
            f"/api/v1/features/{fid}/toggle",
            default_base_url="https://api.growthbook.io",
            token_env="GROWTHBOOK_SECRET_API_KEY",
            json_body={"environments": args.get("environments") or {}},
        )

    async def bytebase_list_instances(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "BYTEBASE_URL", "/v1/instances", token_env="BYTEBASE_TOKEN")

    async def bytebase_create_issue(args: dict[str, Any]) -> dict[str, Any]:
        project = str(args.get("project") or "default").strip()
        return await rest_json(
            "POST",
            "BYTEBASE_URL",
            f"/v1/projects/{project}/issues",
            token_env="BYTEBASE_TOKEN",
            json_body=args.get("issue") or {},
        )

    async def postman_get_collection(args: dict[str, Any]) -> dict[str, Any]:
        cid = str(args.get("collection_id") or "").strip()
        if not cid:
            return {"ok": False, "error": "collection_id is required"}
        return await rest_json("GET", "POSTMAN_API_URL", f"/collections/{cid}", default_base_url="https://api.getpostman.com", token_env="POSTMAN_API_KEY", auth_scheme="x-api-key")

    async def postman_update_collection(args: dict[str, Any]) -> dict[str, Any]:
        cid = str(args.get("collection_id") or "").strip()
        if not cid:
            return {"ok": False, "error": "collection_id is required"}
        return await rest_json("PUT", "POSTMAN_API_URL", f"/collections/{cid}", default_base_url="https://api.getpostman.com", token_env="POSTMAN_API_KEY", auth_scheme="x-api-key", json_body={"collection": args.get("collection") or {}})

    async def growthbook_get_feature(args: dict[str, Any]) -> dict[str, Any]:
        fid = str(args.get("feature_id") or "").strip()
        if not fid:
            return {"ok": False, "error": "feature_id is required"}
        return await rest_json("GET", "GROWTHBOOK_API_URL", f"/api/v1/features/{fid}", default_base_url="https://api.growthbook.io", token_env="GROWTHBOOK_SECRET_API_KEY")

    async def bytebase_list_databases(args: dict[str, Any]) -> dict[str, Any]:
        inst = str(args.get("instance") or "").strip()
        if not inst:
            return {"ok": False, "error": "instance is required"}
        return await rest_json("GET", "BYTEBASE_URL", f"/v1/instances/{inst}/databases", token_env="BYTEBASE_TOKEN")

    async def bytebase_execute_rollout(args: dict[str, Any]) -> dict[str, Any]:
        project = str(args.get("project") or "default").strip()
        rollout = str(args.get("rollout") or "").strip()
        if not rollout:
            return {"ok": False, "error": "rollout is required"}
        return await rest_json("POST", "BYTEBASE_URL", f"/v1/projects/{project}/rollouts/{rollout}:execute", token_env="BYTEBASE_TOKEN", json_body={})

    async def temporal_update_namespace(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "").strip()
        if not ns:
            return {"ok": False, "error": "namespace is required"}
        return await rest_json("POST", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/update", json_body=args.get("config") or {})

    async def temporal_count_workflows(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        return await rest_json("GET", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/workflows/count", params={"query": args.get("query", "")})

    async def temporal_reset_workflow(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        wid = str(args.get("workflow_id") or "").strip()
        if not wid:
            return {"ok": False, "error": "workflow_id is required"}
        return await rest_json("POST", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/workflows/{wid}/reset", json_body={"reason": str(args.get("reason") or "reset via am-mcp-hub"), "workflowTaskFinishEventId": int(args.get("event_id") or 4)})

    async def temporal_create_schedule(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        sid = str(args.get("schedule_id") or "").strip()
        if not sid:
            return {"ok": False, "error": "schedule_id is required"}
        return await rest_json("POST", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/schedules/{sid}", json_body=args.get("schedule") or {})

    async def temporal_delete_schedule(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        sid = str(args.get("schedule_id") or "").strip()
        if not sid:
            return {"ok": False, "error": "schedule_id is required"}
        return await rest_json("DELETE", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/schedules/{sid}")

    async def temporal_describe_task_queue(args: dict[str, Any]) -> dict[str, Any]:
        ns = str(args.get("namespace") or "default").strip()
        tq = str(args.get("task_queue") or "").strip()
        if not tq:
            return {"ok": False, "error": "task_queue is required"}
        return await rest_json("GET", "TEMPORAL_HTTP_URL", f"/api/v1/namespaces/{ns}/task-queues/{tq}")

    async def n8n_get_workflow(args: dict[str, Any]) -> dict[str, Any]:
        wid = str(args.get("workflow_id") or "").strip()
        if not wid:
            return {"ok": False, "error": "workflow_id is required"}
        return await rest_json("GET", "N8N_API_URL", f"/api/v1/workflows/{wid}", token_env="N8N_API_KEY", auth_scheme="x-n8n-api-key")

    async def n8n_list_executions(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "N8N_API_URL", "/api/v1/executions", token_env="N8N_API_KEY", auth_scheme="x-n8n-api-key", params={"workflowId": args.get("workflow_id")} if args.get("workflow_id") else None)

    async def n8n_activate_workflow(args: dict[str, Any]) -> dict[str, Any]:
        wid = str(args.get("workflow_id") or "").strip()
        if not wid:
            return {"ok": False, "error": "workflow_id is required"}
        return await rest_json("POST", "N8N_API_URL", f"/api/v1/workflows/{wid}/activate", token_env="N8N_API_KEY", auth_scheme="x-n8n-api-key", json_body={})

    async def n8n_deactivate_workflow(args: dict[str, Any]) -> dict[str, Any]:
        wid = str(args.get("workflow_id") or "").strip()
        if not wid:
            return {"ok": False, "error": "workflow_id is required"}
        return await rest_json("POST", "N8N_API_URL", f"/api/v1/workflows/{wid}/deactivate", token_env="N8N_API_KEY", auth_scheme="x-n8n-api-key", json_body={})

    return [
        domain_tool("temporal_list_namespaces", "List all Temporal namespaces", temporal_list_namespaces, plugin="workflows", required_roles=_WF_READ),
        domain_tool("temporal_describe_namespace", "Describe a Temporal namespace configuration", temporal_describe_namespace, {"namespace": {"type": "string"}}, plugin="workflows", required_roles=_WF_READ),
        domain_tool("temporal_create_namespace", "Register a new Temporal namespace", temporal_create_namespace, {"namespace": {"type": "string"}, "retention": {"type": "string"}}, plugin="workflows", required_roles=_WF_WRITE, is_write=True),
        domain_tool("temporal_pause_schedule", "Pause a Temporal schedule", temporal_pause_schedule, {"namespace": {"type": "string"}, "schedule_id": {"type": "string"}, "note": {"type": "string"}}, plugin="workflows", required_roles=_WF_WRITE, is_write=True),
        domain_tool("temporal_unpause_schedule", "Unpause a Temporal schedule", temporal_unpause_schedule, {"namespace": {"type": "string"}, "schedule_id": {"type": "string"}, "note": {"type": "string"}}, plugin="workflows", required_roles=_WF_WRITE, is_write=True),
        domain_tool(
            "temporal_list_workflows",
            "List Temporal workflow executions for a namespace",
            temporal_list_workflows,
            {"namespace": {"type": "string"}, "query": {"type": "string"}},
            plugin="workflows",
            required_roles=_WF_READ,
        ),
        domain_tool(
            "temporal_describe_workflow",
            "Describe a Temporal workflow execution by workflow_id",
            temporal_describe_workflow,
            {"namespace": {"type": "string"}, "workflow_id": {"type": "string"}, "run_id": {"type": "string"}},
            plugin="workflows",
            required_roles=_WF_READ,
        ),
        domain_tool(
            "temporal_get_workflow_history",
            "Get event history of a Temporal workflow execution",
            temporal_get_workflow_history,
            {"namespace": {"type": "string"}, "workflow_id": {"type": "string"}, "run_id": {"type": "string"}},
            plugin="workflows",
            required_roles=_WF_READ,
        ),
        domain_tool(
            "temporal_query_workflow",
            "Send a read-only query to a running Temporal workflow",
            temporal_query_workflow,
            {"namespace": {"type": "string"}, "workflow_id": {"type": "string"}, "query_type": {"type": "string"}, "args": {"type": "object"}},
            plugin="workflows",
            required_roles=_WF_READ,
        ),
        domain_tool(
            "temporal_list_schedules",
            "List Temporal schedules in a namespace",
            temporal_list_schedules,
            {"namespace": {"type": "string"}, "page_size": {"type": "integer"}},
            plugin="workflows",
            required_roles=_WF_READ,
        ),
        domain_tool(
            "temporal_describe_schedule",
            "Describe a Temporal schedule by schedule_id",
            temporal_describe_schedule,
            {"namespace": {"type": "string"}, "schedule_id": {"type": "string"}},
            plugin="workflows",
            required_roles=_WF_READ,
        ),
        domain_tool(
            "temporal_start_workflow",
            "Start a Temporal workflow execution",
            temporal_start_workflow,
            {"namespace": {"type": "string"}, "workflow_id": {"type": "string"}, "workflow_type": {"type": "string"}, "task_queue": {"type": "string"}, "input": {"type": "object"}},
            plugin="workflows",
            required_roles=_WF_WRITE,
            is_write=True,
        ),
        domain_tool(
            "temporal_signal_workflow",
            "Send a signal to a running Temporal workflow",
            temporal_signal_workflow,
            {"namespace": {"type": "string"}, "workflow_id": {"type": "string"}, "signal_name": {"type": "string"}, "input": {"type": "object"}},
            plugin="workflows",
            required_roles=_WF_WRITE,
            is_write=True,
        ),
        domain_tool(
            "temporal_cancel_workflow",
            "Cancel a running Temporal workflow",
            temporal_cancel_workflow,
            {"namespace": {"type": "string"}, "workflow_id": {"type": "string"}},
            plugin="workflows",
            required_roles=_WF_WRITE,
            is_write=True,
        ),
        domain_tool(
            "temporal_terminate_workflow",
            "Force-terminate a Temporal workflow",
            temporal_terminate_workflow,
            {"namespace": {"type": "string"}, "workflow_id": {"type": "string"}, "reason": {"type": "string"}},
            plugin="workflows",
            required_roles=_WF_WRITE,
            is_write=True,
        ),
        domain_tool(
            "temporal_trigger_schedule",
            "Immediately trigger a Temporal schedule",
            temporal_trigger_schedule,
            {"namespace": {"type": "string"}, "schedule_id": {"type": "string"}},
            plugin="workflows",
            required_roles=_WF_WRITE,
            is_write=True,
        ),
        domain_tool(
            "n8n_list_workflows",
            "List n8n workflows for the active environment",
            n8n_list_workflows,
            plugin="workflows",
            required_roles=_WF_READ,
        ),
        domain_tool(
            "n8n_trigger_webhook",
            "Trigger an n8n workflow webhook",
            n8n_trigger_webhook,
            {"webhook_path": {"type": "string"}, "payload": {"type": "object"}},
            plugin="workflows",
            required_roles=_WF_WRITE,
            is_write=True,
        ),
        domain_tool(
            "postman_list_collections",
            "List Postman collections",
            postman_list_collections,
            plugin="developer",
            required_roles=_DEV_READ,
        ),
        domain_tool(
            "postman_list_environments",
            "List Postman environments",
            postman_list_environments,
            plugin="developer",
            required_roles=_DEV_READ,
        ),
        domain_tool(
            "growthbook_list_features",
            "List GrowthBook feature flags",
            growthbook_list_features,
            plugin="developer",
            required_roles=_DEV_READ,
        ),
        domain_tool(
            "growthbook_toggle_feature",
            "Toggle a GrowthBook feature flag",
            growthbook_toggle_feature,
            {"feature_id": {"type": "string"}, "environments": {"type": "object"}},
            plugin="developer",
            required_roles=_DEV_WRITE,
            is_write=True,
        ),
        domain_tool(
            "bytebase_list_instances",
            "List Bytebase database instances",
            bytebase_list_instances,
            plugin="developer",
            required_roles=("access-bytebase-user", "access-bytebase-dba", "am-admin"),
        ),
        domain_tool(
            "bytebase_create_issue",
            "Create a Bytebase SQL change issue",
            bytebase_create_issue,
            {"project": {"type": "string"}, "issue": {"type": "object"}},
            plugin="developer",
            required_roles=("access-bytebase-dba", "am-admin"),
            is_write=True,
        ),
        domain_tool("postman_get_collection", "Get a Postman collection by ID", postman_get_collection, {"collection_id": {"type": "string"}}, plugin="developer", required_roles=_DEV_READ),
        domain_tool("postman_update_collection", "Update a Postman collection", postman_update_collection, {"collection_id": {"type": "string"}, "collection": {"type": "object"}}, plugin="developer", required_roles=_DEV_WRITE, is_write=True),
        domain_tool("growthbook_get_feature", "Get a single GrowthBook feature flag", growthbook_get_feature, {"feature_id": {"type": "string"}}, plugin="developer", required_roles=_DEV_READ),
        domain_tool("bytebase_list_databases", "List databases on a Bytebase instance", bytebase_list_databases, {"instance": {"type": "string"}}, plugin="developer", required_roles=("access-bytebase-user", "access-bytebase-dba", "am-admin")),
        domain_tool("bytebase_execute_rollout", "Execute an approved Bytebase rollout", bytebase_execute_rollout, {"project": {"type": "string"}, "rollout": {"type": "string"}}, plugin="developer", required_roles=("access-bytebase-dba", "am-admin"), is_write=True),
        domain_tool("temporal_update_namespace", "Update Temporal namespace config", temporal_update_namespace, {"namespace": {"type": "string"}, "config": {"type": "object"}}, plugin="workflows", required_roles=_WF_WRITE, is_write=True),
        domain_tool("temporal_count_workflows", "Count Temporal workflow executions", temporal_count_workflows, {"namespace": {"type": "string"}, "query": {"type": "string"}}, plugin="workflows", required_roles=_WF_READ),
        domain_tool("temporal_reset_workflow", "Reset a Temporal workflow execution", temporal_reset_workflow, {"namespace": {"type": "string"}, "workflow_id": {"type": "string"}, "event_id": {"type": "integer"}}, plugin="workflows", required_roles=_WF_WRITE, is_write=True),
        domain_tool("temporal_create_schedule", "Create a Temporal schedule", temporal_create_schedule, {"namespace": {"type": "string"}, "schedule_id": {"type": "string"}, "schedule": {"type": "object"}}, plugin="workflows", required_roles=_WF_WRITE, is_write=True),
        domain_tool("temporal_delete_schedule", "Delete a Temporal schedule", temporal_delete_schedule, {"namespace": {"type": "string"}, "schedule_id": {"type": "string"}}, plugin="workflows", required_roles=_WF_WRITE, is_write=True),
        domain_tool("temporal_describe_task_queue", "Describe Temporal task queue pollers", temporal_describe_task_queue, {"namespace": {"type": "string"}, "task_queue": {"type": "string"}}, plugin="workflows", required_roles=_WF_READ),
        domain_tool("n8n_get_workflow", "Get an n8n workflow definition", n8n_get_workflow, {"workflow_id": {"type": "string"}}, plugin="workflows", required_roles=_WF_READ),
        domain_tool("n8n_list_executions", "List n8n workflow executions", n8n_list_executions, {"workflow_id": {"type": "string"}}, plugin="workflows", required_roles=_WF_READ),
        domain_tool("n8n_activate_workflow", "Activate an n8n workflow", n8n_activate_workflow, {"workflow_id": {"type": "string"}}, plugin="workflows", required_roles=_WF_WRITE, is_write=True),
        domain_tool("n8n_deactivate_workflow", "Deactivate an n8n workflow", n8n_deactivate_workflow, {"workflow_id": {"type": "string"}}, plugin="workflows", required_roles=_WF_WRITE, is_write=True),
    ]
