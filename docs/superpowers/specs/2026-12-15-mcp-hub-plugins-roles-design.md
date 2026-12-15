# MCP Hub plugins + Keycloak roles (design)

**Date:** 2026-12-15  
**Status:** approved for implementation

## Intent

Domain-sized MCP Hub plugins (~12) gated by live Keycloak `am-realm` roles. Onboard all missing MCPs into plugins (hub HTTP or `~/.asrax` launchers). Vault secret values never on hub.

## Role catalog

### Core
| Role | Assignable | Hub privilege |
|------|------------|---------------|
| `am-admin` | Yes | Bypass tool RBAC; all plugins |
| `am-ops` | Yes | Ops/backend plugins; writes where tier allows |
| `am-viewer` | Yes | Read-oriented; `mcp:read` |
| `am-user` | Yes | Minimal platform reads |
| `service` | No | Service-to-service only |

### Teams
`team-platform`, `team-apps`, `team-data`

### Access / product
`marketing`, `access-asrax-studio`, `access-qa-portal`, `access-corp-docs`, `access-grafana-viewer`, `access-grafana-editor`, `access-grafana-admin`, `access-bytebase-user`, `access-bytebase-dba`, `access-minio-read`, `access-minio-write`, `access-kafka-ui`

### Aliases → canonical
`platform_admin`/`admin`/`super_admin` → `am-admin`; `operator` → `am-ops`; `viewer` → `am-viewer`; `mkt_pro` → `marketing`; `qa_operator` → `access-qa-portal`

### Scopes
`mcp:read` | `mcp:create` | `mcp:tools`

### Tiers
`staff_read` | `staff_write` | `break_glass` | `secrets_forbidden` (Vault secrets)

## Plugins

| Plugin | Connect roles (any) | Surfaces |
|--------|---------------------|----------|
| platform | am-user, am-viewer, team-platform, am-ops, am-admin | catalog, tasks, litellm list, vault_health |
| marketing | marketing, access-asrax-studio, am-ops, am-admin | mkt, studio, postiz, social |
| developer | team-apps, access-qa-portal, am-ops, am-admin | github, qa, tool-agent |
| finance | team-apps, am-ops, am-admin | fin-agent, finance core |
| data | team-data, access-corp-docs, am-ops, am-admin | workspace, doc processors |
| support | am-ops, am-admin | support-agent, engage |
| workflows | am-ops, team-platform, access-qa-portal, am-admin | temporal |
| observability | am-ops, team-platform, access-grafana-*, am-admin | langfuse, grafana, prometheus |
| billing | am-ops, am-admin | lago/subscription |
| identity | am-admin, am-ops | keycloak |
| infra | am-ops, team-platform, access-kafka-ui, access-minio-*, am-admin | argocd, kafka, minio, cloudflare |
| tooling | team-apps, access-bytebase-*, am-ops, am-admin | bytebase, growthbook, openproject, postman |
| corp | access-corp-docs, am-ops, am-admin | am-asrax-corp |
| all (/mcp) | prefer am-admin | union |

## Vault
Health + vault_path metadata on hub only. Secret R/W = laptop vault MCP.
