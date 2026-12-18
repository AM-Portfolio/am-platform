# AM MCP Hub Consolidation, RBAC & `~/.asrax` / `amctl` Cleanup Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers-subagent-driven-development` or `superpowers-executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Consolidate all AM MCP integrations, bridges, and RBAC into `AM MCP Hub` (`am-platform/am-mcp-hub`) with zero missed tools, while backing up and cleaning `~/.asrax` and slimming `amctl` down to only `kubeconfig`, `github`, and per-env `AM MCP Hub` hub access.

**Architecture:** Extend `am-platform/am-mcp-hub` in-place as `AM MCP Hub`, deployed per environment (`dev`, `preprod`, `prod`), authenticating users via Keycloak JWT (`am mcp login --env <env>`), enforcing default-deny **per-env** RBAC (`(env, role, plugin/tool, read|write)` via `am-mcp-core` + `role_catalog.py` + `plugin_registry.py`), and resolving all upstream/SaaS credentials from Vault (`vault-mappings.yaml`). Developer laptops (`~/.asrax` + `amctl`) retain only `kubeconfig.*`, personal `GITHUB_PERSONAL_ACCESS_TOKEN`, AI catalog (`rules/skills/agents/commands/hooks`), and per-env `AM MCP Hub` endpoints.

**Tech Stack:** Python 3.11+ (FastAPI, SQLAlchemy async, httpx, FastMCP, pytest), Keycloak OIDC/JWT, HashiCorp Vault, Kubernetes/Helm (`am-platform/am-mcp-hub`), `amctl` CLI (`amctl/src/am_cli`).

---

## Global Constraints

- **2-Repo Scope Only:** Modify **only** `am-platform/am-mcp-hub` (`AM MCP Hub`) and `amctl` (plus `~/.asrax` backup/clean). Do **not** modify `am-identity` or other repos.
- **Shared Library First:** Extract reusable logic (env URLs, role/plugin constants, Keycloak token helpers, IDE MCP config builders) into a clean shared library (`am-mcp-core` under `am-platform/libraries/` or `am-mcp-hub/packages/`) consumed by both `am-mcp-hub` and `amctl` — zero duplicated logic, easy to share with future services.
- **Live-User Isolation Without Touching `am-identity`:** `am-identity` already assigns `am-user` to standard live users; grant `am-user` access **only** to `am-fin-agent` (`visibility="subscriber"`) and remove `am-user` from `platform` so live users cannot see `hub_status`/`vault`/`litellm` or `upstox`/`am-asrax-product`.
- **Clean Rules, Skills & Role-Synced Safety Layer:** Consolidate `amctl/ai-catalog/rules/` and `skills/` and add a client-side **read/write safety rule + hook** (`gate_am_mcp`) synced with the user's active `AM MCP Hub` role & env (`dev`/`preprod`/`prod`) as an extra safety layer before mutating MCP calls (server-side RBAC in `AM MCP Hub` remains authoritative).
- **Backup first:** Never delete or clean `~/.asrax` or `amctl` launchers until a full timestamped backup archive of `~/.asrax` is created and verified readable.
- **Vault before laptop cleanup:** Never strip a service token from `~/.asrax` until its Vault path is mapped in `am-platform/am-mcp-hub/helm/vault-mappings.yaml` and verified in Vault.
- **Zero-secret laptop/repo rule:** No tokens, passwords, or service-account JSONs in git or IDE `mcp.json` (`am-secrets`).
- **Default-deny RBAC:** Every tool in `AM MCP Hub` must declare `plugin`, `required_roles`, and `required_scope` (`mcp:tools` for read, `mcp:write` for mutations).
- **Per-env isolation:** `dev`, `preprod`, and `prod` `AM MCP Hub` instances must resolve env-specific upstream URLs and Vault paths; `prod` write tools require `am-admin` or `jarvis-prod-approver`.
- **Finance scope:** `finance` plugin contains **only** `am-fin-agent` (1-to-1 with live users; `upstox` and `am-asrax-product` live in separate internal plugins).
- **Explicit removals:** Drop `ewaybill`, `gstr` (`gstin_check.py`), and `apple-developer-mcp` completely (do not migrate to `AM MCP Hub`).

