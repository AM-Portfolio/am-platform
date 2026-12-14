"""The client setup script may only read and add. It never changes or deletes."""

import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "add_mcp_clients.py"
_SPEC = importlib.util.spec_from_file_location("add_mcp_clients", _PATH)
script = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(script)

ROOT = "/admin/realms/am-dev-realm"


class FakeKeycloak:
    def __init__(self, clients=(), role_exists=False, account_roles=()):
        self.clients = {c: f"uuid-{c}" for c in clients}
        self.role_exists = role_exists
        self.account_roles = list(account_roles)
        self.calls = []
        self.created = {}

    def __call__(self, method, path, body=None):
        self.calls.append((method, path))
        if method == "GET" and "/clients?clientId=" in path:
            name = path.rsplit("=", 1)[1]
            return 200, [{"id": self.clients[name], "clientId": name}] if name in self.clients else []
        if method == "POST" and path == ROOT + "/clients":
            self.clients[body["clientId"]] = f"uuid-{body['clientId']}"
            self.created[body["clientId"]] = body
            return 201, {}
        if path == ROOT + "/roles/service":
            return (200, {"id": "r1", "name": "service"}) if self.role_exists else (404, {})
        if method == "POST" and path == ROOT + "/roles":
            self.role_exists = True
            return 201, {}
        if path.endswith("/service-account-user"):
            return 200, {"id": "sa-user"}
        if path.endswith("/role-mappings/realm"):
            if method == "POST":
                self.account_roles += [r["name"] for r in body]
                return 204, {}
            return 200, [{"name": n} for n in self.account_roles]
        if path.endswith("/client-secret"):
            return 200, {"value": "secret-of-" + path.split("/")[-2]}
        raise AssertionError((method, path))


def test_dry_run_adds_nothing():
    kc = FakeKeycloak()
    assert script.ensure_clients(kc, "dev", apply=False) is None
    assert {m for m, _ in kc.calls} == {"GET"}


def test_apply_creates_both_clients_with_the_service_role():
    kc = FakeKeycloak()
    secrets = script.ensure_clients(kc, "dev", apply=True)

    web = kc.created["am-mcp"]
    assert web["redirectUris"] == ["https://am-dev.asrax.in/identity/oauth/keycloak/callback"]
    assert web["publicClient"] is False and web["serviceAccountsEnabled"] is False
    assert "offline_access" in web["optionalClientScopes"]
    hub = kc.created["am-mcp-hub"]
    assert hub["serviceAccountsEnabled"] is True and hub["standardFlowEnabled"] is False
    assert kc.account_roles == ["service"]
    assert secrets == {
        "MCP_CLIENT_SECRET": "secret-of-uuid-am-mcp",
        "HUB_CLIENT_SECRET": "secret-of-uuid-am-mcp-hub",
    }
    assert {m for m, _ in kc.calls} <= {"GET", "POST"}


def test_existing_clients_and_role_are_left_alone():
    kc = FakeKeycloak(clients=("am-mcp", "am-mcp-hub"), role_exists=True, account_roles=["service"])
    secrets = script.ensure_clients(kc, "dev", apply=True)
    assert [c for c in kc.calls if c[0] != "GET"] == []
    assert secrets["MCP_CLIENT_SECRET"] == "secret-of-uuid-am-mcp"


def test_other_methods_and_realms_are_refused():
    for method, path in [
        ("PUT", ROOT + "/clients/x"),
        ("DELETE", ROOT + "/clients/x"),
        ("POST", "/admin/realms/am-realm/clients"),
        ("POST", "/admin/realms"),
        ("GET", ROOT + "/../am-realm/clients"),
    ]:
        with pytest.raises(SystemExit):
            script.check_allowed(method, path, "am-dev-realm")


@pytest.mark.parametrize(
    "env, realm, host",
    [
        ("preprod", "am-preprod-realm", "am-preprod.asrax.in"),
        ("prod", "am-realm", "am.asrax.in"),
    ],
)
def test_preprod_and_prod_get_clients_in_their_own_realm_and_no_secret_is_read(env, realm, host):
    global ROOT
    dev_root, ROOT = ROOT, f"/admin/realms/{realm}"
    try:
        kc = FakeKeycloak()
        assert script.ensure_clients(kc, env, apply=True) is None
    finally:
        ROOT = dev_root

    assert kc.created["am-mcp"]["redirectUris"] == [f"https://{host}/identity/oauth/keycloak/callback"]
    assert set(kc.created) == {"am-mcp", "am-mcp-hub"}
    assert all(path.startswith(f"/admin/realms/{realm}/") for _, path in kc.calls)
    assert not any(path.endswith("/client-secret") for _, path in kc.calls)


def test_asrax_login_comes_from_keycloak_env_first(tmp_path, monkeypatch):
    (tmp_path / "credentials.d").mkdir()
    (tmp_path / "credentials.env").write_text("KEYCLOAK_ADMIN=old\nKEYCLOAK_ADMIN_PASSWORD=old-pass\n")
    (tmp_path / "credentials.d" / "keycloak.env").write_text(
        'export KEYCLOAK_ADMIN_USER="boss"\nKEYCLOAK_ADMIN_PASSWORD=new-pass\n'
    )
    monkeypatch.setenv("ASRAX_HOME", str(tmp_path))
    assert script.admin_login(True) == ("boss", "new-pass")


def test_missing_login_names_what_was_found_but_no_values(tmp_path, monkeypatch):
    (tmp_path / "credentials.d").mkdir()
    (tmp_path / "credentials.d" / "keycloak.env").write_text("KEYCLOAK_URL=https://hidden.example\n")
    monkeypatch.setenv("ASRAX_HOME", str(tmp_path))
    with pytest.raises(SystemExit) as stopped:
        script.admin_login(True)
    assert "KEYCLOAK_URL" in str(stopped.value)
    assert "hidden.example" not in str(stopped.value)
