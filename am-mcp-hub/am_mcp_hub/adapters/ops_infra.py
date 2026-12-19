"""Infra/Identity/Release/Billing domain adapters (Keycloak, Cloudflare, GCP, Release, Subscription)."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote

from am_mcp_hub.adapters._http_bridge import domain_tool, rest_json


def _q(val: Any) -> str:
    return quote(str(val or "").strip(), safe="")


async def _keycloak(
    method: str,
    realm: str,
    subpath: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
) -> dict[str, Any]:
    return await rest_json(
        method,
        "KEYCLOAK_ADMIN_URL",
        f"/admin/realms/{_q(realm or 'asrax')}{subpath}",
        token_env="KEYCLOAK_ADMIN_TOKEN",
        params=params,
        json_body=json_body,
    )


async def _kafka_ui(
    method: str,
    cluster: str,
    subpath: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    c = (cluster or os.getenv("KAFKA_UI_CLUSTER") or "local").strip()
    token_env = "KAFKA_UI_TOKEN" if os.getenv("KAFKA_UI_TOKEN") else ""
    return await rest_json(
        method,
        "KAFKA_UI_URL",
        f"/api/clusters/{_q(c)}{subpath}",
        token_env=token_env,
        params=params,
        json_body=json_body,
    )


def build_ops_and_release_tools() -> list[dict[str, Any]]:
    async def keycloak_list_users(args: dict[str, Any]) -> dict[str, Any]:
        return await _keycloak(
            "GET",
            str(args.get("realm") or "asrax"),
            "/users",
            params={"search": args.get("search", ""), "max": args.get("max", 20)},
        )

    async def keycloak_get_user(args: dict[str, Any]) -> dict[str, Any]:
        uid = str(args.get("user_id") or "").strip()
        if not uid:
            return {"ok": False, "error": "user_id is required"}
        return await _keycloak("GET", str(args.get("realm") or "asrax"), f"/users/{uid}")

    async def keycloak_create_user(args: dict[str, Any]) -> dict[str, Any]:
        username = str(args.get("username") or "").strip()
        if not username:
            return {"ok": False, "error": "username is required"}
        body = {
            "username": username,
            "email": args.get("email", ""),
            "firstName": args.get("first_name", ""),
            "lastName": args.get("last_name", ""),
            "enabled": bool(args.get("enabled", True)),
        }
        return await _keycloak("POST", str(args.get("realm") or "asrax"), "/users", json_body=body)

    async def keycloak_list_roles(args: dict[str, Any]) -> dict[str, Any]:
        return await _keycloak("GET", str(args.get("realm") or "asrax"), "/roles")

    async def keycloak_get_user_roles(args: dict[str, Any]) -> dict[str, Any]:
        uid = str(args.get("user_id") or "").strip()
        if not uid:
            return {"ok": False, "error": "user_id is required"}
        return await _keycloak("GET", str(args.get("realm") or "asrax"), f"/users/{uid}/role-mappings/realm")

    async def keycloak_assign_roles(args: dict[str, Any]) -> dict[str, Any]:
        uid = str(args.get("user_id") or "").strip()
        if not uid:
            return {"ok": False, "error": "user_id is required"}
        return await _keycloak(
            "POST",
            str(args.get("realm") or "asrax"),
            f"/users/{uid}/role-mappings/realm",
            json_body=args.get("roles") or [],
        )

    async def keycloak_remove_roles(args: dict[str, Any]) -> dict[str, Any]:
        uid = str(args.get("user_id") or "").strip()
        if not uid:
            return {"ok": False, "error": "user_id is required"}
        return await _keycloak(
            "DELETE",
            str(args.get("realm") or "asrax"),
            f"/users/{uid}/role-mappings/realm",
            json_body=args.get("roles") or [],
        )

    async def keycloak_list_clients(args: dict[str, Any]) -> dict[str, Any]:
        return await _keycloak(
            "GET",
            str(args.get("realm") or "asrax"),
            "/clients",
            params={"clientId": args.get("client_id")} if args.get("client_id") else None,
        )

    async def keycloak_get_client_roles(args: dict[str, Any]) -> dict[str, Any]:
        cid = str(args.get("client_uuid") or "").strip()
        if not cid:
            return {"ok": False, "error": "client_uuid is required"}
        return await _keycloak("GET", str(args.get("realm") or "asrax"), f"/clients/{cid}/roles")

    async def keycloak_list_groups(args: dict[str, Any]) -> dict[str, Any]:
        return await _keycloak(
            "GET",
            str(args.get("realm") or "asrax"),
            "/groups",
            params={"search": args.get("search", ""), "max": args.get("max", 50)},
        )

    async def keycloak_reset_password(args: dict[str, Any]) -> dict[str, Any]:
        uid = str(args.get("user_id") or "").strip()
        pw = str(args.get("password") or "")
        if not uid or not pw:
            return {"ok": False, "error": "user_id and password are required"}
        return await _keycloak(
            "PUT",
            str(args.get("realm") or "asrax"),
            f"/users/{uid}/reset-password",
            json_body={"type": "password", "value": pw, "temporary": bool(args.get("temporary", True))},
        )

    async def kafka_list_topics(args: dict[str, Any]) -> dict[str, Any]:
        return await _kafka_ui(
            "GET",
            str(args.get("cluster") or ""),
            "/topics",
            params={"search": args.get("search", ""), "showInternal": bool(args.get("show_internal", False))},
        )

    async def kafka_describe_topic(args: dict[str, Any]) -> dict[str, Any]:
        topic = str(args.get("topic") or "").strip()
        if not topic:
            return {"ok": False, "error": "topic is required"}
        return await _kafka_ui("GET", str(args.get("cluster") or ""), f"/topics/{topic}")

    async def kafka_create_topic(args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name") or args.get("topic") or "").strip()
        if not name:
            return {"ok": False, "error": "name is required"}
        return await _kafka_ui(
            "POST",
            str(args.get("cluster") or ""),
            "/topics",
            json_body={
                "name": name,
                "partitions": int(args.get("partitions") or 1),
                "replicationFactor": int(args.get("replication_factor") or 1),
                "configs": args.get("configs") or {},
            },
        )

    async def kafka_delete_topic(args: dict[str, Any]) -> dict[str, Any]:
        topic = str(args.get("topic") or "").strip()
        if not topic:
            return {"ok": False, "error": "topic is required"}
        return await _kafka_ui("DELETE", str(args.get("cluster") or ""), f"/topics/{topic}")

    async def kafka_list_consumer_groups(args: dict[str, Any]) -> dict[str, Any]:
        return await _kafka_ui("GET", str(args.get("cluster") or ""), "/consumer-groups")

    async def kafka_get_consumer_group(args: dict[str, Any]) -> dict[str, Any]:
        gid = str(args.get("group_id") or "").strip()
        if not gid:
            return {"ok": False, "error": "group_id is required"}
        return await _kafka_ui("GET", str(args.get("cluster") or ""), f"/consumer-groups/{gid}")

    async def kafka_list_brokers(args: dict[str, Any]) -> dict[str, Any]:
        return await _kafka_ui("GET", str(args.get("cluster") or ""), "/brokers")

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
            f"/client/v4/zones/{_q(zone_id)}/dns_records",
            default_base_url="https://api.cloudflare.com",
            token_env="CLOUDFLARE_API_TOKEN",
        )

    async def cloudflare_upsert_dns(args: dict[str, Any]) -> dict[str, Any]:
        zone_id = str(args.get("zone_id") or "").strip()
        if not zone_id:
            return {"ok": False, "error": "zone_id is required"}
        rec_id = str(args.get("record_id") or "").strip()
        method = "PUT" if rec_id else "POST"
        path = f"/client/v4/zones/{_q(zone_id)}/dns_records" + (f"/{_q(rec_id)}" if rec_id else "")
        return await rest_json(
            method,
            "CLOUDFLARE_API_URL",
            path,
            default_base_url="https://api.cloudflare.com",
            token_env="CLOUDFLARE_API_TOKEN",
            json_body={
                "type": args.get("type", "CNAME"),
                "name": args.get("name"),
                "content": args.get("content"),
                "proxied": bool(args.get("proxied", True)),
            },
        )

    async def cloudflare_delete_dns(args: dict[str, Any]) -> dict[str, Any]:
        zone_id = str(args.get("zone_id") or "").strip()
        rec_id = str(args.get("record_id") or "").strip()
        if not (zone_id and rec_id):
            return {"ok": False, "error": "zone_id and record_id are required"}
        return await rest_json(
            "DELETE",
            "CLOUDFLARE_API_URL",
            f"/client/v4/zones/{_q(zone_id)}/dns_records/{_q(rec_id)}",
            default_base_url="https://api.cloudflare.com",
            token_env="CLOUDFLARE_API_TOKEN",
        )

    async def cloudflare_list_tunnels(args: dict[str, Any]) -> dict[str, Any]:
        acct = str(args.get("account_id") or os.getenv("CLOUDFLARE_ACCOUNT_ID") or "").strip()
        if not acct:
            return {"ok": False, "error": "account_id is required"}
        return await rest_json(
            "GET",
            "CLOUDFLARE_API_URL",
            f"/client/v4/accounts/{_q(acct)}/cfd_tunnel",
            default_base_url="https://api.cloudflare.com",
            token_env="CLOUDFLARE_API_TOKEN",
        )

    async def argocd_list_apps(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "ARGOCD_URL",
            "/api/v1/applications",
            token_env="ARGOCD_AUTH_TOKEN",
            params={"search": args.get("search", "")} if args.get("search") else None,
        )

    async def argocd_get_app(args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name") or "").strip()
        if not name:
            return {"ok": False, "error": "name is required"}
        return await rest_json("GET", "ARGOCD_URL", f"/api/v1/applications/{_q(name)}", token_env="ARGOCD_AUTH_TOKEN")

    async def argocd_sync_app(args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name") or "").strip()
        if not name:
            return {"ok": False, "error": "name is required"}
        return await rest_json(
            "POST",
            "ARGOCD_URL",
            f"/api/v1/applications/{_q(name)}/sync",
            token_env="ARGOCD_AUTH_TOKEN",
            json_body={"prune": bool(args.get("prune", False))},
        )

    async def argocd_rollback_app(args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name") or "").strip()
        if not name:
            return {"ok": False, "error": "name is required"}
        return await rest_json(
            "POST",
            "ARGOCD_URL",
            f"/api/v1/applications/{_q(name)}/rollback",
            token_env="ARGOCD_AUTH_TOKEN",
            json_body={"id": int(args.get("history_id") or 0)},
        )

    async def minio_list_buckets(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "MINIO_URL", "/api/v1/buckets", token_env="MINIO_ACCESS_TOKEN")

    async def minio_list_objects(args: dict[str, Any]) -> dict[str, Any]:
        bucket = str(args.get("bucket") or "").strip()
        if not bucket:
            return {"ok": False, "error": "bucket is required"}
        return await rest_json(
            "GET",
            "MINIO_URL",
            f"/api/v1/buckets/{_q(bucket)}/objects",
            token_env="MINIO_ACCESS_TOKEN",
            params={"prefix": args.get("prefix", "")},
        )

    async def minio_put_object(args: dict[str, Any]) -> dict[str, Any]:
        bucket = str(args.get("bucket") or "").strip()
        key = str(args.get("key") or "").strip()
        if not (bucket and key):
            return {"ok": False, "error": "bucket and key are required"}
        return await rest_json(
            "PUT",
            "MINIO_URL",
            f"/api/v1/buckets/{_q(bucket)}/objects/{_q(key)}",
            token_env="MINIO_ACCESS_TOKEN",
            json_body={"content": args.get("content", "")},
        )

    async def minio_delete_object(args: dict[str, Any]) -> dict[str, Any]:
        bucket = str(args.get("bucket") or "").strip()
        key = str(args.get("key") or "").strip()
        if not (bucket and key):
            return {"ok": False, "error": "bucket and key are required"}
        return await rest_json(
            "DELETE",
            "MINIO_URL",
            f"/api/v1/buckets/{_q(bucket)}/objects/{_q(key)}",
            token_env="MINIO_ACCESS_TOKEN",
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
            {"realm": {"type": "string"}, "search": {"type": "string"}, "max": {"type": "integer"}},
            plugin="identity",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "keycloak_get_user",
            "Get a Keycloak user profile",
            keycloak_get_user,
            {"realm": {"type": "string"}, "user_id": {"type": "string"}},
            plugin="identity",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "keycloak_create_user",
            "Create a Keycloak user",
            keycloak_create_user,
            {"realm": {"type": "string"}, "username": {"type": "string"}, "email": {"type": "string"}, "enabled": {"type": "boolean"}},
            plugin="identity",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "keycloak_list_roles",
            "List realm roles in Keycloak",
            keycloak_list_roles,
            {"realm": {"type": "string"}},
            plugin="identity",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "keycloak_get_user_roles",
            "List realm roles assigned to a Keycloak user",
            keycloak_get_user_roles,
            {"realm": {"type": "string"}, "user_id": {"type": "string"}},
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
            "keycloak_remove_roles",
            "Remove Keycloak realm roles from a user",
            keycloak_remove_roles,
            {"realm": {"type": "string"}, "user_id": {"type": "string"}, "roles": {"type": "array"}},
            plugin="identity",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "keycloak_list_clients",
            "List OAuth/OIDC clients in a Keycloak realm",
            keycloak_list_clients,
            {"realm": {"type": "string"}, "client_id": {"type": "string"}},
            plugin="identity",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "keycloak_get_client_roles",
            "List roles defined on a Keycloak client",
            keycloak_get_client_roles,
            {"realm": {"type": "string"}, "client_uuid": {"type": "string"}},
            plugin="identity",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "keycloak_list_groups",
            "List groups in a Keycloak realm",
            keycloak_list_groups,
            {"realm": {"type": "string"}, "search": {"type": "string"}},
            plugin="identity",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "keycloak_reset_password",
            "Reset a Keycloak user's password",
            keycloak_reset_password,
            {"realm": {"type": "string"}, "user_id": {"type": "string"}, "password": {"type": "string"}, "temporary": {"type": "boolean"}},
            plugin="identity",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "kafka_list_topics",
            "List Kafka topics via Kafka UI",
            kafka_list_topics,
            {"cluster": {"type": "string"}, "search": {"type": "string"}, "show_internal": {"type": "boolean"}},
            plugin="infra",
            required_roles=("access-kafka-ui", "team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "kafka_describe_topic",
            "Describe Kafka topic partitions and config",
            kafka_describe_topic,
            {"cluster": {"type": "string"}, "topic": {"type": "string"}},
            plugin="infra",
            required_roles=("access-kafka-ui", "team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "kafka_create_topic",
            "Create a Kafka topic via Kafka UI",
            kafka_create_topic,
            {"cluster": {"type": "string"}, "name": {"type": "string"}, "partitions": {"type": "integer"}, "replication_factor": {"type": "integer"}},
            plugin="infra",
            required_roles=("team-platform", "am-ops", "am-admin"),
            is_write=True,
        ),
        domain_tool(
            "kafka_delete_topic",
            "Delete a Kafka topic via Kafka UI",
            kafka_delete_topic,
            {"cluster": {"type": "string"}, "topic": {"type": "string"}},
            plugin="infra",
            required_roles=("am-ops", "am-admin"),
            is_write=True,
        ),
        domain_tool(
            "kafka_list_consumer_groups",
            "List Kafka consumer groups and lag",
            kafka_list_consumer_groups,
            {"cluster": {"type": "string"}},
            plugin="infra",
            required_roles=("access-kafka-ui", "team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "kafka_get_consumer_group",
            "Get detailed consumer group offsets and lag",
            kafka_get_consumer_group,
            {"cluster": {"type": "string"}, "group_id": {"type": "string"}},
            plugin="infra",
            required_roles=("access-kafka-ui", "team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "kafka_list_brokers",
            "List Kafka cluster brokers and metrics",
            kafka_list_brokers,
            {"cluster": {"type": "string"}},
            plugin="infra",
            required_roles=("access-kafka-ui", "team-platform", "am-ops", "am-admin"),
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
        domain_tool(
            "openfga_list_tuples",
            "List OpenFGA authorization tuples (filterable by user/role or service_env object)",
            lambda args: _openfga_list(args),
            {"user": {"type": "string"}, "object": {"type": "string"}, "limit": {"type": "integer"}},
            plugin="identity",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "openfga_check",
            "Check whether roles are allowed read/write access to a service/plugin in an env",
            lambda args: _openfga_check(args),
            {
                "roles": {"type": "array", "items": {"type": "string"}},
                "env": {"type": "string"},
                "resource": {"type": "string"},
                "is_write": {"type": "boolean"},
            },
            plugin="identity",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "openfga_write_tuple",
            "Grant an OpenFGA tuple (am-admin only)",
            lambda args: _openfga_mutate("write", args),
            {"user": {"type": "string"}, "relation": {"type": "string"}, "object": {"type": "string"}},
            plugin="identity",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "openfga_delete_tuple",
            "Revoke an OpenFGA tuple (am-admin only)",
            lambda args: _openfga_mutate("delete", args),
            {"user": {"type": "string"}, "relation": {"type": "string"}, "object": {"type": "string"}},
            plugin="identity",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "cloudflare_upsert_dns",
            "Create or update a Cloudflare DNS record",
            cloudflare_upsert_dns,
            {"zone_id": {"type": "string"}, "record_id": {"type": "string"}, "type": {"type": "string"}, "name": {"type": "string"}, "content": {"type": "string"}},
            plugin="infra",
            required_roles=("team-platform", "am-ops", "am-admin"),
            is_write=True,
        ),
        domain_tool(
            "cloudflare_delete_dns",
            "Delete a Cloudflare DNS record",
            cloudflare_delete_dns,
            {"zone_id": {"type": "string"}, "record_id": {"type": "string"}},
            plugin="infra",
            required_roles=("am-ops", "am-admin"),
            is_write=True,
        ),
        domain_tool(
            "cloudflare_list_tunnels",
            "List Cloudflare Zero Trust tunnels",
            cloudflare_list_tunnels,
            {"account_id": {"type": "string"}},
            plugin="infra",
            required_roles=("team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "argocd_list_apps",
            "List ArgoCD Applications and sync/health status",
            argocd_list_apps,
            {"search": {"type": "string"}},
            plugin="infra",
            required_roles=("team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "argocd_get_app",
            "Get detailed ArgoCD Application manifest & status",
            argocd_get_app,
            {"name": {"type": "string"}},
            plugin="infra",
            required_roles=("team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "argocd_sync_app",
            "Trigger ArgoCD Application sync",
            argocd_sync_app,
            {"name": {"type": "string"}, "prune": {"type": "boolean"}},
            plugin="infra",
            required_roles=("team-platform", "am-ops", "am-admin"),
            is_write=True,
        ),
        domain_tool(
            "argocd_rollback_app",
            "Rollback an ArgoCD Application revision",
            argocd_rollback_app,
            {"name": {"type": "string"}, "history_id": {"type": "integer"}},
            plugin="infra",
            required_roles=("am-ops", "am-admin"),
            is_write=True,
        ),
        domain_tool(
            "minio_list_buckets",
            "List MinIO buckets",
            minio_list_buckets,
            plugin="infra",
            required_roles=("access-minio-read", "access-minio-write", "team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "minio_list_objects",
            "List objects in a MinIO bucket",
            minio_list_objects,
            {"bucket": {"type": "string"}, "prefix": {"type": "string"}},
            plugin="infra",
            required_roles=("access-minio-read", "access-minio-write", "team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "minio_put_object",
            "Upload an object to MinIO",
            minio_put_object,
            {"bucket": {"type": "string"}, "key": {"type": "string"}, "content": {"type": "string"}},
            plugin="infra",
            required_roles=("access-minio-write", "team-platform", "am-ops", "am-admin"),
            is_write=True,
        ),
        domain_tool(
            "minio_delete_object",
            "Delete an object from MinIO",
            minio_delete_object,
            {"bucket": {"type": "string"}, "key": {"type": "string"}},
            plugin="infra",
            required_roles=("access-minio-write", "am-ops", "am-admin"),
            is_write=True,
        ),
    ]


async def _openfga_list(args: dict[str, Any]) -> dict[str, Any]:
    from am_mcp_hub.services.openfga_service import list_openfga_tuples

    return await list_openfga_tuples(
        user_filter=str(args.get("user") or ""),
        object_filter=str(args.get("object") or ""),
        limit=int(args.get("limit") or 200),
    )


async def _openfga_check(args: dict[str, Any]) -> dict[str, Any]:
    from am_mcp_hub.services.openfga_service import check_openfga_access

    roles = [str(r) for r in (args.get("roles") or []) if str(r).strip()]
    return await check_openfga_access(
        roles=roles,
        env=str(args.get("env") or "dev"),
        resource=str(args.get("resource") or "platform"),
        is_write=bool(args.get("is_write")),
    )


async def _openfga_mutate(action: str, args: dict[str, Any]) -> dict[str, Any]:
    from am_mcp_hub.services.openfga_service import mutate_openfga_tuple

    return await mutate_openfga_tuple(
        action=action,
        user=str(args.get("user") or ""),
        relation=str(args.get("relation") or "reader"),
        obj=str(args.get("object") or ""),
    )
