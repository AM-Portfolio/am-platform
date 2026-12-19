# AM MCP Hub (`dev`) — Categories, Tools & Per-Env RBAC Report

**Generated:** 2026-12-19  
**Live Endpoint Verified:** `https://mcp-dev.asrax.in/mcp` (`ghcr.io/am-portfolio/am-platform/am-mcp-hub:50415480981`)  
**Logged-In User (`dev`):** `munish.prime@gmail.com`  
**Keycloak / Identity Roles:** `am-admin`, `am-ops`, `qa_operator` (`access-qa-portal`), `am-user`, `default-roles-am-dev-realm`, `offline_access`, `uma_authorization`  
**Granted Scopes:** `openid profile mcp:read mcp:create mcp:tools` (write tools additionally require `mcp:write`)  
**Total Live Tools Returned (`tools/list`):** **227** (because user holds `am-admin` + `am-ops` + `access-qa-portal`)

---

## 1. Category-Wise Tools & RBAC Matrix

| Category (Plugin) | Live Tools (`dev`) | Allowed Roles (`connect_roles` / `required_roles`) | Read vs Write / Env Policy | Notes |
| :--- | :---: | :--- | :--- | :--- |
| **`platform`** | **20** | `am-viewer`, `team-platform`, `am-ops`, `am-admin` | `am-user` **denied**; `team-platform` R/W in `dev`, RO in `preprod`/`prod`; `vault_write_secret` requires `am-ops` (`dev`/`preprod`) or `am-admin` (`prod`) | `hub_status`, `plugin_status`, `catalog_overview`, `list_skills`, `get_skill`, `list_agents`, `get_agent`, `list_rules`, `list_mcp_launchers`, `task_*`, `litellm_list_models`, `vault_health`, `vault_list_secrets`, `vault_read_secret` (`vault_write_secret` gated by `mcp:write`) |
| **`marketing`** | **98** *(94 + 4 social)* | `marketing`, `access-asrax-studio`, `am-ops`, `am-admin` | `marketing` R/W in `dev`/`preprod`, gated in `prod` | 68 `mkt_*` tools (`am-mkt-agents`), 26 `postiz_*` tools (`postiz`), `linkedin_profile`, `meta_insights`, `youtube_analytics`, `stitch_screens` |
| **`developer`** | **81** | `team-apps`, `team-platform`, `access-qa-portal`, `access-bytebase-user` (read), `access-bytebase-dba` (write), `am-ops`, `am-admin` | `team-apps` / `team-platform` R/W in `dev`, **RO in `preprod`/`prod`**; `bytebase_create_issue` requires `access-bytebase-dba` or `am-admin` | 77 `qa_*` tools (`am-qa-agents`), `qa_agent_health`, `tool_agent_health`, `github_whoami`, `postman_list_collections`, `postman_list_environments`, `growthbook_list_features`, `bytebase_list_instances` (`growthbook_toggle_feature`, `bytebase_create_issue` gated by `mcp:write`) |
| **`observability`** | **5** | `access-grafana-viewer`/`editor`/`admin`, `team-platform`, `am-ops`, `am-admin` | Read-only across `preprod`/`prod`; `team-platform` R/W in `dev` | `grafana_health`, `prometheus_health`, `langfuse_health`, `tempo_search_traces`, `tempo_get_trace` |
| **`infra`** | **6** | `team-platform`, `access-kafka-ui`, `access-minio-read`/`write`, `am-ops`, `am-admin` | `team-platform` R/W in `dev`, RO in `preprod`/`prod`; `am-ops` R/W in `dev`/`preprod`, RO in `prod` | `argocd_version`, `kafka_ping`, `minio_health`, `cloudflare_list_zones`, `cloudflare_list_dns`, `gcloud_list_projects` |
| **`notifications`** | **3** | `team-apps`, `am-ops`, `am-admin` | `novu_trigger` (`is_write=True`) allowed for `team-apps` in `dev` only, `am-ops` in all envs, `am-admin` in all envs | `novu_list_workflows`, `novu_subscriber_get`, `engage_campaigns` (`novu_trigger` gated by `mcp:write`) |
| **`data`** | **3** | `team-data`, `access-corp-docs`, `am-ops`, `am-admin` | `team-data` R/W in `dev`, RO in `preprod`/`prod` | `google_workspace_status`, `google_workspace_list_tools`, `google_workspace_call_tool` (`gemini_media_generate` gated by `mcp:write`) |
| **`workflows`** | **2** | `team-platform`, `access-qa-portal`, `am-ops`, `am-admin` | `n8n_trigger_webhook` (`is_write=True`) allowed in `dev` (`team-platform`/`am-ops`), `preprod` (`am-ops`), `prod` (`am-admin` only) | `temporal_list_workflows`, `n8n_list_workflows` |
| **`release`** | **2** | `access-release`, `team-apps` (read), `am-ops`, `am-admin` | `codemagic_trigger_build` (`is_write=True`) requires `access-release`/`am-ops` in `dev`, `am-ops` in `preprod`, `am-admin` in `prod` | `play_console_tracks`, `codemagic_list_builds` |
| **`market-data`** | **2** | `team-apps`, `am-ops`, `am-admin` | **Internal only** — `am-user` (live users) explicitly **denied (`403`)** in all envs | `upstox_profile`, `upstox_holdings` |
| **`product`** | **1** | `team-apps`, `am-ops`, `am-admin` | **Internal only** — `am-user` (live users) explicitly **denied (`403`)** in all envs | `asrax_product_catalog` |
| **`corp`** | **2** | `team-apps`, `access-corp-docs`, `am-ops`, `am-admin` | `team-apps` R/W in `dev`, RO in `preprod`/`prod` | `asrax_corp_docs`, `openproject_list_projects` |
| **`billing`** | **1** | `am-ops`, `am-admin` | `am-ops` R/W across envs; `am-admin` full | `subscription_get_plan` |
| **`identity`** | **1** | `am-ops` (read), `am-admin` (write) | `keycloak_assign_roles` (`is_write=True`) restricted to **`am-admin` only** in all envs | `keycloak_list_users` |
| **`finance`** | **0*** | `am-user` (**`prod` only**), `team-apps`, `am-ops`, `am-admin` | **1-to-1 with `am-fin-agent`**: `am-user` gets **`403` in `dev`/`preprod`**, allowed in **`prod` only** | Upstream `am-fin-agent` not running in `dev` at probe time (`am-fin-agent` handles downstream integrations) |
| **`support`** | **0*** | `am-ops`, `am-admin` | `am-ops` R/W across envs (`zoho_cliq_post_message` gated by `mcp:write`) | Upstream `am-support-agent` not running in `dev` at probe time |
| **`jarvis`** | **0*** | `jarvis-viewer`, `jarvis-operator`, `jarvis-approver`, `jarvis-admin`, `jarvis-prod-approver`, `am-admin` | `jarvis-operator` (`dev`), `jarvis-approver` (`preprod`), `jarvis-prod-approver` (`prod` only) | Upstream `jarvis-api` not running in `dev` at probe time |

