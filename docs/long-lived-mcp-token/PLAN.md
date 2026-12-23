# PLAN — `long-lived-mcp-token`

| Field | Value |
|-------|--------|
| Kind | `feature` |
| Slug | `long-lived-mcp-token` |
| Lead repo | `am-platform` (`am-identity`, `am-mcp-hub`) |
| Other repos | `amctl`, `am-dev-agent`, `am-infra-automation` |
| Target env | `preprod` |
| Branch | `feature/long-lived-mcp-token` |
| Delivery rating | `10/10` |
| Design rating | `10/10` |
| Scorecard overall | `9.7/10` |
| Agent satisfied | `yes` |

Execute gate: **Delivery 10 + Design 10 + overall ≥ 9.5 + all dims ≥ 9.0 + Agent satisfied: yes** + user confirm. Agent satisfied ≠ product approved.

## Skill plan

| Phase | Skills | Why |
|-------|--------|-----|
| Plan | `am-requirement`, `am-repo-catalog`, `am-architecture-drawio` | Intake, catalog/README verification, multi-sheet themed architecture, scorecard loop |
| Implement | `am-service-api`, `am-vault-mappings`, `amctl` | OpenAPI-precise `/users/me/mcp-tokens` endpoints in `am-identity`, Vault KV-v2 policy/paths, `amctl` CLI + `am-dev-agent` runtime |
| Test | `am-postman`, `am-run-in-terminal` | Unit tests via `am test` / `pytest`, executable Postman/MCP Test Plan rows against `preprod` |
| Review | `am-code-review`, `am-deploy` | Security/secret-handling/corner-case review and Helm `preprod` deploy verification |

## Goal

1. Provide long-lived `amt_*` MCP tokens for `asrax mcp` (`am-mcp-hub-{dev,preprod,prod}`: `https://mcp-dev.asrax.in/mcp`, `https://mcp-preprod.asrax.in/mcp`, `https://mcp.asrax.in/mcp`) backed by Keycloak `offline_access` so users do not have to re-login via browser OAuth every day/session.
2. When deployed in `amctl` on VPS (for `am-dev-agent`), store and read the MCP token under HashiCorp Vault KV-v2 (`apps/data/{env}/agents/mcp-token`) with role-scoped access and zero local persistence on VPS (matching `amctl/src/am_cli/vault_kubeconfig.py`).

## Source plan (pointer)

| Field | Value |
|-------|--------|
| Origin | `none` (greenfield from user requirement) |
| Pointer | User prompt in session |
| Summary | 1) Mint/list/revoke long-lived `amt_*` tokens in `am-identity` reusing `OAuthStore` + Keycloak `offline_access`. 2) `am-mcp-hub` already verifies `amt_*` via `/internal/mcp-tokens/verify`. 3) `amctl` adds `am mcp token` and `am creds mcp-token push\|check\|exec` (zero local persistence). 4) `am-dev-agent` reads token from Vault in-memory/ephemeral `0600` temp on spawn. |
| Catalog | `am-platform` (`am-identity`, `am-mcp-hub` — domain: Identity, billing, user, MCP hub); `amctl` (domain: Platform ops and git); `am-dev-agent` (domain: Agents and QA); `am-infra` (domain: Platform ops and git) |
| Context files | `am-platform/README.md`, `am-platform/am-identity/.am.yaml`, `am-platform/am-mcp-hub/.am.yaml`, `amctl/README.md` (CLI + `~/.asrax` + `am mcp login`), `am-dev-agent/README.md`, `am-dev-agent/docs/AI.md` (Hub-only MCP, secrets via Vault, no `credentials.d` on VPS), `am-infra/README.md` |
| Analysis source | `am-platform`: `local`; `amctl`: `local`; `am-dev-agent`: `local`; `am-infra`: `local` |
| Coverage | `n/a` (greenfield) |
| AM gaps | Filled: feature map, latency/consistency, corner-case matrix, themed 7-sheet `architecture.drawio`, unit tests, executable Test Plan |

## Images

- `images/` — `n/a — not requested`

## Prerequisites (done / pending / blocked)

| Check | Status | Notes |
|-------|--------|-------|
| MCP needed / connected | Pending at Execute | `am-mcp-hub-preprod` + Postman MCP for Test Plan |
| Downstream APIs exist | Partial | `POST /internal/mcp-tokens/verify` exists in `am-identity`; `POST/GET/DELETE /users/me/mcp-tokens` to be added |
| Postman collection found | Pending at Execute | Analyze via `am-postman` before Execute; patch existing `am-identity` / `am-mcp-hub` collection |

