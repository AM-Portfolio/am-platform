# AM MCP Hub (`dev`) — Full Token Access & Missing Tools Report

**Generated:** 2026-12-19  
**Live Endpoint Verified:** `https://mcp-dev.asrax.in/mcp` (`ghcr.io/am-portfolio/am-platform/am-mcp-hub:50485948250`)  
**Logged-In User (`dev`):** `ssd2658@gmail.com` (`42dc5b05-e171-4845-bb39-5363783144c5`)  
**Client ID:** `mcp_Wy7mM7uFPaVaQLY33ceVGQ` (`amt_*` opaque token)  
**Keycloak Roles:** `am-admin`, `admin`, `am-ops`, `am-viewer`, `am-user`, `qa_operator`, `marketing`, `jarvis-admin`, `jarvis-operator`, `jarvis-approver`, `jarvis-prod-approver`, `jarvis-viewer`, `dev-agent`, `corp_admin`, `service`  
**Granted Scopes:** `openid profile mcp:read mcp:create mcp:tools` *(write tools require `mcp:write`)*  
**Authorization Backend:** `OpenFGAHTTP` (`http://openfga.am-apps-dev.svc.cluster.local:8080`, store `01MA6W5BM0XDPCJ6HFGF1VVYE8`, **239 tuples**)  
**Total Live Tools Accessible:** **229** (`0` unmatched)

---

## 1. Accessible Tools by Plugin Category (229 Live)

| Plugin | Live Count | Accessible Tools |
| :--- | :---: | :--- |
| **`marketing`** | **98** | `70` `mkt_*` (`am-mkt-agents`), `24` `postiz_*` (`postiz`), `linkedin_profile`, `meta_insights`, `youtube_analytics`, `stitch_screens` |
| **`developer`** | **81** | `75` `qa_*` (`am-qa-agents`), `tool_agent_health`, `github_whoami`, `postman_list_collections`, `postman_list_environments`, `growthbook_list_features`, `bytebase_list_instances` |
| **`platform`** | **20** | `hub_status`, `plugin_status`, `catalog_overview`, `list_skills`, `get_skill`, `list_agents`, `get_agent`, `list_rules`, `list_mcp_launchers`, `7` `task_*`, `litellm_list_models`, `vault_health`, `vault_list_secrets`, `vault_read_secret` |
| **`infra`** | **6** | `argocd_version`, `kafka_ping`, `minio_health`, `cloudflare_list_zones`, `cloudflare_list_dns`, `gcloud_list_projects` |
| **`observability`** | **5** | `grafana_health`, `prometheus_health`, `langfuse_health`, `tempo_search_traces`, `tempo_get_trace` |
| **`identity`** | **3** | `keycloak_list_users`, `openfga_list_tuples`, `openfga_check` |
| **`notifications`** | **3** | `novu_list_workflows`, `novu_subscriber_get`, `engage_campaigns` |
| **`data`** | **3** | `google_workspace_status`, `google_workspace_list_tools`, `google_workspace_call_tool` |
| **`workflows`** | **2** | `temporal_list_workflows`, `n8n_list_workflows` |
| **`release`** | **2** | `play_console_tracks`, `codemagic_list_builds` |
| **`market-data`** | **2** | `upstox_profile`, `upstox_holdings` |
| **`corp`** | **2** | `asrax_corp_docs`, `openproject_list_projects` |
| **`product`** | **1** | `asrax_product_catalog` |
| **`billing`** | **1** | `subscription_get_plan` |
| **`jarvis`** | **0** | *(upstream `jarvis-api` not reachable in `dev`)* |
| **`finance`** | **0** | *(upstream `am-fin-agent` not reachable in `dev`)* |
| **`support`** | **0** | *(upstream `am-support-agent` not reachable in `dev`)* |

---

## 2. Tools NOT Accessible with This `dev` Token & Why

### A. 11 Built-In Write Tools (Scope-Gated by `mcp:write`)
`am mcp login --env dev` requests `openid profile email mcp:read mcp:tools` (without `mcp:write`), so these 11 destructive/write tools are intentionally withheld even for `am-admin`:

| Plugin | Missing Write Tools |
| :--- | :--- |
| **`identity`** (3) | `keycloak_assign_roles`, `openfga_write_tuple`, `openfga_delete_tuple` |
| **`developer`** (2) | `bytebase_create_issue`, `growthbook_toggle_feature` |
| **`platform`** (1) | `vault_write_secret` |
| **`support`** (1) | `zoho_cliq_post_message` |
| **`notifications`** (1) | `novu_trigger` |
| **`data`** (1) | `gemini_media_generate` |
| **`workflows`** (1) | `n8n_trigger_webhook` |
| **`release`** (1) | `codemagic_trigger_build` |

### B. Upstream MCP Servers Not Returning Tools in `am-mcp-hub-dev`
These upstreams are registered in `am-mcp-hub` (`plugin_registry.py` / `upstream_mcp.py`), but returned `0` tools during `tools/list` on `dev`:

| Plugin | Upstream Slug | Prefix | Status / Reason |
| :--- | :--- | :--- | :--- |
| **`infra`** | `supops` | `supops_` | Live directly at `https://sup.asrax.in/api/mcp` (**6 read-only tools**: `list_incidents`, `get_incident`, `list_alerts`, `list_changes`, `get_run`, `start_investigation`), not yet proxied into `am-mcp-hub-dev` |
| **`developer`** | `am-dev-agent` | `dev_agent_` | Pod/MCP endpoint not reachable in `dev` |
| **`developer`** | `gitnexus` | `gitnexus_` | Upstream MCP not reachable from `am-mcp-hub-dev` |
| **`finance`** | `am-fin-agent` | `fin_` | Pod/MCP endpoint not reachable in `dev` |
| **`support`** | `am-support-agent` | `support_` | Pod/MCP endpoint not reachable in `dev` |
| **`jarvis`** | `jarvis-api` | `jarvis_` | Pod/MCP endpoint not reachable in `dev` |
| **`platform`** | `am-mcp-server` | `core_` | Upstream MCP not returning tools in `dev` |
| **`marketing`** | `asrax-studio` | `studio_` | Upstream MCP not returning tools in `dev` |
| **`data`** | `google-workspace` | `gws_` | Upstream MCP not returning tools in `dev` *(built-in `google_workspace_*` tools are active)* |
| **`corp`** | `karakeep` | `karakeep_` | Upstream MCP not returning tools in `dev` |
