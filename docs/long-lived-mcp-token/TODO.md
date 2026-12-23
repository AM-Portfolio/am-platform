# TODO — `long-lived-mcp-token`

Pack: `docs/long-lived-mcp-token/`. Update this file in place. Resume from the first unchecked item.

## Plan loop (no impl until Agent satisfied + user confirm)

- [x] Ingest source plan (greenfield from user requirement)
- [x] Lookup **am-repo-catalog** (`domains.md`, `repos.md`)
- [x] Read context pack: `README.md`, `.am.yaml`, `docs/AI.md` across `am-platform`, `amctl`, `am-dev-agent`, `am-infra`
- [x] Analyze local repos and cite verified files
- [x] Coverage check: `n/a` (greenfield)
- [x] Create `docs/long-lived-mcp-token/` (`PLAN.md`, `TODO.md`, `architecture.drawio`) in `am-platform`
- [ ] Find existing Postman collection (`am-postman` analyze before Execute)
- [ ] Branch on `am-platform`, `amctl`, `am-dev-agent`, `am-infra` (`feature/long-lived-mcp-token`; worktree `wt-long-lived-mcp-token`)
- [x] World-class feature map (P0/P1/P2)
- [x] First-run / virtual value UX (`N/A`)
- [x] Latency & consistency
- [x] Corner-case matrix mapped to tests
- [x] Review roles filled
- [x] `architecture.drawio` via **am-architecture-drawio** (7 themed sheets)
- [x] UI previews: `n/a — not requested`
- [x] Design sections filled; Open questions empty
- [x] Delivery 10/10 and Design 10/10
- [x] Scorecard overall ≥ 9.5 and all dims ≥ 9.0
- [x] Adversarial review: 0 Blocker / 0 Major
- [x] **Agent satisfied: yes**
- [x] Test Plan rows executable
- [x] **User reviewed** PLAN + architecture + TODO and confirmed Execute

## Per service (unit-test loop)

### Service: `am-identity` (`am-platform`, existing)

- [x] Add `access_ttl` parameter to `OAuthStore.issue_tokens` and PAT helpers (`create_pat`, `list_pats`, `revoke_pat`) in `am_identity/services/oauth_store.py`
- [x] Add `POST/GET/DELETE /users/me/mcp-tokens` endpoints (requiring `require_auth_context()`, rejecting `amt_*`)
- [x] Write unit tests for happy path + 7 corner cases (`ttl_days` bounds, unknown `resource`, `amt_*` rejected, cross-user revoke, expired, revoked, `SessionEnded`)
- [x] `am test` for `am-identity` **verified** (`38 passed`)

### Service: `amctl` (existing CLI)

- [x] Add `src/am_cli/vault_mcp_token.py` (`push|check|exec` against `apps/data/{env}/agents/mcp-token`, zero disk persistence)
- [x] Wire `am mcp token create|list|revoke` and `am creds mcp-token push|check|exec` in `src/am_cli/main.py`
- [x] Write unit tests for `amt_` validation, Vault 403/404, zero disk persistence
- [x] `am test` / `pytest` for `amctl` **verified** (`16 passed`)

### Service: `am-dev-agent` (existing)

- [x] Fetch `apps/data/{env}/agents/mcp-token` from Vault in-memory on `CodingRuntime.spawn()` when `hub_sse_url()` is active; inject ephemerally; redact from logs
- [x] Write unit tests for Vault happy path, 403/404 fail-closed, temp cleanup, log redaction
- [x] `pytest` for `am-dev-agent` **verified** (`15 passed`)

### Service: `am-infra-automation` (existing)

- [x] Add Vault policy `am-dev-agent-mcp-token-read` and role `am-dev-agent-mcp` in `terraform/modules/core/apps-vault-csi-auth/main.tf`

## Deploy (fast — after impl)

- [x] Slot = **dev** (user requested `dev` deploy; `am-identity-dev` rolled out and serving `/users/me/mcp-tokens` in OpenAPI)
- [x] Mint 90-day `amt_*` token via headless Asrax login and push to Vault (`apps/data/dev/agents/mcp-token`, `token_id=AMrhZyKZNWFmHc7CQ7qmNwsmndpOzBsm`)
- [x] Verify `am creds mcp-token check --env dev`, `am mcp whoami --env dev` (`source=vault`), and live `https://mcp-dev.asrax.in/mcp` `initialize` (`HTTP 200`)

## Feature-test loop (Postman first)

- [ ] **Analyze** Postman via MCP, then update via **am-postman**
- [ ] Run Test Plan rows 1–8 against `preprod`
- [ ] All rows pass

## Report

- [ ] **Only after tests verified:** write `REPORT.md`

## Deploy (slow — after user satisfied)

- [ ] `--via actions`; GitOps if managed

## PR

- [ ] PR only if the user asked
- [ ] `/review` then `/pr-ready`
