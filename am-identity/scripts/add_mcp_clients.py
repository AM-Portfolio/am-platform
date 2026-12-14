"""Set up AI-tool sign-in: two Keycloak clients per environment, and on dev their secrets too.

    python add_mcp_clients.py            look only (default): shows what is missing
    python add_mcp_clients.py --apply    add what is missing

    --env dev|preprod|prod|all   which realm (default dev; "all" is all three)

Add --asrax to take the Keycloak admin login from ~/.asrax/credentials.d/keycloak.env.

In Keycloak it only reads and adds (GET and POST), only in the chosen realms. Anything that
already exists is left as it is. Preprod and prod get the clients only: no secret is read and no
service is touched. With --apply on dev it also adds one Kubernetes secret, sets it on
am-identity-dev and am-mcp-hub-dev (both restart), and copies the hub's /tmp data across the
restart. Secrets are never printed or written to disk.
"""

import getpass
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://auth.asrax.in"
# environment: (realm, public address of am-identity)
ENVS = {
    "dev": ("am-dev-realm", "https://am-dev.asrax.in/identity"),
    "preprod": ("am-preprod-realm", "https://am-preprod.asrax.in/identity"),
    "prod": ("am-realm", "https://am.asrax.in/identity"),
}
TOKEN_URL = f"{BASE}/realms/am-dev-realm/protocol/openid-connect/token"
# Cloudflare refuses the default Python agent name.
AGENT = "am-mcp-setup/1.0"

SECRET_NAME = "am-dev-mcp-clients"
KUBECONFIG = Path.home() / ".asrax" / "kubeconfig.dev.local"
KUBECTL = ["kubectl", "--context", "kind-am-dev-apps", "-n", "am-apps-dev"]

CLIENTS = {
    "am-mcp": {
        "name": "AI tools signing in for a user",
        "publicClient": False,
        "standardFlowEnabled": True,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": False,
        "optionalClientScopes": ["offline_access"],
    },
    "am-mcp-hub": {
        "name": "MCP hub checking tool tokens",
        "publicClient": False,
        "standardFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": True,
    },
}
SECRET_KEYS = {"am-mcp": "MCP_CLIENT_SECRET", "am-mcp-hub": "HUB_CLIENT_SECRET"}


def check_allowed(method, path, realm):
    """The only admin calls this script may make."""
    root = "/admin/realms/" + realm
    inside = path == root or path.startswith((root + "/", root + "?"))
    if method not in ("GET", "POST") or ".." in path or not inside:
        sys.exit(f"Refused: {method} {path}")


def ensure_clients(api, env, apply):
    """Add the missing clients and role in one realm. Returns dev's secrets when applying."""
    realm, identity_url = ENVS[env]
    root = "/admin/realms/" + realm

    def call(method, path, body=None, ok=(200, 201, 204)):
        check_allowed(method, path, realm)
        status, data = api(method, path, body)
        if status not in ok:
            sys.exit(f"{method} {path} failed ({status}): {data}")
        return status, data

    def find(client_id):
        _, found = call("GET", f"{root}/clients?clientId={client_id}")
        return next((c["id"] for c in found if c.get("clientId") == client_id), None)

    uuids = {}
    for client_id, settings in CLIENTS.items():
        uuids[client_id] = find(client_id)
        if uuids[client_id]:
            print(f"  client {client_id}: already there, left as it is")
        elif not apply:
            print(f"  client {client_id}: missing, --apply would add it")
        else:
            body = {"clientId": client_id, "enabled": True, "protocol": "openid-connect", **settings}
            if client_id == "am-mcp":
                body["redirectUris"] = [f"{identity_url}/oauth/keycloak/callback"]
            call("POST", root + "/clients", body)
            uuids[client_id] = find(client_id)
            print(f"  client {client_id}: added")

    status, role = call("GET", root + "/roles/service", ok=(200, 404))
    if status == 404:
        print("  realm role service: missing" + ("" if apply else ", --apply would add it"))
        if apply:
            call("POST", root + "/roles", {"name": "service"})
            _, role = call("GET", root + "/roles/service")

    if not apply:
        return None

    _, account = call("GET", f"{root}/clients/{uuids['am-mcp-hub']}/service-account-user")
    mappings = f"{root}/users/{account['id']}/role-mappings/realm"
    _, held = call("GET", mappings)
    if not any(r["name"] == "service" for r in held):
        call("POST", mappings, [{"id": role["id"], "name": "service"}])
        print("  am-mcp-hub: given the service role")

    if env != "dev":
        return None  # nothing runs there yet that needs the secrets
    secrets = {}
    for client_id, key in SECRET_KEYS.items():
        _, data = call("GET", f"{root}/clients/{uuids[client_id]}/client-secret")
        if not data.get("value"):
            sys.exit(f"Client {client_id} has no secret. Check that it is a confidential client.")
        secrets[key] = data["value"]
    return secrets