---

## Review Focus (Superpowers Gap Audit)

The following 6 real-world failure modes / gaps were identified during plan review and are pinned to tasks below:

1. **Hardcoded `dev` upstream URLs in `upstream_mcp.py`:** `DEFAULT_UPSTREAMS` currently hardcodes `*-dev.*.svc.cluster.local` URLs — in `preprod`/`prod` this would cross-talk into `dev`. *Fix in Task 2: env-parameterized URL builder using `APP_ENV` / `HUB_ENV`.*
2. **`amctl` hooks, doctor, and skills referencing deleted launchers:** Removing 45+ launchers without updating `amctl/ai-catalog/hooks/`, `creds.py` (`creds_doctor`), and `ai-catalog/skills/platform/am-mcp/` breaks `am ai status` and `am creds doctor`. *Fix in Task 6.*
3. **`INVENTORIED_SLUGS` & `seed.py` drift in `am-mcp-hub`:** Splitting `tooling`, adding `novu`, `tempo`, `am-dev-agent`, moving `am-mcp-server` to `platform`, and dropping `ewaybill`/`gstr` will fail inventory tests unless `plugin_registry.py`, `seed.py`, and `tests/` are updated together. *Fix in Task 2 & Task 4.*
4. **Missing Vault mappings for newly ported bridges:** Porting `novu`, `n8n`, `zoho`, `postman`, `growthbook`, `bytebase`, `play-console`, `codemagic`, `upstox`, `linkedin`, `meta`, `youtube`, `stitch`, `gemini-media`, `cloudflare`, `subscription`, `openproject`, `am-asrax-corp`, `keycloak` requires `helm/vault-mappings.yaml` entries per env. *Fix in Task 3.*
5. **`am-dev-agent` FastMCP JWT forwarding:** `am-dev-agent` mounts FastMCP (`src/am_dev_agent/mcp/base.py`); `AM MCP Hub` upstream config must forward the user JWT and match `am-dev-agent` auth expectations. *Fix in Task 2.*
6. **`amctl/packages/asrax-mcp` & `asrax-setup` stale templates:** NPM packages still ship old `credentials.env.example` keys. *Fix in Task 6.*

---

## Per-Env Tools × Roles × Read/Write Policy Matrix (`AM MCP Hub` + `am-mcp-core`)

`is_tool_allowed(ctx, tool, env)` evaluates **(environment, role, plugin/tool, read|write)** — never just global role alone:

| Role | `dev` | `preprod` | `prod` |
| :--- | :--- | :--- | :--- |
| **`am-user`** *(live users)* | **Denied (`403`)** | **Denied (`403`)** | `finance` (`am-fin-agent`) only |
| **`am-viewer`** | Read-only: `platform` (status), `observability` | Read-only: `observability` | Read-only: `observability` (no write) |
| **`team-apps`** | **Read + Write**: `developer`, `notifications`, `workflows`, `market-data`, `product`, `finance`, `corp`; Read: `observability` | **Read-only**: `developer`, `observability`, `notifications`, `workflows` (writes `403`) | **Read-only**: `observability`, `developer` status (all writes `403`) |
| **`team-platform`** | **Read + Write**: `platform`, `infra`, `observability`, `workflows`, `developer` | **Read-only**: `platform`, `infra`, `observability`, `workflows` (writes require `am-ops`/`am-admin`) | **Read-only**: `observability`, `infra` status (writes `403`) |
| **`team-data`** | **Read + Write**: `data` | **Read-only**: `data` | **Read-only**: `data` |
| **`marketing`** | **Read + Write**: `marketing` | **Read + Write**: `marketing` (publish gated) | **Read** + gated publish (`marketing`) |
| **`am-ops`** | **Read + Write**: all non-`identity` write ops | **Read + Write**: `infra`, `observability`, `workflows`, `support`, `billing`, `release`, `notifications` | **Read** + controlled ops (`support`, `billing`, `notifications`; infra/identity writes require `am-admin` / `jarvis-prod-approver`) |
| **`jarvis-*`** | `jarvis-operator` / `approver`: operate + approve in `dev` | `jarvis-approver`: approve `preprod` | `jarvis-prod-approver`: approve `prod` only; `jarvis-viewer`: read-only |
| **`am-admin`** | Full Read + Write | Full Read + Write | Full Read + Write (break-glass / audited) |