*\* `0` live tools in `dev` only because those upstream pods (`am-fin-agent`, `am-support-agent`, `jarvis-api`, `am-dev-agent`, `gitnexus`) were not deployed/reachable in `am-agents-dev` during the probe; when running, `am-mcp-hub` discovers and prefixes their tools automatically.*

---

## 2. Role × Environment Access Summary

| Role | `dev` (`am-mcp-hub-dev`) | `preprod` (`am-mcp-hub-preprod`) | `prod` (`am-mcp-hub-prod`) |
| :--- | :--- | :--- | :--- |
| **`am-user`** *(live users)* | **Denied (`403`)** | **Denied (`403`)** | **`finance` (`am-fin-agent`) only** |
| **`am-viewer`** | Read-only (`platform`, `observability`) | Read-only (`observability`) | Read-only (`observability`) |
| **`team-apps`** | **Read + Write** (`developer`, `notifications`, `workflows`, `market-data`, `product`, `finance`, `corp`, `release` read) | **Read-only** | **Read-only** |
| **`team-platform`** | **Read + Write** (`platform`, `infra`, `observability`, `workflows`, `developer`) | **Read-only** | **Read-only** |
| **`team-data`** | **Read + Write** (`data`) | **Read-only** (`data`) | **Read-only** (`data`) |
| **`marketing`** | **Read + Write** (`marketing`) | **Read + Write** (`marketing`) | **Read** + gated publish (`marketing`) |
| **`am-ops`** | **Read + Write** (all except `identity` write) | **Read + Write** (`infra`, `observability`, `workflows`, `support`, `billing`, `release`, `notifications`) | **Read** + controlled ops (`support`, `billing`, `notifications`) |
| **`jarvis-*`** | `jarvis-operator` / `approver` | `jarvis-approver` | `jarvis-prod-approver` |
| **`am-admin`** | **Full Read + Write** | **Full Read + Write** | **Full Read + Write** |
