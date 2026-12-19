import httpx

from am_platform_security import OpenFGAEngine, YamlPolicyEngine, authorize_request, get_authorizer


def test_yaml_engine_policy_rules():
    eng = YamlPolicyEngine()
    assert eng.check(principal="u1", roles=["am-user", "default-roles-am-dev-realm"], env="prod", resource="finance", is_write=False) is True
    assert eng.check(principal="u1", roles=["am-user"], env="dev", resource="finance", is_write=False) is False
    assert eng.check(principal="u1", roles=["am-user"], env="prod", resource="platform", is_write=False) is False
    assert eng.check(principal="u1", roles=["am-user"], env="prod", resource="market-data", is_write=False) is False

    # access-support: R/W support, read-only notifications/billing, denied infra
    assert eng.check(principal="sa1", roles=["access-support"], env="prod", resource="support", is_write=True) is True
    assert eng.check(principal="sa1", roles=["access-support"], env="prod", resource="billing", is_write=False) is True
    assert eng.check(principal="sa1", roles=["access-support"], env="prod", resource="billing", is_write=True) is False
    assert eng.check(principal="sa1", roles=["access-support"], env="dev", resource="infra", is_write=False) is False


def test_openfga_unreachable_falls_back_to_yaml_not_open(monkeypatch):
    def _boom(*args, **kwargs):
        raise httpx.ConnectError("openfga down")

    monkeypatch.setattr(httpx.Client, "post", _boom)
    monkeypatch.setenv("OPENFGA_API_URL", "http://127.0.0.1:19999")
    monkeypatch.setenv("OPENFGA_STORE_ID", "store-1")
    monkeypatch.setenv("OPENFGA_FALLBACK_YAML", "true")

    # Falls back to YAML: allows valid dev write, still denies prod write & am-user dev
    d_ok = authorize_request("dev", ["team-apps"], "developer", method="POST")
    d_deny = authorize_request("prod", ["team-apps"], "developer", method="POST")
    d_live = authorize_request("dev", ["am-user"], "finance", method="GET")
    assert d_ok.allowed is True
    assert d_deny.allowed is False
    assert d_live.allowed is False


def test_openfga_without_fallback_fails_closed(monkeypatch):
    def _boom(*args, **kwargs):
        raise httpx.ConnectError("openfga down")

    monkeypatch.setattr(httpx.Client, "post", _boom)
    eng = OpenFGAEngine("http://127.0.0.1:19999", "store-1", fallback=None)
    assert eng.check(principal="u1", roles=["am-admin"], env="dev", resource="platform", is_write=True) is False


def test_openfga_batch_check_fallback(monkeypatch):
    def _boom(*args, **kwargs):
        raise httpx.ConnectError("openfga down")

    monkeypatch.setattr(httpx.Client, "post", _boom)
    monkeypatch.setenv("OPENFGA_API_URL", "http://127.0.0.1:19999")
    monkeypatch.setenv("OPENFGA_STORE_ID", "store-1")
    monkeypatch.setenv("OPENFGA_FALLBACK_YAML", "true")
    authz = get_authorizer()
    res = authz.batch_check(
        principal="sa-mkt",
        roles=["marketing"],
        env="dev",
        items=[("marketing", True), ("infra", False)],
    )
    assert res[("marketing", True)] is True
    assert res[("infra", False)] is False
