# YAML-Driven Per-Service MCP Registry & RBAC Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers-subagent-driven-development` or `superpowers-executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminate buried Python tool/URL/role definitions across `am-mcp-hub` by moving every service's upstreams, REST tools, read/write modes, and role permissions into clean per-service YAML files under `am-platform-security/services/<service>.yaml`.

**Architecture:**
- **Declarative Per-Service Folder (`am_platform_security/services/*.yaml`):** One YAML file per domain/service (`platform.yaml`, `developer.yaml`, `infra.yaml`, `observability.yaml`, `workflows.yaml`, etc.) holding its `connect_roles`, `upstreams` (`url_env`, `default_https_url`, `auth_mode`, `auth_env`), and `tools` (`mode: read|create|write`, `roles`, REST `method`/`path`).
- **Shared Loader & Pydantic Validator (`yaml_service_loader.py`):** Validates all `services/*.yaml` at startup/CI, feeds `am-mcp-hub` (`plugin_registry.py`, `upstream_mcp.py`, generic REST tool adapter), `seed_openfga.py`, `/rbac/` Admin UI, and `am-gateways`.
- **Single Source of Truth:** `rbac-policy.yaml` (role × env rules), `service-accounts.yaml` (`*-svc` identities), and `services/*.yaml` (tools & upstreams) all live together in `am-platform-security`.

**Tech Stack:** Python 3.11+, `PyYAML`, `Pydantic v2`, `httpx`, `am-platform-security`, `am-mcp-hub`, OpenFGA, `pytest`.

---

## Global Constraints

- **No Buried Service/Tool Logic:** Adding or editing a REST tool, upstream MCP URL, or tool read/write role must only require editing `services/<service>.yaml` (and `rbac-policy.yaml` if role rules change) — zero Python edits.
- **Per-Service Modularity:** Keep each service in its own small YAML file (`services/<service>.yaml`) rather than one monolithic 10,000-line YAML file.
- **HTTPS + Vault First:** All upstream/REST base URLs must read from Vault-injected env vars (`url_env`, `token_env`) with `https://` defaults (never hardcoded `http://*.svc.cluster.local`).
- **Strict Read/Write Gating:** Every tool declares `mode: read | create | write`; `write` requires `mcp:write` scope + OpenFGA `writer` relation.
- **Live-User Isolation:** `am-user` remains strictly isolated to `prod/finance` (`read` only).

## Review Focus (Superpowers Gap Audit)

1. **Duplicate Tool Names Across Services:** Two `services/*.yaml` files defining the same tool name would cause silent shadowing; `load_all_services()` must raise `ValueError` on duplicate tool names or duplicate `plugin` IDs.
2. **Vault Mapping Drift:** A `url_env` or `token_env` declared in `services/*.yaml` that is missing from `am-mcp-hub/helm/vault-mappings.yaml` will silently fail in pods; add a `pytest` parity check asserting every env key in `services/*.yaml` exists in `vault-mappings.yaml`.
3. **Custom Python Handlers (Non-REST Tools):** Built-in tools with custom Python logic (e.g., `vault_*`, `openfga_*`, `catalog_*`, `task_*`, `google_workspace_*`) still declare their metadata (`mode`, `roles`, `plugin`) in `services/platform.yaml` / `services/identity.yaml` / `services/data.yaml` and bind to a small handler registry by name.
4. **Startup & Test Performance (10,000+ Tools):** Cache parsed YAML specs via `@lru_cache` and support `tool_prefixes` for upstream-discovered tools (`qa_*`, `mkt_*`, `gitnexus_*`, `supops_*`) so startup stays `<50ms`.
5. **Packaging:** `libraries/am-platform-security/pyproject.toml` must include `am_platform_security/services/*.yaml` in package data so wheel/Docker builds bundle all service YAMLs.

---

## Target File Structure

```text
am-platform/libraries/am-platform-security/
  pyproject.toml                         # include am_platform_security/services/*.yaml
  am_platform_security/
    rbac-policy.yaml                     # Role x Env -> Service/Plugin permissions
    service-accounts.yaml                # *-svc AI agent Keycloak service accounts
    service_schema.py                    # Pydantic models + load_all_services() + validation
    services/
      platform.yaml
      developer.yaml
      infra.yaml
      observability.yaml
      workflows.yaml
      notifications.yaml
      data.yaml
      marketing.yaml
      finance.yaml
      support.yaml
      jarvis.yaml
      release.yaml
      market-data.yaml
      product.yaml
      corp.yaml
      billing.yaml
      identity.yaml
```

### Example Schema (`services/workflows.yaml`)