## World-class feature map

### P0 — this slice

- `am-identity`: `POST /users/me/mcp-tokens`, `GET /users/me/mcp-tokens`, `DELETE /users/me/mcp-tokens/{token_id}` (mint/list/revoke long-lived `amt_*` with configurable `ttl_days` 1–365, default 90, bound to `resource` and `access_tier`, backed by Keycloak `offline_access`).
- `amctl`: `am mcp token create|list|revoke` and `am creds mcp-token push|check|exec` (role-scoped Vault KV-v2 `apps/data/{env}/agents/mcp-token`, zero local persistence).
- `am-dev-agent`: Fetch `amt_*` from Vault on spawn (`hub_sse_url()` enabled) with in-memory/ephemeral `0600` cleanup, zero `credentials.d` persistence, zero token logging.
- `am-infra-automation`: Vault policy `am-dev-agent-mcp-token-read` + Kubernetes auth role `am-dev-agent-mcp` scoped to `apps/data/${var.env}/agents/mcp-token` in `terraform/modules/core/apps-vault-csi-auth/main.tf`.

### P1 — next

- `amctl`: `am ai sync` opt-in token injection into IDE configs via `AM_MCP_HUB_TOKEN_<ENV>` or `am mcp token` cache.
- Expiry warning in `am mcp token list` and `am-dev-agent` health check when `expires_at` is within 7 days.

### P2 — later or never

- `am-modern-ui`: Web UI screen for managing personal MCP tokens.
- Per-tool granular scope attenuation beyond `read | create_read | full`.

## First-run / virtual value UX

- `N/A — Backend/CLI/Vault authentication feature; no seeded capital, empty books, or virtual money semantics.` (CLI onboarding flow is documented in Target journeys: `am mcp login` → `am mcp token create` → `am creds mcp-token push`.)

## Latency & consistency

- **Verification & cache lag:** `am-mcp-hub` caches `POST /internal/mcp-tokens/verify` responses for `min(60s, downstream_expires_in)` (`am_mcp_hub/services/mcp_tokens.py`). Revoking a token in `am-identity` propagates to `am-mcp-hub` within ≤ 60s.
- **Keycloak renewal:** `am-identity` (`oauth_store.py`) uses single-flight `renew_downstream(..., min_remaining=60)` (`_CLAIM_TTL = 60s`, `_RENEW_WAIT = 15s`). If Keycloak is unavailable, `am-identity` returns `503` and `am-mcp-hub` raises `McpCheckUnavailable` (`503`) so the client retains its `amt_*` token and retries.
- **Vault read timeout:** `amctl` Vault HTTP calls use `timeout=30s`; `am-dev-agent` runtime Vault fetch uses `timeout=5s` with short in-memory cache (`<= 300s`) and fails closed (does not fall back to `credentials.d` or dev Hub).

## Current system (verified)

- `am-platform/am-identity/am_identity/services/oauth_store.py`: `ACCESS_TTL = 900` (15m), `REFRESH_TTL = 30 * 24 * 3600` (30d). `issue_tokens(grant)` issues `amt_*` (15m) + `amr_*` (30d). `OAuthGrant` stores encrypted Keycloak `offline_access` `downstream_refresh`.
- `am-platform/am-identity/am_identity/db/models.py`: `identity_mcp` schema tables `oauth_clients`, `oauth_pending`, `oauth_grants`, `oauth_tokens` (`token_hash` PK, `grant_id` FK, `kind`, `expires_at`).
- `am-platform/am-identity/am_identity/services/downstream.py`: `DownstreamKeycloak.issue_for_user(user_id)` mints `openid offline_access` server-side via token-exchange; `revoke(refresh_token)` ends Keycloak session.
- `am-platform/am-identity/am_identity/api/mcp_token_router.py`: `POST /internal/mcp-tokens/verify` (restricted to `am-mcp-hub` service account) validates `amt_*`, checks `grant.audience`, auto-renews downstream Keycloak JWT via `renew_downstream`, returns `downstream_token`.
- `am-platform/am-mcp-hub/am_mcp_hub/services/auth.py`: `resolve_auth` blocks `amt_*` from Hub REST APIs (`403`); `_mcp_context` accepts `Bearer amt_...` on `/mcp` and calls `mcp_tokens.verify_mcp_token(token, f"{base}/mcp")`.
- `amctl/src/am_cli/mcp_sync.py`: `build_hub_mcp_entries(..., tokens=...)` supports injecting `"headers": {"Authorization": "Bearer <tok>"}` into IDE configs, but `build_desired_servers` does not pass `tokens`.
- `amctl/src/am_cli/vault_kubeconfig.py`: Role-scoped Vault KV-v2 `push|check|exec` with `ephemeral_kubeconfig` (`0600` temp file deleted on exit, zero local persistence).
- `am-dev-agent/src/am_dev_agent/adapters/coding/runtime.py` & `shared/config.py`: Passes `AM_MCP_HUB_SSE` to spawned `claude-code` / `codex` / `antigravity` when `hub_sse_url()` is set, but has no Vault MCP token fetch.

