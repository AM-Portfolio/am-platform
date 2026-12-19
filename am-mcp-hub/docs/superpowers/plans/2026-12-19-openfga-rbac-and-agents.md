# OpenFGA Authorization, `am-supops` & AI Agent Service Accounts Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers-subagent-driven-development` or `superpowers-executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace buried Python `if/elif` RBAC logic with **OpenFGA (`openfga/openfga`)** as the single visual, auditable authorization control plane for `am-mcp-hub` and `am-gateways`, while onboarding `am-supops` (`infra`) and provisioning dedicated Keycloak `*-svc` service accounts for `am-dev-agent`, `jarvis-api`, `am-qa-agents`, `am-mkt-agents`, and `am-support-agent`.

**Architecture:**
- **Keycloak (Authentication + Identity/Roles):** Issues JWTs for human users (`am mcp login`) and `*-svc` service accounts (`client_credentials`), carrying canonical roles (`am-admin`, `am-ops`, `team-apps`, `team-platform`, `am-user`, `access-support`, `jarvis-*`, etc.) and scopes (`mcp:read`, `mcp:tools`, `mcp:write`).
- **Loose-Coupled Authorization (`am-platform-security` `AuthorizationEngine` Port):**
  - **Primary (`OpenFGAEngine`):** Evaluates against self-hosted OpenFGA (`openfga/openfga`) when configured & healthy, giving a visual Web UI + per-user/per-agent tuple grants.
  - **Built-in Fallback (`YamlPolicyEngine` via `rbac-policy.yaml`):** Evaluates the exact same declarative `role × env × service × read|write` matrix in-process when OpenFGA is not deployed, disabled (`AUTHZ_BACKEND=yaml`), or unreachable (`OPENFGA_FALLBACK_YAML=true`) — zero hard dependency on OpenFGA being up, and zero buried Python `if/elif` chains.
  - **Single Source of Truth:** `seed_openfga.py` seeds OpenFGA directly from `rbac-policy.yaml` so YAML fallback and OpenFGA never drift.

**Tech Stack:** OpenFGA (`openfga/openfga:latest`, Helm/K8s + Postgres), `openfga-sdk` (Python async), `am-platform-security`, `am-mcp-hub`, Keycloak Admin REST, HashiCorp Vault.

---

## Global Constraints

- **Loose Coupling + Safe Fallback:** `am-platform-security` uses an `AuthorizationEngine` interface (`OpenFGAEngine` + `YamlPolicyEngine`). If OpenFGA is down or not yet deployed, it falls back to `rbac-policy.yaml` (never fails open; still enforces strict RBAC) so services/UI remain usable.
- **No Buried Role Logic:** All `(role/agent, env, service, reader|writer)` permissions live in `rbac-policy.yaml` / `model.fga` in Git (and OpenFGA UI), never in Python `if/elif` chains.
- **One Workload = One Identity:** Every AI agent gets its own Keycloak `client_credentials` client (`*-svc`) and Vault secret path; never share secrets or human tokens.
- **Live-User Isolation:** `am-user`-only accounts only have `reader` on `service_env:prod#finance` (`am-fin-agent`) — zero `dev`/`preprod` access and zero `platform` access.
- **Protected OpenFGA UI/API:** OpenFGA Playground/API is never exposed unauthenticated on the public internet; in-cluster services call it with `OPENFGA_API_TOKEN` from Vault.

---

## Review Focus (Superpowers Gap Audit)

