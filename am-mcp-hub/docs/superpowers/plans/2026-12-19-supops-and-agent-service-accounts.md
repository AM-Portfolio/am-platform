# Plan: `am-supops` Integration & Dedicated AI Agent Service Accounts (`dev`, `preprod`, `prod`)

**Goal:**
1. Onboard `am-supops` (cluster/pod infra agent) into `am-mcp-hub` under `infra` with per-env routing and Vault-backed auth.
2. Provision dedicated Keycloak OAuth2 **service accounts** (`client_credentials`, `serviceAccountsEnabled=True`) with least-privilege roles and read/write scopes for:
   - `am-dev-agent`
   - `jarvis` (`jarvis-api`)
   - `am-qa-agents`
   - `am-mkt-agents`
   - `am-support-agent`

---

## 1. What Industry Standards Say (OAuth 2.1, NIST, Zero Trust)

1. **One Workload = One Identity (Never Share Client Secrets):**
   - Per **OAuth 2.1 / RFC 6749 (`client_credentials`)** and **Zero Trust / SPIFFE**, each autonomous service/agent must have its own `client_id` + `client_secret` (never a shared `am-mcp-service` secret and never a human user's personal token).
   - Benefit: instant per-agent revocation, per-agent rate limits, and exact audit attribution (`azp` / `client_id` claim in every `am-mcp-hub` and `am-gateways` log).
2. **Least-Privilege Roles + Scope Separation (`mcp:read`, `mcp:tools`, `mcp:write`):**
   - **Role** defines *which domain* an agent can touch (e.g. `am-qa-agents` can touch `developer` + `observability`, never `marketing` or `identity`).
   - **Scope** defines *how* it can act: read-only (`mcp:read`, `mcp:tools`) vs mutating (`mcp:write`).
3. **Per-Environment Credential & Blast-Radius Isolation (`dev` vs `preprod` vs `prod`):**
   - Each agent has separate Keycloak client credentials per realm (`am-dev-realm`, `am-preprod-realm`, `am-realm`) stored in its own Vault path (`apps/data/{env}/services/<agent>`).
   - A `dev` agent's secret cannot authenticate to `prod`; `prod` write operations are denied unless the agent explicitly holds a `prod` write role/approval (e.g. `jarvis-prod-approver` for Jarvis).
4. **Act-On-Behalf-Of vs Autonomous Mode:**
   - **Autonomous background jobs** (cron/Kafka/Temporal): authenticate with the agent's own service account JWT (`client_credentials`).
   - **User-triggered interactive actions** (chat/UI): forward the **user's JWT** (`forward_user_jwt`) so the user's own RBAC ceiling still applies (confused-deputy prevention).

---

## 2. `am-supops` Integration in `am-mcp-hub`

| Field | Value |
| :--- | :--- |
| **Plugin** | `infra` |
| **Slug / Prefix** | `supops` / `supops_` |
| **Per-Env URLs** | `dev`: `https://sup-dev.asrax.in/api/mcp`, `preprod`: `https://sup-preprod.asrax.in/api/mcp`, `prod`: `https://sup.asrax.in/api/mcp` *(or override via `SUPOPS_MCP_URL`)* |
| **Auth Mode** | `bearer_env` (`SUPOPS_MCP_TOKEN` mapped in `helm/vault-mappings.yaml` per env) |
| **Allowed Roles** | `team-platform`, `am-ops`, `am-admin` (read: `mcp:tools`; pod/cluster mutations: `mcp:write` + `am-ops` in `dev`/`preprod`, `am-admin` in `prod`) |

---

## 3. Dedicated AI Agent Service Accounts Matrix

| Service / Agent | Keycloak `client_id` | Assigned Roles (in Realm) | Allowed Scopes | Allowed Plugins & Read/Write Policy | Vault Secret Path (`apps/data/{env}/services/...`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`am-dev-agent`** | `am-dev-agent-svc` | `service`, `team-apps`, `team-platform` | `mcp:read`, `mcp:tools`, `mcp:write` (`dev` only) | **`developer`**, **`workflows`**, **`observability`**, **`platform`** (status): R/W in `dev`; **read-only in `preprod`/`prod`** | `am-dev-agent` (`MCP_CLIENT_ID`, `MCP_CLIENT_SECRET`) |
| **`jarvis` (`jarvis-api`)** | `jarvis-api-svc` | `service`, `jarvis-operator` (`dev`), `jarvis-approver` (`preprod`), `jarvis-prod-approver` (`prod`), `team-platform` | `mcp:read`, `mcp:tools`, `mcp:write` | **`jarvis`**, **`infra`** (`supops`/`argocd`/`tempo`), **`observability`**, **`workflows`**: governed by `jarvis-*` env approval policy | `jarvis-api` (`JARVIS_MCP_CLIENT_ID`, `JARVIS_MCP_CLIENT_SECRET`) |
| **`am-qa-agents`** | `am-qa-agents-svc` | `service`, `access-qa-portal` | `mcp:read`, `mcp:tools`, `mcp:write` (`dev` only) | **`developer`** (`postman`, `growthbook`, `am-qa-agent`), **`workflows`** (`temporal`), **`observability`** (read): R/W in `dev`; **read-only in `preprod`/`prod`** | `am-qa-agents` (`MCP_CLIENT_ID`, `MCP_CLIENT_SECRET`) |
| **`am-mkt-agents`** | `am-mkt-agents-svc` | `service`, `marketing` | `mcp:read`, `mcp:tools`, `mcp:write` (`dev`/`preprod`) | **`marketing`** (`mkt-agent`, `postiz`, `linkedin`, `meta`, `youtube`, `stitch`), **`data`** (`gemini-media` only): **denied** `infra`, `identity`, `finance`, `developer` | `am-mkt-agents` (`MCP_CLIENT_ID`, `MCP_CLIENT_SECRET`) |
| **`am-support-agent`** | `am-support-agent-svc` | `service`, `am-ops` *(scoped)* / `access-support` *(new)* | `mcp:read`, `mcp:tools`, `mcp:write` (`support` only) | **`support`** (`zoho`, `zoho-cliq`, `am-support-agent`), **`notifications`** (`novu` read), **`billing`** (`subscription` read): **denied** `infra`, `identity`, `developer`, `market-data` | `am-support-agent` (`MCP_CLIENT_ID`, `MCP_CLIENT_SECRET`) |

---

## 4. Implementation Steps (When Approved)

### Step 1: Add `supops` to `am-mcp-hub`
- [ ] Register `supops` in `am-mcp-hub/am_mcp_hub/services/plugin_registry.py` (`infra` plugin + `INVENTORIED_SLUGS`).
- [ ] Add `supops` upstream entry in `am-mcp-hub/am_mcp_hub/adapters/upstream_mcp.py` (env-aware URL + `bearer_env` `SUPOPS_MCP_TOKEN`).
- [ ] Add `SUPOPS_MCP_TOKEN` to `am-mcp-hub/helm/vault-mappings.yaml` and seed it in `dev` Vault from `~/.cursor/mcp.json` / backup.

### Step 2: Add `access-support` & Service-Account Auth Support in `am-mcp-hub` + `am-platform-security`
- [ ] Add `access-support` role to `am-mcp-hub/am_mcp_hub/services/role_catalog.py` and `am-platform-security/rbac.py` (can read/write `support`, read `billing` & `notifications`, denied `infra`/`identity`/`developer`).
- [ ] Ensure `am-mcp-hub/am_mcp_hub/services/auth.py` validates Keycloak service-account JWTs (`client_credentials`, checking `azp`/`client_id` + realm roles + scopes) without injecting `am-viewer`.

### Step 3: Provision Keycloak Clients & Seed Vault (`dev` first, then `preprod`/`prod`)
- [ ] Extend `am-identity/scripts/add_mcp_clients.py` (or a sibling `add_agent_service_accounts.py`) to idempotently create the 5 `*-svc` Keycloak clients (`serviceAccountsEnabled=True`, `standardFlowEnabled=False`) and assign their exact realm roles per environment (`dev`, `preprod`, `prod`).
- [ ] Store each client's `client_id` and `client_secret` directly into its service's Vault path (`apps/data/{env}/services/<agent>`) — never in git or `.env`.

### Step 4: Tests & Live Verification
- [ ] Unit tests in `am-mcp-hub` & `am-platform-security` verifying each service account's role+scope matrix (e.g., `am-mkt-agents-svc` gets `403` on `supops`/`vault`/`keycloak`; `am-dev-agent-svc` can write in `dev` and is read-only in `prod`).
- [ ] Live smoke test in `dev`: fetch `client_credentials` token for each agent, call `https://mcp-dev.asrax.in/mcp` `tools/list`, and verify only its allowed domain tools appear.