## Target journeys

1. **Laptop user (long-lived `amt_*`):** User runs `am mcp login --env preprod` once, then `am mcp token create --env preprod --label cursor-laptop --tier full --ttl-days 90`. `am-identity` mints `amt_*` (90d TTL) backed by Keycloak `offline_access` and returns it once. User configures `asrax mcp` (or `am ai sync`) and works for 90 days without daily browser OAuth.
2. **Operator pushes token to Vault for VPS:** Operator runs `am creds mcp-token push --env preprod --stdin` (or `--from-token`). `amctl` validates `amt_` prefix and writes to Vault KV-v2 `apps/data/preprod/agents/mcp-token`. Operator verifies with `am creds mcp-token check --env preprod` (no token printed or written locally).
3. **`am-dev-agent` on VPS:** On coding CLI spawn (`claude-code` / `codex` / `antigravity`), `am-dev-agent` reads `apps/data/{env}/agents/mcp-token` from Vault in memory and injects `AM_MCP_HUB_TOKEN` (or ephemeral `0600` MCP config deleted on exit). Zero `credentials.d` or disk persistence on VPS.
4. **Revocation:** User/operator runs `am mcp token revoke <token_id> --env preprod` (or `DELETE /users/me/mcp-tokens/{token_id}`). `am-identity` sets `revoked_at` and revokes Keycloak `downstream_refresh`. `am-mcp-hub` rejects `amt_*` within ≤ 60s.

## Identity & ownership

- **Owner:** Keycloak `sub` (`context.subject`) from `require_auth_context()`.
- **Token storage:** Plaintext `amt_*` is returned once on creation and never stored in Postgres. `oauth_tokens.token_hash` stores `HMAC-SHA256(pepper, token)`.
- **Metadata without DB migration:** `OAuthGrant.client_id` uses `pat:<grant_id>` and `OAuthClient.record` stores JSON `{"client_id": "pat:<grant_id>", "label": ..., "kind": "pat", "expires_at": ...}`.
- **Vault ownership:** `apps/data/{env}/agents/mcp-token` readable only by `am-dev-agent` role and authorized operator roles (`am-admin`, `am-ops`).

## State & money

- `N/A — No monetary ledger.`
- **Token lifecycle state:** `active` (`revoked_at IS NULL AND expires_at > now`) → `expired` (`expires_at <= now`) or `revoked` (`revoked_at IS NOT NULL`).

## Isolation

- **Environment isolation:** Separate `resource` audience per env (`https://mcp-dev.asrax.in/mcp`, `https://mcp-preprod.asrax.in/mcp`, `https://mcp.asrax.in/mcp`) and separate Vault KV-v2 paths (`apps/data/{env}/agents/mcp-token`). A `dev` token is rejected by `preprod`/`prod` Hub via `grant.audience != payload.resource`.
- **Surface isolation:** `amt_*` is rejected on Hub REST admin APIs (`403`, existing `auth.py:138`) and rejected on `/users/me/mcp-tokens` (`require_auth_context()` requires a real Keycloak JWT, preventing token-chaining).
- **VPS host isolation:** Zero local file persistence (`~/.asrax/tokens.*.json` and `credentials.d` not used on VPS).

## Failure modes

- **Keycloak `invalid_grant` (`SessionEnded`):** `am-identity` revokes grant, returns `{"active": false}` → Hub returns `401`.
- **Keycloak unavailable:** `am-identity` returns `503` → Hub returns `503` (client keeps token and retries).
- **Vault 403 / 404 / timeout:** `amctl` raises `PermissionError`/`FileNotFoundError`/`RuntimeError`; `am-dev-agent` fails closed on MCP token injection and logs error without secret values.
- **Unauthenticated / `amt_*` on mint endpoint:** Rejected with `401`/`403`.

## Corner-case matrix