1. **Postgres Schema Permission Trap:** As seen in `am-identity-dev`, `dig_vault_seed` cannot `CREATE SCHEMA` on `/postgres`. OpenFGA must use a dedicated `openfga_{env}` database/schema owned by its user, with `openfga migrate` run as an initContainer/Job before the server starts.
2. **Public Tool Bypass for `am-user`:** `visibility="public"` in `registry.py` previously bypassed `am-user` restrictions. Moving every tool check (including `hub_status` / `catalog_*`) through OpenFGA `service_env` relations guarantees `am-user` has **0 tools** in `dev`/`preprod` and only `finance` in `prod`.
3. **Keycloak Built-In Role Noise:** Keycloak adds `default-roles-*`, `offline_access`, and `uma_authorization`. `am-platform-security` must strip these before checking OpenFGA tuples, and must never inject `am-viewer` for `am-user`-only accounts.
4. **Latency on `tools/list` (227+ tools):** Calling OpenFGA `Check` 227 times sequentially per `tools/list` would add latency. Use OpenFGA **`BatchCheck`** (1 HTTP call for all unique `(plugin, is_write)` pairs — ~17–34 checks total) or **`ListObjects`** (`list_objects(user, relation="reader", type="service_env")`)!
5. **GitOps vs UI Tuple Drift:** Base role tuples (`role:team-apps#writer@service_env:dev/developer`) must be idempotently seeded from Git (`tuples.yaml`) on deploy, while ad-hoc per-user/per-agent exceptions (`user:alice#reader@service_env:prod/observability`) can be added/revoked in the OpenFGA UI without overwriting base tuples.
6. **`am-supops` Per-Env Auth:** `am-supops` requires `SUPOPS_MCP_TOKEN` per env (`dev`/`preprod`/`prod`) in `am-mcp-hub/helm/vault-mappings.yaml`, seeded in Vault before pod rollout.

---

## OpenFGA Authorization Model (`model.fga`)

```fga
model
  schema 1.1

type user

type role
  relations
    define assignee: [user]

type env
  relations
    define member: [user, role#assignee]

type service_env
  relations
    define admin: [role#assignee, user]
    define writer: [role#assignee, user] or admin
    define reader: [role#assignee, user] or writer
```

- **Object naming:** `service_env:dev/developer`, `service_env:prod/finance`, `service_env:dev/infra`, `service_env:preprod/supops`, etc. (or `service_env:dev/am-gateways-orders` for `am-gateways`).
- **Principal passed by `am-platform-security`:** `user:<email_or_client_id>` plus expanded `role:<canonical_role>` checks (via `BatchCheck` / `contextual_tuples` from the validated Keycloak JWT!).
  - *Key benefit:* Using OpenFGA `contextual_tuples` (`user:<sub_or_client> -> assignee -> role:<jwt_role>`) means **Keycloak remains the live source of truth for who has which role**, while **OpenFGA stores and visualizes which role/user/agent has `reader` or `writer` on which `service_env`**!

---

## Bite-Sized Implementation Tasks

### Task 1: Deploy OpenFGA (`openfga/openfga`) on `am-dev-apps` (and Helm Chart for `preprod`/`prod`)
**Files:**
- Create: `am-gitops/charts/openfga/` (or Helm release using official `openfga/openfga` chart)
- Create: `am-gitops/dev/apps/openfga.yaml` & `am-gitops/dev/values/openfga.yaml`
- Create: `am-platform/infra/openfga/model.fga`
- Create: `am-platform/infra/openfga/seed_openfga.py` (reads `am-platform-security/rbac-policy.yaml` as single source of truth)
- [ ] **Step 1:** Create dedicated `openfga_dev` database/schema in `postgres.asrax.in` and seed `OPENFGA_DATASTORE_URI` + `OPENFGA_API_TOKEN` in Vault (`apps/data/dev/services/openfga`).
- [ ] **Step 2:** Deploy `openfga` pod (`am-apps-dev`), run `openfga migrate`, and expose Playground UI behind Cloudflare Access (`openfga-dev.asrax.in`).
- [ ] **Step 3:** Push `model.fga` and run `seed_openfga.py` (from `rbac-policy.yaml`) to write all base `role -> reader/writer -> service_env` tuples; verify in OpenFGA UI + `.fga.yaml` test suite (`openfga model test`).

