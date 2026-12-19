# Fix All Upstream MCP Servers in `dev` & End-to-End Test Plan

**Goal:** Fix all 10 upstream MCP integrations in `am-mcp-hub-dev` so every running upstream service (`am-dev-agent`, `am-fin-agent`, `am-support-agent`, `jarvis-api`, `am-mcp-server`, `asrax-studio`, `supops`, `gitnexus`) exposes its tools in `tools/list` on `https://mcp-dev.asrax.in/mcp`, and verify each category end-to-end.

---

## Root-Cause Audit (Live `am-dev-apps` Cluster vs `upstream_mcp.py`)

| Upstream Slug | Currently Configured in `upstream_mcp.py` | Actual Live Service in `dev` | Fix Required |
| :--- | :--- | :--- | :--- |
| **`am-dev-agent`** | `am-dev-agent-dev.am-agents-dev:8140/mcp` | `am-dev-agent-dev.am-apps-dev:8095` | Fix namespace (`am-apps-dev`), port (`8095`), verify MCP path (`/mcp`) |
| **`am-fin-agent`** | `am-fin-agent-dev.am-agents-dev:8090/ai/mcp` | `am-fin-agent-dev.am-agents-dev:8101` | Fix port (`8101`), verify MCP path (`/ai/mcp` vs `/mcp`) |
| **`am-support-agent`** | `am-support-agent-dev.am-agents-dev:8080/mcp` | `am-support-agent.am-agents-dev:8080` | Remove `-dev` suffix for `am-support-agent` service name |
| **`jarvis-api`** | `jarvis-api-dev.am-agents-dev:8000/mcp` | `jarvis-api.am-apps-dev:8080` | Fix namespace (`am-apps-dev`), service name (`jarvis-api`), port (`8080`) |
| **`am-mcp-server`** | `am-mcp-server-dev.am-agents-dev:8080/sse` | `am-mcp-server-dev.am-agents-dev:8080` | Verify `/mcp` vs `/sse` protocol & auth in `upstream_mcp.py` |
| **`asrax-studio`** | `asrax-studio-dev.am-apps-dev:8765/mcp` | `asrax-studio-dev.am-apps-dev:8765` | Probe `/mcp` & auth mode from inside `am-apps-dev` |
| **`supops`** | `https://sup-dev.asrax.in/api/mcp` | `https://sup.asrax.in/api/mcp` | Set `dev` default to `https://sup.asrax.in/api/mcp` + add `User-Agent` header (bypass Cloudflare 1010) |
| **`gitnexus`** | `https://gitnexus.asrax.in/api/mcp` | External (`gitnexus.asrax.in`) | Add `User-Agent` header + probe auth/Cloudflare Access from pod |
| **`google-workspace`** | Not in `build_default_upstreams()` | Built-in `adapters/google_workspace.py` | Already active (`google_workspace_*`); remove stale `upstream_slugs` expectation or keep built-in |
| **`karakeep`** | Not in `build_default_upstreams()` | No pod/service in `dev` | Remove `karakeep` from `corp.upstream_slugs` until deployed (or gate behind env var) |

---

## Implementation & Verification Steps

### Step 1: In-Cluster Probe of All 8 Upstream Endpoints
Run a one-shot probe pod inside `am-apps-dev` calling `initialize` + `tools/list` against each actual service URL (`am-dev-agent-dev.am-apps-dev:8095`, `am-fin-agent-dev.am-agents-dev:8101`, `am-support-agent.am-agents-dev:8080`, `jarvis-api.am-apps-dev:8080`, `am-mcp-server-dev.am-agents-dev:8080`, `asrax-studio-dev.am-apps-dev:8765`, `https://sup.asrax.in/api/mcp`, `https://gitnexus.asrax.in/api/mcp`) to confirm exact MCP path (`/mcp` vs `/ai/mcp` vs `/sse`) and auth (`forward_user_jwt` vs `bearer_env` vs `none`).

### Step 2: Fix `upstream_mcp.py` & `plugin_registry.py`
- Update `build_default_upstreams()` in `am_mcp_hub/adapters/upstream_mcp.py` with the verified service names, namespaces, ports, and paths.
- Add `"User-Agent": "am-mcp-hub/1.0"` to all `httpx` requests in `upstream_mcp.py` so Cloudflare-fronted upstreams (`sup.asrax.in`, `gitnexus.asrax.in`) never return `403 (1010)`.
- Clean up `plugin_registry.py` (`karakeep` / `google-workspace` upstream slugs).
- Add unit tests in `am-mcp-hub/tests/test_upstream_defaults.py` verifying all `dev` URLs and headers.

### Step 3: Deploy to `dev` & Run Full E2E Test Suite
- Commit, push, merge to `main`, and roll `am-mcp-hub-dev` via ArgoCD (`amctl` / `am-gitops`).
- Run E2E verification with `am mcp login --env dev` (`https://mcp-dev.asrax.in/mcp`):
  - Confirm `tools/list` now includes `supops_*`, `dev_agent_*`, `fin_*`, `support_*`, `jarvis_*`, `core_*`, `studio_*`, `gitnexus_*` (where upstream is healthy).
  - Execute a read-only `tools/call` smoke test on each newly connected upstream (`supops_list_incidents`, `dev_agent_*`, `fin_*`, `support_*`, `jarvis_*`, etc.) and update `2026-12-19-mcp-hub-rbac-report.md`.