---

## Complete Plugin, Tool, `amctl` vs `AM MCP Hub` & RBAC Matrix (All 49 Launchers + New Additions)

| Target Plugin | Integration / Slug | In `amctl` Today? | In `AM MCP Hub` (`am-mcp-hub`) Today? | Target RBAC Roles | Action / Left to Be Done |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`platform`** | `am-mcp-hub` (hub core) | `asrax-mcp` + `asrax_mcp_remote.py` *(old)* | **Yes** (`hub_status`, `plugin_status`) | `am-viewer`, `team-platform`, `am-ops`, `am-admin` *(remove `am-user`)* | Remove `am-user` from `platform`; replace old `asrax-mcp` / `asrax_mcp_remote.py` with `am-mcp-hub-{dev,preprod,prod}` in `amctl`. |
| **`platform`** | `am-mcp-server` | `am-mcp-server-mcp` + stdio proxy | **Partial** (`upstream_mcp.py` under `finance`) | `team-apps`, `team-platform`, `am-ops`, `am-admin` | Move from `finance` -> `platform`; env-aware URL. |
| **`platform`** | `litellm` | `litellm-mcp` + bridge | **Partial** (health/models only) | `team-platform`, `am-ops`, `am-admin` | Port full `litellm_mcp_bridge.py` tools; remove from `amctl`. |
| **`platform`** | `vault` (`vault-kind-nonprod`) | 2 launchers + SSH tunnel | **Partial** (basic adapter) | `team-platform`, `am-ops`, `am-admin` (write: `am-admin`) | Consolidate to env-scoped `vault` in `AM MCP Hub`; remove from `amctl`. |
| **`finance`** | `am-fin-agent` | `am-fin-agent-mcp` | **Yes** (`upstream_mcp.py`) | `am-user` *(live users)*, `team-apps`, `am-ops`, `am-admin` | **Only** integration in `finance`; `visibility="subscriber"`; env-aware URL; `am-fin-agent` handles downstream system integration; remove launcher from `amctl`. |
| **`market-data`** *(new)* | `upstox` | `upstox-mcp` | **No** | `team-apps`, `am-ops`, `am-admin` *(internal only — NOT `am-user`)* | Move out of `finance`; add Vault-backed internal `upstox` adapter in `AM MCP Hub`; live users reach it only via `am-fin-agent`; remove launcher from `amctl`. |
| **`product`** *(new)* | `am-asrax-product` | `am-asrax-product-mcp` | **No** | `team-apps`, `am-ops`, `am-admin` *(internal only — NOT `am-user`)* | Move out of `finance`; add internal adapter/upstream in `AM MCP Hub`; remove launcher from `amctl`. |
| **`notifications`** *(new)* | `novu` | **No (Missing)** | **No (Missing)** | `team-apps`, `am-ops`, `am-admin` | **Build new** `novu` adapter (templates, subscribers, triggers, delivery/inbox) via Vault; wire to `am-notification`. |
| **`notifications`** *(new)* | `am-engage` | `am-engage-mcp` + bridge | **No** | `team-apps`, `am-ops`, `am-admin` | Port `am_engage_mcp_bridge.py` under `notifications`; remove from `amctl`. |
| **`observability`** | `grafana` | `grafana-mcp` | **Partial** (`/api/health` only) | `access-grafana-viewer`/`editor`/`admin`, `team-platform`, `am-ops`, `am-admin` | Expand to dashboard/datasource/alert query tools via Vault; remove from `amctl`. |
| **`observability`** | `prometheus` | `prometheus-mcp` | **Partial** (`/-/healthy` only) | `access-grafana-viewer`, `team-platform`, `am-ops`, `am-admin` | Expand to PromQL query tools; remove from `amctl`. |
| **`observability`** | `langfuse` | `langfuse-mcp` | **Partial** (`/api/public/health` only) | `team-platform`, `team-apps`, `am-ops`, `am-admin` | Expand to trace/prompt/score tools via Vault; remove from `amctl`. |
| **`observability`** | `tempo` | **No (Missing)** | **No (Missing)** | `access-grafana-viewer`, `team-platform`, `am-ops`, `am-admin` | **Build new** `tempo` adapter (TraceQL search, get trace by ID, service graph). |
| **`workflows`** | `temporal` | `temporal-mcp` | **No** | `team-platform`, `access-qa-portal`, `am-ops`, `am-admin` | Add env-scoped Temporal adapter in `AM MCP Hub`; remove from `amctl`. |
| **`workflows`** | `n8n` (`n8n-preprod`) | 2 launchers | **No** (was in `tooling`) | `team-platform`, `am-ops`, `am-admin` | Build env-scoped `n8n` adapter via Vault; remove both launchers from `amctl`. |
| **`developer`** | `am-dev-agent` | **No (Missing)** | **No (Missing)** | `team-apps`, `team-platform`, `am-ops`, `am-admin` | **Add** `am-dev-agent` FastMCP upstream in `upstream_mcp.py` (env-aware URL, `forward_user_jwt`). |
| **`developer`** | `am-qa-agent` | `am-qa-agent-mcp` + bridges | **Yes** (`upstream_mcp.py`) | `access-qa-portal`, `team-apps`, `am-ops`, `am-admin` | Env-aware URL; remove bridges/launcher from `amctl`. |
| **`developer`** | `am-tool-agent` | `am-tool-agent-mcp` + bridge | **Yes** (`upstream_mcp.py`) | `team-apps`, `am-ops`, `am-admin` | Env-aware URL; remove bridge/launcher from `amctl`. |
| **`developer`** | `postman` | `postman-mcp` | **No** (was in `tooling`) | `team-apps`, `access-qa-portal`, `am-ops`, `am-admin` | Add Vault-backed Postman adapter; remove from `amctl`. |
| **`developer`** | `growthbook` | `growthbook-mcp` | **No** (was in `tooling`) | `team-apps`, `am-ops`, `am-admin` | Add Vault-backed GrowthBook adapter; remove from `amctl`. |
| **`developer`** | `bytebase` | `bytebase-mcp` | **No** (was in `tooling`) | `access-bytebase-user` (read), `access-bytebase-dba` (write), `am-admin` | Add Vault-backed Bytebase adapter with read/DBA split; remove from `amctl`. |
| **`release`** *(new)* | `play-console` | `play-console-mcp` | **No** (was in `tooling`) | `access-release` *(new)*, `am-ops`, `am-admin` | Port Play Console adapter using Vault SA JSON; remove from `amctl`. |
| **`release`** *(new)* | `codemagic` | `codemagic-mcp` + bridge | **No** (was in `tooling`) | `access-release` *(new)*, `team-apps` (read), `am-ops`, `am-admin` | Port `codemagic_mcp_bridge.py` with Vault token; remove from `amctl`. |
| **`support`** | `am-support-agent` | `am-support-agent-mcp` + bridge | **Yes** (`upstream_mcp.py`) | `am-ops`, `am-admin` | Env-aware URL; remove bridge/launcher from `amctl`. |
| **`support`** | `zoho`, `zoho-cliq` | 2 launchers + 2 bridges | **No** (was in `tooling`) | `am-ops`, `am-admin` | Port `zoho_mcp_remote.py` & `zoho_cliq_mcp_bridge.py` via Vault; remove from `amctl`. |
| **`marketing`** | `asrax-studio` | `asrax-studio-mcp` | **Yes** (`upstream_mcp.py`) | `marketing`, `access-asrax-studio`, `am-ops`, `am-admin` | Env-aware URL; remove launcher from `amctl`. |
| **`marketing`** | `mkt-agent`, `postiz` | — | **Yes** (`upstream_mcp.py`) | `marketing`, `am-ops`, `am-admin` | Env-aware URLs. |
| **`marketing`** | `linkedin`, `linkedin-profiles`, `meta`, `youtube`, `stitch` | 5 launchers + 4 bridges | **No** | `marketing`, `am-ops`, `am-admin` | Port all 5 to `AM MCP Hub` via Vault; remove from `amctl`. |
| **`data`** | `google-workspace` (`gmail`, `google-drive`, `google-oauth`) | 4 launchers + 3 bridges | **Yes** (`google_workspace.py`) | `team-data`, `access-corp-docs`, `am-ops`, `am-admin` | Verify full tool parity; remove 4 launchers/bridges from `amctl`. |
| **`data`** | `gemini-media` | `gemini-media-mcp` + bridge | **No** | `team-data`, `marketing`, `am-ops`, `am-admin` | Port `gemini_media_mcp_bridge.py` via Vault; remove from `amctl`. |
| **`infra`** | `argocd` (`argocd-prod`) | 2 launchers + bridge | **Partial** (`/api/version` only) | `team-platform`, `am-ops`, `am-admin` | Consolidate env-scoped `argocd`; port full `argocd_mcp_bridge.py`; remove from `amctl`. |
| **`infra`** | `kafka` | `kafka-mcp` + bridge | **Partial** (TCP ping only) | `access-kafka-ui`, `team-platform`, `am-ops`, `am-admin` | Port full `kafka_mcp_bridge.py` (write gated); remove from `amctl`. |
| **`infra`** | `minio` | `minio-mcp` + bridge | **Partial** (health only) | `access-minio-read`/`write`, `team-platform`, `am-ops`, `am-admin` | Port full `minio_mcp_bridge.py` with read/write split; remove from `amctl`. |
| **`infra`** | `cloudflare` | `cloudflare-mcp` + bridge | **No** | `team-platform`, `am-ops`, `am-admin` | Port `cloudflare_mcp_remote.py` / CF API adapter via Vault; remove from `amctl`. |
| **`infra`** | `google-cloud` | `google-cloud-mcp` | **No** | `team-platform`, `am-ops`, `am-admin` | Add Vault SA-backed GCP adapter; remove MCP launcher from `amctl`. |
| **`identity`** | `keycloak` (`keycloak-kind-nonprod`) | 2 launchers + bridge | **No** | `am-ops` (read), `am-admin` (write) | Consolidate env-scoped `keycloak`; port `keycloak_mcp_bridge.py` (~40 tools); remove from `amctl`. |
| **`billing`** | `subscription` | `subscription-mcp` + bridge | **No** | `am-ops`, `am-admin` | Port `subscription_mcp_bridge.py` via Vault; remove from `amctl`. |
| **`jarvis`** *(new)* | `jarvis-api` (Asrax Jarvis) | **No (Missing)** | **No (Missing)** | `jarvis-viewer` (read), `jarvis-operator` (dev), `jarvis-approver`, `jarvis-admin`, `jarvis-prod-approver` (prod) | Add `jarvis` plugin & `jarvis-api` adapter/upstream in `AM MCP Hub` (missions, sessions, traces, approvals) using existing `jarvis-*` roles in `role_catalog.py`; keep `jarvis-api` consuming `AM MCP Hub` per-env. |
| **`corp`** | `am-asrax-corp` | `am-asrax-corp-mcp` + bridge | **No** | `access-corp-docs`, `am-ops`, `am-admin` | Port `asrax_corp_mcp_bridge.py`; remove from `amctl`. |
| **`corp`** | `openproject`, `karakeep` | `openproject-mcp` | **Partial** (`karakeep` upstream) | `team-apps`, `access-corp-docs`, `am-ops`, `am-admin` | Move out of `tooling` -> `corp`; add `openproject` adapter; remove from `amctl`. |
| **`developer`** | `github` | `github-mcp` + bridge | **Yes** (`registry.py`) | `team-apps`, `team-platform`, `am-ops`, `am-admin` | Gate all GitHub MCP tools via `AM MCP Hub` (Vault/PAT); remove `github-mcp` launcher from IDE `mcp.json` (keep `GITHUB_PERSONAL_ACCESS_TOKEN` in `~/.asrax/credentials.env` for `am deploy`/`am gitops` CLI only). |
| **`developer`** | `gitnexus` | IDE baseline (`_BASELINE`) | **No (Missing)** | `team-apps`, `team-platform`, `am-ops`, `am-admin` | Add `gitnexus` upstream/adapter in `AM MCP Hub` (`developer` plugin); remove local `gitnexus` from `amctl` `mcp_sync.py` so IDE `mcp.json` has **only** `AM MCP Hub`. |
| *(Drop)* | `ewaybill`, `gstr` (+ `gstin_check.py`), `apple-developer-mcp` | 3 launchers + 3 bridges | **No** | — | **Delete completely** from `amctl` and `~/.asrax`; do not migrate. |