```yaml
id: workflows
description: "Temporal workflows & schedules and n8n automation"
connect_roles: ["team-platform", "access-qa-portal", "am-ops", "am-admin"]
tool_prefixes: ["temporal_", "n8n_"]
upstreams: []
tools:
  - name: temporal_list_workflows
    description: "List Temporal workflow executions for a namespace"
    mode: read
    roles: ["team-platform", "access-qa-portal", "am-ops", "am-admin"]
    rest:
      method: GET
      url_env: TEMPORAL_HTTP_URL
      path: "/api/v1/namespaces/{namespace}/workflows"
      defaults: { namespace: "default" }
      query_params: ["query"]
  - name: temporal_start_workflow
    description: "Start a Temporal workflow execution"
    mode: write
    roles: ["team-platform", "am-ops", "am-admin"]
    rest:
      method: POST
      url_env: TEMPORAL_HTTP_URL
      path: "/api/v1/namespaces/{namespace}/workflows/{workflow_id}"
      defaults: { namespace: "default" }
      body_template:
        workflowType: { name: "{workflow_type}" }
        taskQueue: { name: "{task_queue}" }
        input: "{input}"
```

---

## Bite-Sized Implementation Tasks

### Task 1: Define `service_schema.py` & Loader in `am-platform-security`
**Files:**
- Create: `am-platform/libraries/am-platform-security/am_platform_security/service_schema.py`
- Modify: `am-platform/libraries/am-platform-security/pyproject.toml` (`include` `services/*.yaml`)
- Test: `am-platform/libraries/am-platform-security/tests/test_service_catalog.py`
- [ ] **Step 1:** Write failing tests for `load_all_services()`: validates schema, rejects duplicate tool names/plugin IDs, enforces `https://` default URLs, and confirms `am-user` cannot appear in non-`finance` `connect_roles`.
- [ ] **Step 2:** Implement `ServiceSpec`, `UpstreamSpec`, `ToolSpec`, `RestBridgeSpec`, and `@lru_cache def load_all_services()`.
- [ ] **Step 3:** Run `pytest` and verify pass.

### Task 2: Split All 17 Services into `services/*.yaml`
**Files:**
- Create: `am-platform/libraries/am-platform-security/am_platform_security/services/{platform,developer,infra,observability,workflows,notifications,data,marketing,finance,support,jarvis,release,market-data,product,corp,billing,identity}.yaml`
- Remove/Archive: `tools-catalog.yaml` (replace callers with `load_all_services()`)
- [ ] **Step 1:** Write a parity test verifying all 17 plugins, all 12 upstreams, and all built-in tools from `am-mcp-hub` exist in `services/*.yaml`.
- [ ] **Step 2:** Author each `services/<service>.yaml` with complete `read` + `write` tools, `roles`, `upstreams`, and `url_env` / `token_env` metadata.
- [ ] **Step 3:** Run `pytest` to confirm 100% parity.

### Task 3: Wire `am-mcp-hub` Adapters & Registry to `load_all_services()`
**Files:**
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/services/plugin_registry.py` (generate `_DEFAULT_PLUGINS` from `load_all_services()`)
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/adapters/upstream_mcp.py` (generate `build_default_upstreams()` from `load_all_services()`)
- Create: `am-platform/am-mcp-hub/am_mcp_hub/adapters/yaml_rest_adapter.py` (generic declarative `rest_json` runner for all YAML `rest:` tools)
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/services/openfga_service.py` (feed `/rbac/` UI from `load_all_services()`)
- Test: `am-platform/am-mcp-hub/tests/test_yaml_adapter_parity.py`
- [ ] **Step 1:** Write failing tests verifying `yaml_rest_adapter` builds callable MCP tools from YAML and enforces `mode: write` -> `mcp:write` + OpenFGA `writer`.
- [ ] **Step 2:** Implement `yaml_rest_adapter.py` and switch `plugin_registry.py` + `upstream_mcp.py` + `openfga_service.py` to read from `services/*.yaml`.
- [ ] **Step 3:** Add Vault-mapping parity test (`services/*.yaml` `url_env`/`token_env` ⊆ `helm/vault-mappings.yaml`).
- [ ] **Step 4:** Run full `am-mcp-hub` + `am-platform-security` `pytest` suite.

### Task 4: Wire `seed_openfga.py` & `/rbac/` UI to `services/*.yaml`
**Files:**
- Modify: `am-platform/infra/openfga/seed_openfga.py` (`ALL_PLUGINS` derived dynamically from `services/*.yaml`)
- Modify: `am-platform/am-mcp-hub/admin-ui/rbac.html` (show per-service YAML `read` / `create` / `write` tool & role matrix)
- [ ] **Step 1:** Run `seed_openfga.py --dry-run` and confirm tuple count matches.
- [ ] **Step 2:** Deploy to `dev` and verify `/rbac/` UI and `tools/list` on `https://mcp-dev.asrax.in/mcp`.