| Case | Trigger | Expected | Covered by |
|------|---------|----------|------------|
| `ttl_days` out of bounds | `ttl_days=0` or `ttl_days=999` on `POST /users/me/mcp-tokens` | `422` validation error | `am-identity` unit test + Test Plan row 2 |
| Unknown `resource` | `resource="https://evil.example/mcp"` | `400 Unknown resource` | `am-identity` unit test + Test Plan row 3 |
| `amt_*` used to mint PAT | Call `POST /users/me/mcp-tokens` with `Bearer amt_...` | `401`/`403` rejected | `am-identity` unit test + Test Plan row 4 |
| Cross-user revoke | User B calls `DELETE /users/me/mcp-tokens/{user_a_id}` | `404` not found, User A grant untouched | `am-identity` unit test + Test Plan row 5 |
| Expired `amt_*` | `expires_at <= now` on `/internal/mcp-tokens/verify` | `{"active": false}` → Hub `401` | `am-identity` unit test |
| Revoked `amt_*` | `DELETE` then `/internal/mcp-tokens/verify` | `{"active": false}` + Keycloak revoked | `am-identity` unit test + Test Plan row 6 |
| Keycloak `SessionEnded` | Downstream refresh returns `invalid_grant` | Grant revoked, `{"active": false}` | `am-identity` unit test |
| Vault 403 / 404 | Missing policy or missing secret in `vault_mcp_token.py` | `PermissionError` / `FileNotFoundError`, nothing written to disk | `amctl` unit test |
| Invalid token format on push | `am creds mcp-token push` with non-`amt_` string | `ValueError` rejected before Vault POST | `amctl` unit test |
| `am-dev-agent` spawn cleanup | Subprocess exits or raises during `spawn()` | Ephemeral `0600` file (if used) deleted; token never logged | `am-dev-agent` unit test |

## Out of scope

- Changing `ACCESS_TTL = 900` for interactive browser OAuth PKCE flows.
- `am-modern-ui` frontend UI for PAT management (P2).
- Storing agent MCP tokens in `credentials.d/*.env` on VPS.

## Open questions

- (none — zero DB schema migration by reusing `OAuthClient` + `OAuthGrant` + `OAuthToken`; Vault path `apps/data/{env}/agents/mcp-token`)

## Review roles

| Role | When | Looks for |
|------|------|-----------|
| Agent architect | Until Agent satisfied | Scorecard, adversarial, code cites, draw.io palette/sheets |
| You (product / tech owner) | User review gate | TTL bounds (1–365d), Vault path `apps/data/{env}/agents/mcp-token`, P0 vs P1 |
| Optional `/review` | After impl | `am-code-review` on PR |

## UI previews (modern-ui)

- Consent: `not-requested`
- Gate: `n/a — no modern-ui surface in scope`
- Previews: `n/a — not requested`

## Services

| Service | Existing or new | Impl notes | Unit tests in this slice |
|---------|-----------------|------------|--------------------------|
| `am-identity` (`am-platform`) | existing | Add `access_ttl` param to `OAuthStore.issue_tokens`; add `create_pat` / `list_pats` / `revoke_pat` using `OAuthGrant` + `OAuthClient`; add `POST/GET/DELETE /users/me/mcp-tokens` router | Happy path mint/list/verify/revoke + all 7 `am-identity` corner cases |
| `am-mcp-hub` (`am-platform`) | existing | Verify compatibility only (no code change required; `/mcp` already accepts `amt_*`) | Existing `mcp_tokens` tests pass |
| `amctl` | existing | Add `vault_mcp_token.py` (`push\|check\|exec` zero persistence), `am mcp token create\|list\|revoke`, `am creds mcp-token` CLI wiring | Push/check/exec validation, 403/404 handling, zero disk persistence, `amt_` prefix check |
| `am-dev-agent` | existing | Fetch Vault `apps/data/{env}/agents/mcp-token` in-memory on `spawn()` when `hub_sse_url()` active; redact from logs; clean up ephemeral file | Spawn with mocked Vault (happy + 403/404 fail-closed + log redaction) |
| `am-infra-automation` | existing | Add Vault policy `am-dev-agent-mcp-token-read` and Kubernetes auth role `am-dev-agent-mcp` in `terraform/modules/core/apps-vault-csi-auth/main.tf` | Terraform validate / fmt |

## Test Plan (Postman or MCP)

Collection: `AM-Identity` (analyze via `am-postman` before Execute)  
Shared Postman env: `AM-preprod`