---

## Bite-Sized Implementation Tasks

### Task 1: Backup `~/.asrax` (Safety Gate)
**Files / Targets:** `%USERPROFILE%\.asrax` -> backup archive outside `.asrax`
- [ ] **Step 1:** Create timestamped zip backup of `%USERPROFILE%\.asrax` to `%USERPROFILE%\asrax-backup-<timestamp>.zip`.
- [ ] **Step 2:** Verify archive integrity (`Expand-Archive` test / entry count check) and confirm `kubeconfig.*`, `credentials.env`, `secrets/`, and `tokens.*.json` are inside.

### Task 2: Extract Shared Library (`am-mcp-core`) & Refactor `AM MCP Hub` Plugin/RBAC
**Files:**
- Create: `am-platform/libraries/am-mcp-core/` (env URLs, role/plugin constants, JWT/token helpers, IDE config schema — consumed by both `am-mcp-hub` and `amctl`)
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/services/role_catalog.py`
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/services/plugin_registry.py`
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/adapters/upstream_mcp.py`
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/services/seed.py`
- Test: `am-platform/am-mcp-hub/tests/test_plugin_rbac.py`
- [ ] **Step 1:** Write failing unit tests asserting: (a) `tooling` plugin no longer exists, (b) `finance` contains **only** `am-fin-agent`, (c) a live user with `am-user` sees **only** `am-fin-agent` tools in **`prod`**, gets **`403` in `dev` and `preprod`**, and gets `403` on `platform`, `market-data` (`upstox`), `product` (`am-asrax-product`), and all other plugins, (d) **per-env RBAC**: e.g. `team-apps` / `team-platform` can run write tools in `dev` but get `403` on write tools in `prod` (read-only in `prod`), (e) `notifications` (`novu`, `am-engage`), `release` (`play-console`, `codemagic`), `observability` (`tempo`), `workflows` (`temporal`, `n8n`), `developer` (`am-dev-agent`, `github`, `gitnexus`), `market-data` (`upstox`), `product` (`am-asrax-product`), and `jarvis` (`jarvis-api`) are registered, (f) `ewaybill`/`gstr` are absent, (g) upstream URLs resolve per `HUB_ENV` (`dev`/`preprod`/`prod`).
- [ ] **Step 2:** Run `pytest` to verify failure.
- [ ] **Step 3:** Create `am-mcp-core` shared library; remove `am-user` from `platform` and set `am-fin-agent` `visibility="subscriber"` + `required_roles=("am-user", "team-apps", "am-ops", "am-admin")`; replace `tooling` in `plugin_registry.py`; add `am-dev-agent` + env-aware URL resolution in `upstream_mcp.py`; update `DEFAULT_INTEGRATIONS` in `seed.py`.
- [ ] **Step 4:** Run `pytest` to verify pass.

