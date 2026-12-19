from am_mcp_hub.adapters.registry import is_tool_allowed
from am_mcp_hub.adapters.upstream_mcp import build_default_upstreams
from am_mcp_hub.services.auth import AuthContext
from am_mcp_hub.services.plugin_registry import (
    INVENTORIED_SLUGS,
    get_plugin,
    inventoried_slugs_missing_plugin,
    list_plugins,
    plugin_for_slug,
)


def test_plugin_split_and_inventory():
    ids = {p.id for p in list_plugins()}
    assert "tooling" not in ids
    assert {"finance", "market-data", "product", "notifications", "release", "jarvis"} <= ids
    assert inventoried_slugs_missing_plugin() == []

    # Finance contains am-fin-agent and am-mcp-server
    fin = get_plugin("finance")
    assert fin is not None
    assert fin.upstream_slugs == ("am-fin-agent", "am-mcp-server")
    assert fin.host_slugs == ("am-fin-agent", "am-mcp-server")

    # Separate internal categories for upstox & am-asrax-product
    assert plugin_for_slug("upstox") == "market-data"
    assert plugin_for_slug("am-asrax-product") == "product"
    assert plugin_for_slug("novu") == "notifications"
    assert plugin_for_slug("tempo") == "observability"
    assert plugin_for_slug("am-dev-agent") == "developer"
    assert plugin_for_slug("jarvis-api") == "jarvis"
    assert plugin_for_slug("gitnexus") == "developer"
    assert plugin_for_slug("supops") == "infra"
    assert "ewaybill" not in INVENTORIED_SLUGS
    assert "gstr" not in INVENTORIED_SLUGS


def test_live_user_restricted_to_prod_finance_only():
    live_user = AuthContext(
        subject="live-1",
        org_slug="asrax",
        roles=("am-user", "default-roles-am-dev-realm", "offline_access", "uma_authorization"),
        scopes=("mcp:read", "mcp:tools"),
    )
    fin_tool = {
        "name": "fin_portfolio_summary",
        "plugin": "finance",
        "visibility": "subscriber",
        "required_roles": ("am-user", "team-apps", "am-ops", "am-admin"),
        "required_scope": "mcp:tools",
    }
    upstox_tool = {
        "name": "upstox_holdings",
        "plugin": "market-data",
        "visibility": "internal",
        "required_roles": ("team-apps", "am-ops", "am-admin"),
        "required_scope": "mcp:tools",
    }
    hub_tool = {
        "name": "hub_status",
        "plugin": "platform",
        "visibility": "internal",
        "required_roles": ("am-viewer", "team-platform", "am-ops", "am-admin"),
        "required_scope": "mcp:tools",
    }

    assert is_tool_allowed(live_user, fin_tool, env="prod") is True
    assert is_tool_allowed(live_user, fin_tool, env="dev") is False
    assert is_tool_allowed(live_user, fin_tool, env="preprod") is False
    assert is_tool_allowed(live_user, upstox_tool, env="prod") is False
    assert is_tool_allowed(live_user, hub_tool, env="prod") is False


def test_team_apps_rw_in_dev_ro_in_prod():
    dev_user = AuthContext(
        subject="eng-1",
        org_slug="asrax",
        roles=("team-apps",),
        scopes=("mcp:read", "mcp:tools", "mcp:write"),
    )
    read_tool = {
        "name": "qa_list_runs",
        "plugin": "developer",
        "visibility": "internal",
        "required_roles": ("team-apps", "am-ops", "am-admin"),
        "required_scope": "mcp:tools",
    }
    write_tool = {
        "name": "postman_update_env",
        "plugin": "developer",
        "visibility": "internal",
        "required_roles": ("team-apps", "am-ops", "am-admin"),
        "required_scope": "mcp:write",
        "is_write": True,
    }

    assert is_tool_allowed(dev_user, read_tool, env="dev") is True
    assert is_tool_allowed(dev_user, write_tool, env="dev") is True
    assert is_tool_allowed(dev_user, read_tool, env="prod") is True
    assert is_tool_allowed(dev_user, write_tool, env="prod") is False


def test_upstreams_resolve_per_env():
    preprod = {u.slug: u for u in build_default_upstreams("preprod")}
    assert preprod["am-fin-agent"].url == "https://am-preprod.asrax.in/ai/mcp"
    assert preprod["am-mcp-server"].plugin == "finance"
    assert preprod["am-mcp-server"].prefix == ""
    assert preprod["am-dev-agent"].plugin == "developer"
    assert preprod["jarvis-api"].plugin == "jarvis"
    assert preprod["gitnexus"].plugin == "developer"
