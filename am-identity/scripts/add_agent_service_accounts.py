"""Provision dedicated Keycloak service accounts (*-svc) for AM AI agents and store secrets in Vault.

Usage:
    python add_agent_service_accounts.py --env dev --apply
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass


@dataclass(frozen=True)
class AgentClientSpec:
    client_id: str
    description: str
    vault_service: str
    secret_prefix: str
    roles_by_env: dict[str, tuple[str, ...]]


AGENT_SPECS: tuple[AgentClientSpec, ...] = (
    AgentClientSpec(
        client_id="am-dev-agent-svc",
        description="AM Dev Agent autonomous service account",
        vault_service="am-dev-agent",
        secret_prefix="MCP",
        roles_by_env={
            "dev": ("service", "team-apps", "team-platform"),
            "preprod": ("service", "team-apps", "team-platform"),
            "prod": ("service", "team-apps", "team-platform"),
        },
    ),
    AgentClientSpec(
        client_id="jarvis-api-svc",
        description="ASRAX Jarvis autonomous service account",
        vault_service="jarvis-api",
        secret_prefix="JARVIS_MCP",
        roles_by_env={
            "dev": ("service", "jarvis-operator", "team-platform"),
            "preprod": ("service", "jarvis-approver", "team-platform"),
            "prod": ("service", "jarvis-prod-approver", "team-platform"),
        },
    ),
    AgentClientSpec(
        client_id="am-qa-agents-svc",
        description="AM QA Agents autonomous service account",
        vault_service="am-qa-agents",
        secret_prefix="MCP",
        roles_by_env={
            "dev": ("service", "access-qa-portal"),
            "preprod": ("service", "access-qa-portal"),
            "prod": ("service", "access-qa-portal"),
        },
    ),
    AgentClientSpec(
        client_id="am-mkt-agents-svc",
        description="AM Marketing Agents autonomous service account",
        vault_service="am-mkt-agents",
        secret_prefix="MCP",
        roles_by_env={
            "dev": ("service", "marketing"),
            "preprod": ("service", "marketing"),
            "prod": ("service", "marketing"),
        },
    ),
    AgentClientSpec(
        client_id="am-support-agent-svc",
        description="AM Support Agent autonomous service account",
        vault_service="am-support-agent",
        secret_prefix="MCP",
        roles_by_env={
            "dev": ("service", "access-support"),
            "preprod": ("service", "access-support"),
            "prod": ("service", "access-support"),
        },
    ),
)

REALMS = {"dev": "am-dev-realm", "preprod": "am-preprod-realm", "prod": "am-realm"}
HEADERS_UA = {"User-Agent": "am-mcp-setup/1.0"}


def _kc_token(kc_url: str, user: str, password: str) -> str:
    req = urllib.request.Request(
        f"{kc_url.rstrip('/')}/realms/master/protocol/openid-connect/token",
        data=urllib.parse.urlencode(
            {"grant_type": "password", "client_id": "admin-cli", "username": user, "password": password}
        ).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded", **HEADERS_UA},
    )
    return json.loads(urllib.request.urlopen(req, timeout=15).read().decode())["access_token"]


def _kc_api(kc_url: str, token: str, method: str, path: str, body: object | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{kc_url.rstrip('/')}{path}",
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", **HEADERS_UA},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        return exc.code, (json.loads(raw) if raw else None)


def _vault_get(vault_addr: str, vault_tok: str, path: str) -> dict[str, str]:
    req = urllib.request.Request(
        f"{vault_addr.rstrip('/')}/v1/{path}",
        headers={"X-Vault-Token": vault_tok, **HEADERS_UA},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode())["data"]["data"]
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {}
        raise


def _vault_post(vault_addr: str, vault_tok: str, path: str, data: dict[str, str]) -> int:
    req = urllib.request.Request(
        f"{vault_addr.rstrip('/')}/v1/{path}",
        data=json.dumps({"data": data}).encode(),
        method="POST",
        headers={"X-Vault-Token": vault_tok, "Content-Type": "application/json", **HEADERS_UA},
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status


def provision(env: str, vault_addr: str, vault_tok: str, *, apply: bool) -> None:
    realm = REALMS[env]
    id_cfg = _vault_get(vault_addr, vault_tok, f"apps/data/{env}/services/am-identity")
    kc_url = id_cfg["KEYCLOAK_URL"].rstrip("/")
    kc_tok = _kc_token(kc_url, id_cfg["KEYCLOAK_ADMIN_USER"], id_cfg["KEYCLOAK_ADMIN_PASSWORD"])
    root = f"/admin/realms/{realm}"

    for spec in AGENT_SPECS:
        roles = spec.roles_by_env[env]
        for rname in roles:
            st, _ = _kc_api(kc_url, kc_tok, "GET", f"{root}/roles/{rname}")
            if st == 404 and apply:
                _kc_api(kc_url, kc_tok, "POST", f"{root}/roles", {"name": rname})

        _, found = _kc_api(kc_url, kc_tok, "GET", f"{root}/clients?clientId={spec.client_id}")
        cid_uuid = next((c["id"] for c in (found or []) if c.get("clientId") == spec.client_id), None)
        if not cid_uuid and apply:
            _kc_api(
                kc_url,
                kc_tok,
                "POST",
                f"{root}/clients",
                {
                    "clientId": spec.client_id,
                    "name": spec.description,
                    "publicClient": False,
                    "standardFlowEnabled": False,
                    "directAccessGrantsEnabled": False,
                    "serviceAccountsEnabled": True,
                },
            )
            _, found = _kc_api(kc_url, kc_tok, "GET", f"{root}/clients?clientId={spec.client_id}")
            cid_uuid = next((c["id"] for c in (found or []) if c.get("clientId") == spec.client_id), None)

        if not cid_uuid:
            print(f"{spec.client_id}: missing (dry-run)")
            continue

        if apply:
            _, sa_user = _kc_api(kc_url, kc_tok, "GET", f"{root}/clients/{cid_uuid}/service-account-user")
            role_reps = []
            for rname in roles:
                st, rep = _kc_api(kc_url, kc_tok, "GET", f"{root}/roles/{rname}")
                if st == 200 and rep:
                    role_reps.append(rep)
            if sa_user and role_reps:
                _kc_api(kc_url, kc_tok, "POST", f"{root}/users/{sa_user['id']}/role-mappings/realm", role_reps)

            _, sec = _kc_api(kc_url, kc_tok, "GET", f"{root}/clients/{cid_uuid}/client-secret")
            secret_val = (sec or {}).get("value") or ""
            vpath = f"apps/data/{env}/services/{spec.vault_service}"
            cur_v = _vault_get(vault_addr, vault_tok, vpath)
            cur_v[f"{spec.secret_prefix}_CLIENT_ID"] = spec.client_id
            if secret_val:
                cur_v[f"{spec.secret_prefix}_CLIENT_SECRET"] = secret_val
            _vault_post(vault_addr, vault_tok, vpath, cur_v)
        print(f"{spec.client_id}: ok roles={list(roles)} vault={spec.vault_service}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--env", choices=("dev", "preprod", "prod"), default="dev")
    p.add_argument("--vault-addr", default="https://vault.asrax.in")
    p.add_argument("--vault-token", required=True)
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    provision(args.env, args.vault_addr, args.vault_token, apply=args.apply)


if __name__ == "__main__":
    main()
