"""Infra/Identity/Release/Billing domain adapters (Keycloak, Cloudflare, GCP, Release, Subscription)."""

from __future__ import annotations

from typing import Any

from am_mcp_hub.adapters._http_bridge import domain_tool, rest_json


def build_ops_and_release_tools() -> list[dict[str, Any]]:
    async def keycloak_list_users(args: dict[str, Any]) -> dict[str, Any]:
        realm = str(args.get("realm") or "asrax").strip()
        return await rest_json(
            "GET",
            "KEYCLOAK_ADMIN_URL",
            f"/admin/realms/{realm}/users",
            token_env="KEYCLOAK_ADMIN_TOKEN",
            params={"search": args.get("search", ""), "max": args.get("max", 20)},
        )

    async def keycloak_assign_roles(args: dict[str, Any]) -> dict[str, Any]:
        realm = str(args.get("realm") or "asrax").strip()
        uid = str(args.get("user_id") or "").strip()
        if not uid:
            return {"ok": False, "error": "user_id is required"}
        return await rest_json(
            "POST",
            "KEYCLOAK_ADMIN_URL",
            f"/admin/realms/{realm}/users/{uid}/role-mappings/realm",
            token_env="KEYCLOAK_ADMIN_TOKEN",
            json_body=args.get("roles") or [],
        )

    async def cloudflare_list_zones(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "CLOUDFLARE_API_URL",
            "/client/v4/zones",
            default_base_url="https://api.cloudflare.com",
            token_env="CLOUDFLARE_API_TOKEN",
        )

    async def cloudflare_list_dns(args: dict[str, Any]) -> dict[str, Any]:
        zone_id = str(args.get("zone_id") or "").strip()
        if not zone_id:
            return {"ok": False, "error": "zone_id is required"}
        return await rest_json(
            "GET",
            "CLOUDFLARE_API_URL",
            f"/client/v4/zones/{zone_id}/dns_records",
            default_base_url="https://api.cloudflare.com",
            token_env="CLOUDFLARE_API_TOKEN",
        )

    async def gcloud_list_projects(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "GCP_RESOURCE_MANAGER_URL",
            "/v3/projects",
            default_base_url="https://cloudresourcemanager.googleapis.com",
            token_env="GCP_ACCESS_TOKEN",
        )

    async def subscription_get_plan(args: dict[str, Any]) -> dict[str, Any]:
        org_id = str(args.get("org_id") or "").strip()
        return await rest_json(
            "GET",
            "SUBSCRIPTION_SERVICE_URL",
            f"/api/v1/subscriptions/{org_id}" if org_id else "/api/v1/plans",
            token_env="SUBSCRIPTION_SERVICE_TOKEN",
        )

    async def play_console_tracks(args: dict[str, Any]) -> dict[str, Any]:
        pkg = str(args.get("package_name") or "").strip()
        if not pkg:
            return {"ok": False, "error": "package_name is required"}
        return await rest_json(
            "GET",
            "PLAY_CONSOLE_API_URL",
            f"/androidpublisher/v3/applications/{pkg}/tracks",
            default_base_url="https://androidpublisher.googleapis.com",
            token_env="PLAY_CONSOLE_ACCESS_TOKEN",
        )

    async def codemagic_list_builds(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "CODEMAGIC_API_URL",
            "/builds",
            default_base_url="https://api.codemagic.io",
            token_env="CODEMAGIC_API_TOKEN",
            auth_scheme="raw",
            params={"appId": args.get("app_id")} if args.get("app_id") else None,
        )

    async def codemagic_trigger_build(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "POST",
            "CODEMAGIC_API_URL",
            "/builds",
            default_base_url="https://api.codemagic.io",
            token_env="CODEMAGIC_API_TOKEN",
            auth_scheme="raw",
            json_body={
                "appId": args.get("app_id"),
                "workflowId": args.get("workflow_id"),
                "branch": args.get("branch", "main"),
            },
        )

    async def vault_list_secrets(args: dict[str, Any]) -> dict[str, Any]:
        mount = str(args.get("mount") or "apps").strip().strip("/")
        path = str(args.get("path") or "").strip().strip("/")
        return await rest_json(
            "LIST",
            "VAULT_ADDR",
            f"/v1/{mount}/metadata/{path}".rstrip("/"),
            default_base_url="https://vault.asrax.in",
            token_env="VAULT_TOKEN",
            auth_scheme="raw",
        )

    async def vault_read_secret(args: dict[str, Any]) -> dict[str, Any]:
        mount = str(args.get("mount") or "apps").strip().strip("/")
        path = str(args.get("path") or "").strip().strip("/")
        if not path:
            return {"ok": False, "error": "path is required"}
        return await rest_json(
            "GET",
            "VAULT_ADDR",
            f"/v1/{mount}/data/{path}",
            default_base_url="https://vault.asrax.in",
            token_env="VAULT_TOKEN",
            auth_scheme="raw",
        )

    async def vault_write_secret(args: dict[str, Any]) -> dict[str, Any]:
        mount = str(args.get("mount") or "apps").strip().strip("/")
        path = str(args.get("path") or "").strip().strip("/")
        if not path:
            return {"ok": False, "error": "path is required"}
        return await rest_json(
            "POST",
            "VAULT_ADDR",
            f"/v1/{mount}/data/{path}",
            default_base_url="https://vault.asrax.in",
            token_env="VAULT_TOKEN",
            auth_scheme="raw",
            json_body={"data": args.get("data") or {}},
        )

    return [
        domain_tool(
            "keycloak_list_users",
            "List Keycloak realm users",
            keycloak_list_users,
            {"realm": {"type": "string"}, "search": {"type": "string"}},
            plugin="identity",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "keycloak_assign_roles",
            "Assign Keycloak realm roles to a user",
            keycloak_assign_roles,
            {"realm": {"type": "string"}, "user_id": {"type": "string"}, "roles": {"type": "array"}},
            plugin="identity",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "cloudflare_list_zones",
            "List Cloudflare DNS zones",
            cloudflare_list_zones,
            plugin="infra",
            required_roles=("team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "cloudflare_list_dns",
            "List Cloudflare DNS records for a zone",
            cloudflare_list_dns,
            {"zone_id": {"type": "string"}},
            plugin="infra",
            required_roles=("team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "gcloud_list_projects",
            "List GCP projects",
            gcloud_list_projects,
            plugin="infra",
            required_roles=("team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "subscription_get_plan",
            "Fetch subscription plans or org subscription status",
            subscription_get_plan,
            {"org_id": {"type": "string"}},
            plugin="billing",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "play_console_tracks",
            "List Google Play Console release tracks",
            play_console_tracks,
            {"package_name": {"type": "string"}},
            plugin="release",
            required_roles=("access-release", "team-apps", "am-ops", "am-admin"),
        ),
        domain_tool(
            "codemagic_list_builds",
            "List Codemagic CI/CD builds",
            codemagic_list_builds,
            {"app_id": {"type": "string"}},
            plugin="release",
            required_roles=("access-release", "team-apps", "am-ops", "am-admin"),
        ),
        domain_tool(
            "codemagic_trigger_build",
            "Trigger a Codemagic CI/CD build",
            codemagic_trigger_build,
            {"app_id": {"type": "string"}, "workflow_id": {"type": "string"}, "branch": {"type": "string"}},
            plugin="release",
            required_roles=("access-release", "am-ops", "am-admin"),
            is_write=True,
        ),
        domain_tool(
            "vault_list_secrets",
            "List Vault KV v2 secret keys under a mount/path",
            vault_list_secrets,
            {"mount": {"type": "string"}, "path": {"type": "string"}},
            plugin="platform",
            required_roles=("team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_read_secret",
            "Read a Vault KV v2 secret",
            vault_read_secret,
            {"mount": {"type": "string"}, "path": {"type": "string"}},
            plugin="platform",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_write_secret",
            "Write/update a Vault KV v2 secret",
            vault_write_secret,
            {"mount": {"type": "string"}, "path": {"type": "string"}, "data": {"type": "object"}},
            plugin="platform",
            required_roles=("am-ops", "am-admin"),
            is_write=True,
        ),
    ]