def send(url, method="GET", form=None, body=None, token=None):
    headers, data = {"User-Agent": AGENT}, None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            status, text = resp.status, resp.read().decode(errors="replace")
    except urllib.error.HTTPError as err:
        status, text = err.code, err.read().decode(errors="replace")
    try:
        return status, json.loads(text) if text else {}
    except ValueError:
        return status, {}


def admin_login(use_asrax):
    if not use_asrax:
        return input("Keycloak admin user: "), getpass.getpass("Password: ")
    home = Path(os.environ.get("ASRAX_HOME") or Path.home() / ".asrax")
    found = {}
    # A later file wins, so the Keycloak file is last.
    for name in ("credentials.vault.env", "credentials.env", "credentials.d/keycloak.env"):
        try:
            lines = (home / name).read_text(encoding="utf-8-sig").splitlines()
        except OSError:
            continue
        values = {}
        for line in lines:
            key, sep, value = line.strip().removeprefix("export ").partition("=")
            value = value.strip().strip("'\"")
            if sep and value and not key.startswith("#"):
                values[key.strip()] = value
        if "KEYCLOAK_ADMIN_USER" in values:
            values.setdefault("KEYCLOAK_ADMIN", values["KEYCLOAK_ADMIN_USER"])
        found.update(values)
    user, password = found.get("KEYCLOAK_ADMIN"), found.get("KEYCLOAK_ADMIN_PASSWORD")
    if not user or not password:
        names = ", ".join(sorted(k for k in found if k.startswith("KEYCLOAK"))) or "none"
        sys.exit(
            f"No Keycloak admin user and password in {home}. "
            f"Keycloak settings found (names only): {names}"
        )
    return user, password


def kubectl(*args, stdin=None, stdout=subprocess.PIPE):
    done = subprocess.run(
        [*KUBECTL, *args],
        input=stdin,
        stdout=stdout,
        stderr=subprocess.PIPE,
        env={**os.environ, "KUBECONFIG": str(KUBECONFIG)},
    )
    if done.returncode:
        sys.exit(f"kubectl {args[0]} {args[1]} failed: {done.stderr.decode(errors='replace')[:500]}")
    return done.stdout


def give_dev_the_secrets(secrets):
    """Secrets travel on stdin only, never on a command line or through a file."""
    manifest = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": SECRET_NAME},
        "stringData": secrets,
    }
    kubectl("apply", "-f", "-", stdin=json.dumps(manifest).encode())

    # The hub keeps its data in /tmp, which a restart empties.
    with tempfile.NamedTemporaryFile(prefix="hub-tmp-", suffix=".tar", delete=False) as backup:
        # Name the entries, not ".": tar may not change the mode of /tmp itself on restore.
        kubectl("exec", "deploy/am-mcp-hub-dev", "--", "sh", "-c",
                "cd /tmp && tar -cf - $(ls -A)", stdout=backup)
    print(f"  hub data backed up to {backup.name}")

    source = f"--from=secret/{SECRET_NAME}"
    kubectl("set", "env", "deploy/am-identity-dev", source, "--keys=MCP_CLIENT_SECRET")
    kubectl("set", "env", "deploy/am-mcp-hub-dev", source, "--keys=HUB_CLIENT_SECRET")
    kubectl("set", "env", "deploy/am-mcp-hub-dev", f"OIDC_TOKEN_URL={TOKEN_URL}")
    for name in ("am-identity-dev", "am-mcp-hub-dev"):
        print(f"  waiting for {name} to restart")
        kubectl("rollout", "status", f"deploy/{name}", "--timeout=600s")

    kubectl("exec", "-i", "deploy/am-mcp-hub-dev", "--", "tar", "-xf", "-", "-C", "/tmp", stdin=Path(backup.name).read_bytes())
    print("  hub data restored")


def main():
    args = sys.argv[1:]
    env = "dev"
    if "--env" in args:
        at = args.index("--env")
        env = args[at + 1] if at + 1 < len(args) else ""
        args = args[:at] + args[at + 2 :]
    if env not in (*ENVS, "all") or [a for a in args if a not in ("--apply", "--asrax")]:
        sys.exit(__doc__)
    apply = "--apply" in args
    chosen = list(ENVS) if env == "all" else [env]

    user, password = admin_login("--asrax" in args)
    form = {"grant_type": "password", "client_id": "admin-cli",
            "username": user, "password": password}
    status, data = send(f"{BASE}/realms/master/protocol/openid-connect/token", "POST", form=form)
    if status != 200:
        sys.exit(f"Admin sign-in failed ({status}): {data.get('error_description', '')}")
    token = data["access_token"]

    def api(method, path, body=None):
        return send(BASE + path, method, body=body, token=token)

    secrets = None
    for name in chosen:
        print(f"Keycloak {BASE}, realm {ENVS[name][0]}" + ("" if apply else " (look only)"))
        secrets = ensure_clients(api, name, apply) or secrets
    if not apply:
        print("Nothing was changed. Run again with --apply to add what is missing.")
        return
    if secrets:
        give_dev_the_secrets(secrets)
    print("Done.")


if __name__ == "__main__":
    main()