### Task 2: Replace Python `if/elif` RBAC in `am-platform-security` with `AuthorizationEngine` (`OpenFGAEngine` + `YamlPolicyEngine` Fallback)
**Files:**
- Modify: `am-platform/libraries/am-platform-security/pyproject.toml` (add `pyyaml`)
- Create: `am-platform/libraries/am-platform-security/am_platform_security/rbac-policy.yaml` (single declarative source of truth)
- Create: `am-platform/libraries/am-platform-security/am_platform_security/openfga_client.py` (`OpenFGAEngine` + `YamlPolicyEngine` + `AuthorizationEngine` protocol)
- Modify: `am-platform/libraries/am-platform-security/am_platform_security/rbac.py`
- Modify: `am-platform/libraries/am-platform-security/am_platform_security/dependencies.py`
- Test: `am-platform/libraries/am-platform-security/tests/test_openfga_rbac.py`
- [ ] **Step 1:** Write failing unit tests covering both engines and fallback:
  - `YamlPolicyEngine` enforces `rbac-policy.yaml`: `am-user` allowed only on `prod/finance` (`reader`), denied (`403`) on `dev/finance`, `dev/platform`, `prod/market-data`; `team-apps` R/W in `dev`, RO in `prod`.
  - `OpenFGAEngine` evaluates via `/stores/{id}/check` and `/batch-check`.
  - **Fallback test:** When OpenFGA is unreachable/times out and `OPENFGA_FALLBACK_YAML=true`, `AuthorizationEngine` automatically falls back to `YamlPolicyEngine` (logs a warning, enforces strict YAML RBAC, never fails open).
- [ ] **Step 2:** Implement `rbac-policy.yaml`, `YamlPolicyEngine`, and `OpenFGAEngine` using `contextual_tuples` from `canonicalize_roles(ctx.roles)` + `batch_check` for `tools/list`.
- [ ] **Step 3:** Run `pytest` to verify all pass.

### Task 3: Wire `am-mcp-hub` to `am-platform-security` OpenFGA + Onboard `am-supops`
**Files:**
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/services/plugin_registry.py` (add `supops` to `infra` + `INVENTORIED_SLUGS`)
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/adapters/upstream_mcp.py` (add `supops` per-env URL + `bearer_env` `SUPOPS_MCP_TOKEN`)
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/adapters/registry.py` (use OpenFGA `batch_check` for `tools/list` and `check` for `tools/call`)
- Modify: `am-platform/am-mcp-hub/am_mcp_hub/services/role_catalog.py` (add `access-support`)
- Modify: `am-platform/am-mcp-hub/helm/vault-mappings.yaml` (add `SUPOPS_MCP_TOKEN`, `OPENFGA_API_URL`, `OPENFGA_STORE_ID`, `OPENFGA_API_TOKEN`)
- Test: `am-platform/am-mcp-hub/tests/test_openfga_hub.py`
- [ ] **Step 1:** Write failing tests verifying `supops` is under `infra`, `access-support` exists, and `tools/list` uses `OpenFGAAuthorizer.batch_check`.
- [ ] **Step 2:** Implement changes, seed `SUPOPS_MCP_TOKEN` + OpenFGA env vars in `dev` Vault, and run `pytest`.

### Task 4: Provision 5 Dedicated Keycloak AI Agent Service Accounts (`*-svc`)
**Files:**
- Create: `am-platform/am-identity/scripts/add_agent_service_accounts.py`
- [ ] **Step 1:** Idempotently create `am-dev-agent-svc`, `jarvis-api-svc`, `am-qa-agents-svc`, `am-mkt-agents-svc`, `am-support-agent-svc` in `am-dev-realm` (with `serviceAccountsEnabled=True`, `standardFlowEnabled=False`, `publicClient=False`) and assign their exact least-privilege realm roles.
- [ ] **Step 2:** Write each agent's `client_id` & `client_secret` directly into Vault (`apps/data/dev/services/<agent>`).
- [ ] **Step 3:** Smoke-test live `client_credentials` token → `https://mcp-dev.asrax.in/mcp` `tools/list` for each of the 5 agents, confirming each sees **only** its allowed domain tools and `403` on others.

### Task 5: Wire `am-gateways` to OpenFGA via `am-platform-security`
**Files:**
- Modify: `am-gateways` auth middleware / route dependencies (`require_env_access("<service>", ...)`)
- [ ] **Step 1:** Add `OPENFGA_API_URL`, `OPENFGA_STORE_ID`, `OPENFGA_API_TOKEN` to `am-gateways` Helm/Vault config.
- [ ] **Step 2:** Add `service_env` entries for `am-gateways` APIs in `rbac-policy.yaml` (and re-run `seed_openfga.py`), then verify `GET` vs `POST`/`DELETE` enforcement in `dev`.