| Row | Request or MCP call | Method + path | Expected | Owning service | Result |
|-----|---------------------|---------------|----------|----------------|--------|
| 1 | Mint long-lived MCP token | `POST /identity/users/me/mcp-tokens` | `201`, `token` starts with `amt_`, `expires_at` ~90d | `am-identity` | not verified |
| 2 | Invalid `ttl_days` | `POST /identity/users/me/mcp-tokens` (`ttl_days=999`) | `422` validation error | `am-identity` | not verified |
| 3 | Unknown `resource` | `POST /identity/users/me/mcp-tokens` (`resource=https://evil.example/mcp`) | `400 Unknown resource` | `am-identity` | not verified |
| 4 | `amt_*` cannot mint PAT | `POST /identity/users/me/mcp-tokens` (`Authorization: Bearer amt_...`) | `401` / `403` | `am-identity` | not verified |
| 5 | List own MCP tokens | `GET /identity/users/me/mcp-tokens` | `200`, includes created `token_id`, no plaintext `amt_` | `am-identity` | not verified |
| 6 | Call Hub `/mcp` with `amt_*` | `POST https://mcp-preprod.asrax.in/mcp` (`tools/list`) | `200`, tools returned | `am-mcp-hub` | not verified |
| 7 | Revoke MCP token | `DELETE /identity/users/me/mcp-tokens/{token_id}` | `200` `{"revoked": true}` | `am-identity` | not verified |
| 8 | Revoked `amt_*` rejected (after 60s) | `POST https://mcp-preprod.asrax.in/mcp` | `401 Invalid or expired Bearer token` | `am-mcp-hub` | not verified |

## Deploy

Default **preprod**. Fast Helm (`am deploy --env preprod --via helm` after unit tests); slow Actions after REPORT. **Prod:** re-ask before any prod deploy.

## Agent scorecard

| Dimension | Score /10 | Evidence or gap |
|-----------|-----------|-----------------|
| Product / features | 9.5 | P0/P1/P2 feature map; CLI + VPS journeys clear; UI previews n/a |
| Architecture / design | 10.0 | 7-sheet themed `architecture.drawio` with BusinessFlow, Sequence, DataIdentity, SecurityTrust, Failures |
| Data / identity / contracts | 10.0 | Reuses `OAuthGrant`/`OAuthToken`/`OAuthClient` with zero migration; exact OpenAPI DTOs & Vault KV-v2 shape |
| State / money / consistency | 9.5 | Token lifecycle & 60s cache consistency explicit; N/A money |
| Reliability / failure | 10.0 | Latency & consistency section + Failures sheet cover Keycloak down (503), `SessionEnded`, Vault 403/404 |
| Security / authz | 10.0 | `amt_*` hashed with HMAC-SHA256, blocked from Hub REST & PAT minting, role-scoped Vault KV-v2, zero VPS disk persistence |
| Observability | 9.0 | Audit timestamps (`created_at`, `last_used_at`, `revoked_at`), secret redaction in `am-dev-agent` logs |
| Testability | 10.0 | Corner-case matrix fully mapped to per-service unit tests and 8 executable Test Plan rows |
| Operability / rollout | 9.5 | `preprod` Helm rollout, backward-compatible with existing 15m OAuth flows, Vault policy in `am-infra` |
| TODO / implementability | 10.0 | Junior-ready tasks per service (`am-identity`, `amctl`, `am-dev-agent`, `am-infra`) |
| **Overall (mean)** | **9.7** | |

## Adversarial review

| Severity | Finding |
|----------|---------|
| Low | `am-mcp-hub` caches `amt_*` for up to 60s (`_CACHE_TTL = 60`), so revocation is eventual within 60s — documented in Latency & consistency and Test Plan row 8. |

- Blocker/Major count: `0`

## Rating log (agent architect loop)

| Pass | Delivery | Design | Overall | Gaps then patched |
|------|----------|--------|---------|-------------------|
| 1 | 8/10 | 7/10 | 8.4/10 | Multi-service first pass; needed explicit Latency & consistency, Corner-case matrix mapped to Test Plan, and full 7-sheet `architecture.drawio` |
| 2 | 10/10 | 10/10 | 9.7/10 | Added Latency & consistency, 10-row Corner-case matrix, 8-row Test Plan, Skill plan, and themed 7-sheet `architecture.drawio` |

## User review gate

After **Agent satisfied: yes**, review PLAN + architecture + TODO. Explicit confirm before Execute.

## REPORT gate

Do not write `REPORT.md` until unit tests and Test Plan rows are verified (or user accepts remaining not-verified).
