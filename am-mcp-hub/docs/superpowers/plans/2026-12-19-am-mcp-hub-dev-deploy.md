# AM MCP Hub (`dev`) Vault Seeding & Deployment Plan

**Goal:** Feed all credentials from the `~/.asrax` backup and existing Vault paths into `apps/data/dev/services/am-mcp-hub`, fix Docker packaging for `am-mcp-core`, build/push the new `am-mcp-hub` image, roll it out to `dev`, and verify all MCP tools live on `https://mcp-dev.asrax.in`.

---

## Pre-Flight Blockers Found

1. **Vault CSI `FailedMount` risk:** `apps/data/dev/services/am-mcp-hub` currently has only `4` keys (`HUB_CLIENT_SECRET`, `HUB_ROLE_MAP`, `OIDC_TOKEN_URL`, `POSTIZ_API_KEY`), whereas [vault-mappings.yaml](file:///f:/am-repos/am-repos/am-platform/am-mcp-hub/helm/vault-mappings.yaml) maps `27` keys. Every mapped key must exist at `apps/data/dev/services/am-mcp-hub` before the pod starts.
2. **Docker build context (`am-mcp-hub/Dockerfile`):** `Dockerfile` builds with context `am-mcp-hub/` and does not yet include `am_mcp_core` (`am-platform/libraries/am-mcp-core`).
3. **Helm `HUB_ENV` & `am-mcp-hub` image roll:** `values.dev.yaml` should set `HUB_ENV: dev`, and `am-gitops/dev/image-tags/am-mcp-hub.yaml` must pin the newly built image tag so ArgoCD rolls it out cleanly.

---

## Execution Steps

### Step 1: Audit & Seed `apps/data/dev/services/am-mcp-hub` in Vault
- [ ] Read keys from `C:\Users\user\asrax-backup-20261219-041952.zip` (`credentials.env` + `credentials.d/*.env` + `secrets/`) and existing `apps/data/dev/{services,infra}/*` Vault paths.
- [ ] Map and write all `23` new keys into `apps/data/dev/services/am-mcp-hub` (using real credentials where present in backup/Vault, and explicit empty/placeholder only where a service is not yet configured in `dev` so Vault CSI never fails to mount):
  - `POSTMAN_API_KEY`, `GROWTHBOOK_SECRET_API_KEY`, `N8N_API_KEY`, `CLOUDFLARE_API_TOKEN`, `CODEMAGIC_API_TOKEN`, `OPENPROJECT_API_KEY`, `LINKEDIN_ACCESS_TOKEN`, `GEMINI_API_KEY`, `VAULT_TOKEN`, `KEYCLOAK_ADMIN_TOKEN`, `NOVU_API_KEY`, `AM_ENGAGE_API_KEY`, `BYTEBASE_TOKEN`, `GCP_ACCESS_TOKEN`, `SUBSCRIPTION_SERVICE_TOKEN`, `PLAY_CONSOLE_ACCESS_TOKEN`, `UPSTOX_ACCESS_TOKEN`, `ASRAX_PRODUCT_TOKEN`, `ZOHO_OAUTH_TOKEN`, `META_ACCESS_TOKEN`, `YOUTUBE_ACCESS_TOKEN`, `STITCH_API_KEY`, `ASRAX_CORP_TOKEN`.
- [ ] Verify all `27` keys exist in `apps/data/dev/services/am-mcp-hub` (print key names + `set`/`placeholder` only — never secret values).

### Step 2: Fix `am-mcp-hub` Docker Build & `values.dev.yaml`
- [ ] Vendor/include `am_mcp_core` in `am-mcp-hub` build (or copy `libraries/am-mcp-core` into `am-mcp-hub/packages/am-mcp-core` and add to `Dockerfile` + `pyproject.toml`) so `docker build` inside `am-mcp-hub/` succeeds standalone.
- [ ] Add `HUB_ENV: dev` to `am-mcp-hub/helm/values.dev.yaml`.
- [ ] Re-run `am-mcp-hub` `pytest` suite locally to confirm green.

### Step 3: Commit, Push & Build Image
- [ ] Commit & push `am-platform` (`feat/mcp-hub-plugins-roles`).
- [ ] Build & push `am-mcp-hub` image via GitHub Actions (`central-build-publish.yml`) — or local `docker build` + GHCR push once `GHCR_TOKEN` has `write:packages`.

### Step 4: Deploy to `dev` & Verify Pod + All MCP Tools
- [ ] Pin the new tag in `am-gitops/dev/image-tags/am-mcp-hub.yaml`, push `am-gitops` `main`, and run `am gitops sync am-mcp-hub --env dev`.
- [ ] Confirm `am-mcp-hub-dev` pod is `1/1 Running` (Vault CSI mounted cleanly, no `FailedMount` or `ModuleNotFoundError`).
- [ ] Smoke-test `https://mcp-dev.asrax.in/mcp/tools` and `POST /mcp` (`tools/list`, `hub_status`, `plugin_status`, `vault_list_secrets`, `novu_list_workflows`, `tempo_search_traces`, etc.) using `~/.asrax/tokens.dev.json`.
