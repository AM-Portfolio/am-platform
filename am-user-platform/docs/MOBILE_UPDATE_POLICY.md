# Mobile update policy (operator guide)

Owner: **mobile release owner**

Apps call `GET /v1/user-platform/mobile/update-policy?platform=&channel=` before login.
Compare the response to the installed OS build (`PackageInfo`), not Git `pubspec` alone.

## What lives where

| Field | Source | Who changes it |
|-------|--------|----------------|
| `latest_version`, `latest_build`, `store_url`, build history, auto min (last 3) | Postgres (via PUT) | CI after upload, or GitHub Actions **Sync mobile update policy** |
| `mode` (`off` / `optional` / `required`), Helm min override, `message` | Helm `MOBILE_UPDATE_POLICY_JSON` | Human PR + redeploy user-platform |
| `min_supported_build` in GET | `effective_min = max(auto_min_from_history, helm_min_override)` | Computed on read |

Helm is the **policy switch**. Sync/CI only feeds “what is newest,” never flips mode.

## Helm modes

| Mode | Meaning | Example |
|------|---------|---------|
| `off` | No dialogs (gate ignores latest) | Seed config; emergency stop |
| `optional` | Soft nag when `effective_min <= installed < latest` (Skip this launch). **Force** when `installed < effective_min` | Normal ops after gate is on devices |
| `required` | Force when `installed < effective_min`, show campaign `message` | Critical force campaign |

### Tiny story

1. **Mon** — Ship build `425`. Run **Sync mobile update policy** (or CI PUT). DB `latest_build=425`. Helm still `off` → nobody prompted.
2. **Tue** — Helm → `optional`, redeploy → users on `420` (inside last-3 window) get soft “Update available”; Skip works. Users below the floor are forced.
3. **Fri** — Bad bug — Helm → `required` + raise min override / message → users below floor cannot Skip; campaign copy shows.
4. **If prompts misbehave** — Helm → `off`, redeploy → stop all nags without rolling back the store. Clients may cache policy ~5 minutes (`Cache-Control`).

## Adoption sequence (chicken-and-egg)

1. Ship mobile binaries that include the update gate with Helm **`mode: off`**.
2. Wait until field installs contain the gate.
3. Then flip Helm to **`optional`** (prod / preprod as appropriate).
4. Keep **dig** at `mode: off` (sideload codes ≠ Play/TestFlight).

Without the gate binary, policy alone cannot prompt older APKs/IPAs.

## Manual sync workflow

**Repo:** `AM-Portfolio/am-pipelines`  
**Actions → Sync mobile update policy → Run workflow**

| Input | Values |
|-------|--------|
| `channel` | `production` → PUT `https://am.asrax.in`; `internal` → preprod + am-dev |
| `platform` | `android` \| `ios` \| `both` |
| `source` | `store` = read Play/ASC (console promote); `explicit` = known version/build (heal / CI) |
| `dry_run` | Prefer `true` until cutover verified |

**Checklist after a console promote or failed CI PUT**

1. Publish/promote in Play / App Store Connect.
2. Run Sync (`source=store`, or `explicit` with the CI version/code).
3. Confirm: `GET .../update-policy` shows new `latest_build` and non-empty `store_url`.
4. If mode is still `off`, prompts will not show until Helm flips.

Re-running sync when already up to date is safe (monotonic; same build is a no-op).
If user-platform was down during CI PUT: re-run this workflow when the API is healthy.

Sync **never** changes `mode` / Helm message / Helm min override.

## Dense build numbers (CI)

`next_build = max(Play_max, ASC_ready_max, DB_latest, pubspec_+N) + 1`  
Do not add `GITHUB_RUN_NUMBER` into the store build code.

## Secrets (release prerequisite)

PUT is authenticated with a **static** shared secret (not an expiring JWT).

| Where | Name | Notes |
|-------|------|-------|
| Vault → user-platform pod | `SERVICE_TOKEN` | Already mapped in helm `vault-mappings` |
| GitHub Actions (am-pipelines + calling envs) | `USER_PLATFORM_SERVICE_TOKEN` | **Same value** as Vault `SERVICE_TOKEN` for that env |
| GitHub (optional) | `CF_ACCESS_CLIENT_ID` / `CF_ACCESS_CLIENT_SECRET` | If Cloudflare Access sits in front of the API |
| GitHub (iOS store_url) | `APPLE_APP_ID` | Numeric App Store id |

Rotate by updating Vault + GH secret together; no automatic expiry.

## Release order

1. Merge **am-platform** (migration + PUT/GET) → deploy user-platform (Helm still `mode: off`).
2. Set GH `USER_PLATFORM_SERVICE_TOKEN` (and CF / `APPLE_APP_ID` as needed).
3. Merge **am-pipelines** (sync workflow + dense versioning + post-CI PUT).
4. Dry-run **Sync mobile update policy** once; then `dry_run=false`.
5. Merge **am-modern-ui** gate + Rule B → ship store builds; keep Helm `off` until adoption.
6. Flip Helm `optional` when ready; dig stays `off`.

## Notes

- Android and iOS build numbers diverge — history and min are per `platform:channel`.
- Optional Skip is **this launch only**; soft prompt returns on next cold start.
- PUT always requires `store_url` so Update can open the store.
- Emergency `mode: off` may take up to ~5 minutes to reach cached clients.
- After DB cutover, Helm `latest_*` seed values are unused when a DB row exists (mode/min/message still from Helm).
