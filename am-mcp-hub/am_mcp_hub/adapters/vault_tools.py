"""High-security HashiCorp Vault KV v2, mounts, and ACL policy tools."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from am_mcp_hub.adapters._http_bridge import domain_tool, rest_json

_BLOCKED_VAULT_PREFIXES = (
    "sys/raw",
    "sys/seal",
    "sys/unseal",
    "sys/generate-root",
    "sys/rekey",
    "auth/token",
    "cubbyhole",
)


def _q(val: Any) -> str:
    return quote(str(val or "").strip(), safe="")


def _clean_vault_path(val: Any) -> tuple[str, str | None]:
    raw = str(val or "").strip().strip("/")
    if any(c in raw for c in ("\x00", "\r", "\n")) or ".." in raw.split("/"):
        return "", "Invalid Vault path"
    parts = [p for p in raw.split("/") if p]
    return "/".join(_q(p) for p in parts), None


async def _vault(
    method: str,
    subpath: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    norm = subpath.lstrip("/").removeprefix("v1/").lower()
    if any(norm == p or norm.startswith(f"{p}/") for p in _BLOCKED_VAULT_PREFIXES):
        return {"ok": False, "error": "Access to sensitive Vault system/token path is blocked"}
    return await rest_json(
        method,
        "VAULT_ADDR",
        subpath,
        default_base_url="https://vault.asrax.in",
        token_env="VAULT_TOKEN",
        auth_scheme="x-vault-token",
        extra_headers=extra_headers,
        params=params,
        json_body=json_body,
    )


def _vault_kv_path(args: dict[str, Any], kind: str, *, require_path: bool = True) -> tuple[str, str | None]:
    mount, err = _clean_vault_path(args.get("mount") or "apps")
    if err or not mount:
        return "", err or "mount is required"
    path, err = _clean_vault_path(args.get("path") or "")
    if err:
        return "", err
    if require_path and not path:
        return "", "path is required"
    return f"/v1/{mount}/{kind}/{path}".rstrip("/"), None


def build_vault_tools() -> list[dict[str, Any]]:
    """Build RBAC-gated HashiCorp Vault KV v2, mount, and ACL policy tools."""

    async def vault_list_secrets(args: dict[str, Any]) -> dict[str, Any]:
        vp, err = _vault_kv_path(args, "metadata", require_path=False)
        return {"ok": False, "error": err} if err else await _vault("LIST", vp)

    async def vault_read_metadata(args: dict[str, Any]) -> dict[str, Any]:
        vp, err = _vault_kv_path(args, "metadata")
        return {"ok": False, "error": err} if err else await _vault("GET", vp)

    async def vault_read_secret(args: dict[str, Any]) -> dict[str, Any]:
        vp, err = _vault_kv_path(args, "data")
        if err:
            return {"ok": False, "error": err}
        params = {"version": int(args["version"])} if args.get("version") is not None else None
        res = await _vault("GET", vp, params=params)
        if not res.get("ok") or bool(args.get("reveal", False)):
            return res
        # High-security default: redact secret values unless reveal=True is explicitly requested.
        payload = res.get("data")
        if isinstance(payload, dict):
            inner = payload.get("data")
            if isinstance(inner, dict) and isinstance(inner.get("data"), dict):
                inner["data"] = {k: "***" for k in inner["data"]}
                payload["redacted"] = True
        return res

    async def vault_write_secret(args: dict[str, Any]) -> dict[str, Any]:
        vp, err = _vault_kv_path(args, "data")
        if err:
            return {"ok": False, "error": err}
        return await _vault("POST", vp, json_body={"data": args.get("data") or {}})

    async def vault_patch_secret(args: dict[str, Any]) -> dict[str, Any]:
        vp, err = _vault_kv_path(args, "data")
        if err:
            return {"ok": False, "error": err}
        return await _vault(
            "PATCH",
            vp,
            extra_headers={"Content-Type": "application/merge-patch+json"},
            json_body={"data": args.get("data") or {}},
        )

    async def vault_delete_secret(args: dict[str, Any]) -> dict[str, Any]:
        versions = args.get("versions")
        if versions:
            vp, err = _vault_kv_path(args, "delete")
            return {"ok": False, "error": err} if err else await _vault("POST", vp, json_body={"versions": versions})
        vp, err = _vault_kv_path(args, "data")
        return {"ok": False, "error": err} if err else await _vault("DELETE", vp)

    async def vault_undelete_secret(args: dict[str, Any]) -> dict[str, Any]:
        vp, err = _vault_kv_path(args, "undelete")
        versions = args.get("versions") or []
        if err or not versions:
            return {"ok": False, "error": err or "versions array is required"}
        return await _vault("POST", vp, json_body={"versions": versions})

    async def vault_destroy_secret(args: dict[str, Any]) -> dict[str, Any]:
        vp, err = _vault_kv_path(args, "destroy")
        versions = args.get("versions") or []
        if err or not versions:
            return {"ok": False, "error": err or "versions array is required"}
        return await _vault("POST", vp, json_body={"versions": versions})

    async def vault_list_mounts(_: dict[str, Any]) -> dict[str, Any]:
        return await _vault("GET", "/v1/sys/mounts")

    async def vault_list_policies(_: dict[str, Any]) -> dict[str, Any]:
        return await _vault("LIST", "/v1/sys/policies/acl")

    async def vault_read_policy(args: dict[str, Any]) -> dict[str, Any]:
        name, err = _clean_vault_path(args.get("name"))
        if err or not name:
            return {"ok": False, "error": err or "name is required"}
        return await _vault("GET", f"/v1/sys/policies/acl/{name}")

    async def vault_write_policy(args: dict[str, Any]) -> dict[str, Any]:
        name, err = _clean_vault_path(args.get("name"))
        policy = str(args.get("policy") or "")
        if err or not name or not policy:
            return {"ok": False, "error": err or "name and policy are required"}
        return await _vault("PUT", f"/v1/sys/policies/acl/{name}", json_body={"policy": policy})

    async def vault_delete_policy(args: dict[str, Any]) -> dict[str, Any]:
        name, err = _clean_vault_path(args.get("name"))
        if err or not name:
            return {"ok": False, "error": err or "name is required"}
        return await _vault("DELETE", f"/v1/sys/policies/acl/{name}")

    async def vault_seal_status(_: dict[str, Any]) -> dict[str, Any]:
        return await _vault("GET", "/v1/sys/seal-status")

    async def vault_list_auth(_: dict[str, Any]) -> dict[str, Any]:
        return await _vault("GET", "/v1/sys/auth")

    async def vault_enable_mount(args: dict[str, Any]) -> dict[str, Any]:
        path, err = _clean_vault_path(args.get("path"))
        engine_type = str(args.get("type") or "kv").strip()
        if err or not path:
            return {"ok": False, "error": err or "path is required"}
        body: dict[str, Any] = {"type": engine_type}
        if args.get("description"):
            body["description"] = str(args["description"])
        if args.get("options"):
            body["options"] = args["options"]
        elif engine_type == "kv":
            body["options"] = {"version": "2"}
        return await _vault("POST", f"/v1/sys/mounts/{path}", json_body=body)

    async def vault_update_metadata(args: dict[str, Any]) -> dict[str, Any]:
        vp, err = _vault_kv_path(args, "metadata")
        if err:
            return {"ok": False, "error": err}
        body = {k: args[k] for k in ("max_versions", "cas_required", "delete_version_after", "custom_metadata") if args.get(k) is not None}
        return await _vault("POST", vp, json_body=body)

    async def vault_delete_metadata(args: dict[str, Any]) -> dict[str, Any]:
        vp, err = _vault_kv_path(args, "metadata")
        return {"ok": False, "error": err} if err else await _vault("DELETE", vp)

    async def vault_list_auth_roles(args: dict[str, Any]) -> dict[str, Any]:
        mount, err = _clean_vault_path(args.get("auth_mount") or "kubernetes")
        if err or not mount:
            return {"ok": False, "error": err or "auth_mount is required"}
        return await _vault("LIST", f"/v1/auth/{mount}/role")

    async def vault_read_auth_role(args: dict[str, Any]) -> dict[str, Any]:
        mount, err = _clean_vault_path(args.get("auth_mount") or "kubernetes")
        name, nerr = _clean_vault_path(args.get("name"))
        if err or nerr or not (mount and name):
            return {"ok": False, "error": err or nerr or "auth_mount and name are required"}
        return await _vault("GET", f"/v1/auth/{mount}/role/{name}")

    async def vault_write_auth_role(args: dict[str, Any]) -> dict[str, Any]:
        mount, err = _clean_vault_path(args.get("auth_mount") or "kubernetes")
        name, nerr = _clean_vault_path(args.get("name"))
        if err or nerr or not (mount and name):
            return {"ok": False, "error": err or nerr or "auth_mount and name are required"}
        return await _vault("POST", f"/v1/auth/{mount}/role/{name}", json_body=args.get("config") or {})

    async def vault_lookup_lease(args: dict[str, Any]) -> dict[str, Any]:
        lid = str(args.get("lease_id") or "").strip()
        if not lid:
            return {"ok": False, "error": "lease_id is required"}
        return await _vault("PUT", "/v1/sys/leases/lookup", json_body={"lease_id": lid})

    async def vault_revoke_lease(args: dict[str, Any]) -> dict[str, Any]:
        lid = str(args.get("lease_id") or "").strip()
        if not lid:
            return {"ok": False, "error": "lease_id is required"}
        return await _vault("PUT", "/v1/sys/leases/revoke", json_body={"lease_id": lid})

    return [
        domain_tool(
            "vault_list_secrets",
            "List Vault KV v2 secret keys under a mount/path",
            vault_list_secrets,
            {"mount": {"type": "string"}, "path": {"type": "string"}},
            plugin="vault",
            required_roles=("team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_read_metadata",
            "Read Vault KV v2 secret metadata & version history (no secret values)",
            vault_read_metadata,
            {"mount": {"type": "string"}, "path": {"type": "string"}},
            plugin="vault",
            required_roles=("team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_read_secret",
            "Read a Vault KV v2 secret (am-admin only; values redacted unless reveal=true)",
            vault_read_secret,
            {"mount": {"type": "string"}, "path": {"type": "string"}, "version": {"type": "integer"}, "reveal": {"type": "boolean"}},
            plugin="vault",
            required_roles=("am-admin",),
        ),
        domain_tool(
            "vault_write_secret",
            "Write/overwrite a Vault KV v2 secret (am-ops in dev; am-admin in all envs)",
            vault_write_secret,
            {"mount": {"type": "string"}, "path": {"type": "string"}, "data": {"type": "object"}},
            plugin="vault",
            required_roles=("am-ops", "am-admin"),
            is_write=True,
        ),
        domain_tool(
            "vault_patch_secret",
            "Merge-patch keys in an existing Vault KV v2 secret without overwriting others",
            vault_patch_secret,
            {"mount": {"type": "string"}, "path": {"type": "string"}, "data": {"type": "object"}},
            plugin="vault",
            required_roles=("am-ops", "am-admin"),
            is_write=True,
        ),
        domain_tool(
            "vault_delete_secret",
            "Soft-delete latest or specific versions of a Vault KV v2 secret (am-admin only)",
            vault_delete_secret,
            {"mount": {"type": "string"}, "path": {"type": "string"}, "versions": {"type": "array", "items": {"type": "integer"}}},
            plugin="vault",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "vault_undelete_secret",
            "Restore soft-deleted versions of a Vault KV v2 secret (am-admin only)",
            vault_undelete_secret,
            {"mount": {"type": "string"}, "path": {"type": "string"}, "versions": {"type": "array", "items": {"type": "integer"}}},
            plugin="vault",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "vault_destroy_secret",
            "Permanently destroy specific versions of a Vault KV v2 secret (am-admin only)",
            vault_destroy_secret,
            {"mount": {"type": "string"}, "path": {"type": "string"}, "versions": {"type": "array", "items": {"type": "integer"}}},
            plugin="vault",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "vault_list_mounts",
            "List enabled Vault secret engines/mounts",
            vault_list_mounts,
            plugin="vault",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_list_policies",
            "List Vault ACL policies",
            vault_list_policies,
            plugin="vault",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_read_policy",
            "Read a Vault ACL policy",
            vault_read_policy,
            {"name": {"type": "string"}},
            plugin="vault",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_write_policy",
            "Create or update a Vault ACL policy (am-admin only)",
            vault_write_policy,
            {"name": {"type": "string"}, "policy": {"type": "string"}},
            plugin="vault",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "vault_delete_policy",
            "Delete a Vault ACL policy (am-admin only)",
            vault_delete_policy,
            {"name": {"type": "string"}},
            plugin="vault",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "vault_seal_status",
            "Check Vault seal status, threshold, and cluster state",
            vault_seal_status,
            plugin="vault",
            required_roles=("team-platform", "am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_list_auth",
            "List enabled Vault auth methods",
            vault_list_auth,
            plugin="vault",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_enable_mount",
            "Enable a Vault secrets engine mount (am-admin only)",
            vault_enable_mount,
            {"path": {"type": "string"}, "type": {"type": "string"}, "description": {"type": "string"}, "options": {"type": "object"}},
            plugin="vault",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "vault_update_metadata",
            "Update Vault KV v2 secret metadata/versioning settings (am-admin only)",
            vault_update_metadata,
            {"mount": {"type": "string"}, "path": {"type": "string"}, "max_versions": {"type": "integer"}, "cas_required": {"type": "boolean"}, "custom_metadata": {"type": "object"}},
            plugin="vault",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "vault_delete_metadata",
            "Permanently delete all versions and metadata of a Vault KV v2 secret (am-admin only)",
            vault_delete_metadata,
            {"mount": {"type": "string"}, "path": {"type": "string"}},
            plugin="vault",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "vault_list_auth_roles",
            "List roles for a Vault auth mount (kubernetes, approle, oidc)",
            vault_list_auth_roles,
            {"auth_mount": {"type": "string"}},
            plugin="vault",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_read_auth_role",
            "Read a Vault auth role configuration (e.g. bound service accounts & policies)",
            vault_read_auth_role,
            {"auth_mount": {"type": "string"}, "name": {"type": "string"}},
            plugin="vault",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_write_auth_role",
            "Create or update a Vault auth role (am-admin only)",
            vault_write_auth_role,
            {"auth_mount": {"type": "string"}, "name": {"type": "string"}, "config": {"type": "object"}},
            plugin="vault",
            required_roles=("am-admin",),
            is_write=True,
        ),
        domain_tool(
            "vault_lookup_lease",
            "Inspect a Vault dynamic secret lease TTL and metadata",
            vault_lookup_lease,
            {"lease_id": {"type": "string"}},
            plugin="vault",
            required_roles=("am-ops", "am-admin"),
        ),
        domain_tool(
            "vault_revoke_lease",
            "Revoke a Vault dynamic secret lease (am-admin only)",
            vault_revoke_lease,
            {"lease_id": {"type": "string"}},
            plugin="vault",
            required_roles=("am-admin",),
            is_write=True,
        ),
    ]
