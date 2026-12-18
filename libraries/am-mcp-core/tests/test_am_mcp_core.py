from am_mcp_core import (
    authorize_request,
    build_hub_mcp_entries,
    cluster_service_url,
    hub_mcp_url,
    hub_server_name,
    is_env_action_allowed,
)


def test_env_helpers():
    assert hub_server_name("dev") == "am-mcp-hub-dev"
    assert hub_mcp_url("preprod") == "https://am-preprod.asrax.in/hub/mcp"
    assert hub_mcp_url("prod") == "https://am.asrax.in/hub/mcp"
    assert (
        cluster_service_url("am-fin-agent", "am-agents", 8090, path="/ai/mcp", env="preprod")
        == "http://am-fin-agent-preprod.am-agents-preprod.svc.cluster.local:8090/ai/mcp"
    )


def test_live_user_prod_finance_only():
    assert is_env_action_allowed("prod", ["am-user"], "finance", is_write=False) is True
    assert is_env_action_allowed("dev", ["am-user"], "finance", is_write=False) is False
    assert is_env_action_allowed("preprod", ["am-user"], "finance", is_write=False) is False
    assert is_env_action_allowed("prod", ["am-user"], "platform", is_write=False) is False
    assert is_env_action_allowed("prod", ["am-user"], "market-data", is_write=False) is False


def test_team_apps_dev_rw_prod_ro():
    assert is_env_action_allowed("dev", ["team-apps"], "developer", is_write=True) is True
    assert is_env_action_allowed("preprod", ["team-apps"], "developer", is_write=True) is False
    assert is_env_action_allowed("prod", ["team-apps"], "developer", is_write=True) is False
    assert is_env_action_allowed("prod", ["team-apps"], "developer", is_write=False) is True
    assert is_env_action_allowed("prod", ["am-admin"], "identity", is_write=True) is True


def test_build_hub_mcp_entries():
    entries = build_hub_mcp_entries(tokens={"dev": "tok-dev"})
    assert list(entries.keys()) == [
        "am-mcp-hub-dev",
        "am-mcp-hub-preprod",
        "am-mcp-hub-prod",
    ]
    assert entries["am-mcp-hub-dev"]["headers"] == {"Authorization": "Bearer tok-dev"}
    assert "headers" not in entries["am-mcp-hub-prod"]


def test_authorize_request_for_api_gateways():
    d_dev = authorize_request("dev", ["team-apps"], "developer", method="POST")
    assert d_dev.allowed is True and d_dev.is_write is True

    d_prod_write = authorize_request("prod", ["team-apps"], "developer", method="DELETE")
    assert d_prod_write.allowed is False
    assert d_prod_write.reason == "write_denied_in_prod"

    d_live = authorize_request("dev", ["am-user"], "finance", method="GET")
    assert d_live.allowed is False
    assert d_live.reason == "live_user_restricted_to_prod_finance"