### Task 3: Port All Remaining Bridges & Build New Adapters (`novu`, `tempo`) in `AM MCP Hub`
**Files:**
- Create: `am-platform/am-mcp-hub/am_mcp_hub/adapters/novu.py`, `tempo.py`, `n8n.py`, `temporal.py`, `keycloak.py`, `zoho.py`, `postman.py`, `growthbook.py`, `bytebase.py`, `release.py`, `marketing_social.py`, `cloudflare.py`, `subscription.py`, `corp.py` (grouped cleanly by domain, <=500 lines/file)
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/adapters/registry.py` (expand `litellm`, `vault`, `grafana`, `prometheus`, `langfuse`, `argocd`, `kafka`, `minio` from health-only to full tools)
- Modify: `am-platform/am-mcp-hub/helm/vault-mappings.yaml` & `values.{dev,preprod,prod}.yaml`
- Test: `am-platform/am-mcp-hub/tests/test_adapters_rbac.py`
- [ ] **Step 1:** Write failing RBAC & registration tests for every ported/new adapter (read role allowed, wrong role denied `403`, write tool requires `mcp:write` + write role).
- [ ] **Step 2:** Implement adapters porting tool logic from `amctl/ai-catalog/mcp/bridges/*.py` with Vault-backed env config.
- [ ] **Step 3:** Update `helm/vault-mappings.yaml` with Vault paths for all adapters; verify Vault keys exist in cluster before proceeding to Task 6.
- [ ] **Step 4:** Run `pytest` in `am-platform/am-mcp-hub` to verify all pass.

### Task 4: Clean `amctl` MCP Catalog & Simplify Per-Env Sync
**Files:**
- Delete: all 49 non-hub launchers in `amctl/ai-catalog/mcp/launchers/` and 32 bridges in `amctl/ai-catalog/mcp/bridges/` (keep only per-env `AM MCP Hub` connection)
- Modify: `amctl/src/am_cli/mcp_sync.py` (sync **only** the 3 per-env entries: `am-mcp-hub-dev`, `am-mcp-hub-preprod`, `am-mcp-hub-prod` — no local `github-mcp` or `gitnexus`)
- Modify: `amctl/src/am_cli/creds.py` (manage only `GITHUB_PERSONAL_ACCESS_TOKEN` for CLI/GitOps, `kubeconfig.*`, and `am mcp login` tokens)
- Modify: `amctl/packages/asrax-mcp/`, `amctl/packages/asrax-setup/` (bundle slim `am-mcp-core` / per-env `AM MCP Hub` config + `am ai sync` bootstrap so teammates install rules, skills, and `AM MCP Hub` in one command)
- Keep & clean: `amctl/ai-catalog/skills/includes.yaml` (`superpowers`, `ui-ux-pro-max`, `remotion`, `hyperframes`, `lemo-opuscar`) + AM-owned `rules/` & `skills/` (remove stale per-service MCP launcher docs, update `am-mcp` / `amctl` skills for `AM MCP Hub`)
- Enhance: `amctl/ai-catalog/rules/core/` & `amctl/ai-catalog/hooks/gate_am_mcp.py` to read role/env metadata via `am-mcp-core` and enforce an extra client-side read vs write confirmation/safety gate per env (`dev`/`preprod`/`prod`)
- Modify: `amctl/ai-catalog/skills/platform/am-mcp/SKILL.md`, `amctl/README.md`
- Test: `amctl/tests/test_mcp_sync.py`
- [ ] **Step 1:** Write failing tests in `amctl/tests/` verifying `mcp_sync` outputs **only** `am-mcp-hub-dev`, `am-mcp-hub-preprod`, and `am-mcp-hub-prod` (zero local launchers) and `creds_doctor` checks only GitHub PAT (CLI) + kubeconfigs + hub tokens.
- [ ] **Step 2:** Remove migrated/dropped launchers and bridges from `amctl/ai-catalog/mcp/`.
- [ ] **Step 3:** Update `mcp_sync.py`, `creds.py`, `packages/`, and `am-mcp` docs.
- [ ] **Step 4:** Run `am test` / `pytest` in `amctl` to verify pass.

### Task 5: Clean `~/.asrax` & Re-Sync End-to-End
**Targets:** `%USERPROFILE%\.asrax`
- [ ] **Step 1:** Verify Task 1 backup exists and Task 3 Vault secrets are populated.
- [ ] **Step 2:** Remove obsolete launchers from `~/.asrax/bin/` and strip migrated service keys from `~/.asrax/credentials.env` / `credentials.vault.env` (keeping `GITHUB_PERSONAL_ACCESS_TOKEN`, `kubeconfig.*`, `tokens.{dev,preprod,prod}.json`).
- [ ] **Step 3:** Run `am ai install`, `am ai sync`, `am creds doctor`, and `am mcp login --env dev` (and `preprod`/`prod`).
- [ ] **Step 4:** Smoke-test `tools/list` and `tools/call` against `AM MCP Hub` across roles to confirm RBAC and zero missing tools.
