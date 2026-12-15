from am_mcp_hub.services.plugin_registry import (
    can_connect,
    filter_tools,
    get_plugin,
    inventoried_slugs_missing_plugin,
    list_plugins,
    plugin_for_slug,
)


def test_connect_denied_without_roles():
    assert can_connect(("am-viewer",), "marketing") is False
    assert can_connect(("marketing",), "marketing") is True
    assert can_connect(("am-admin",), "identity") is True


def test_filter_drops_other_plugin_tools():
    tools = [
        {"name": "vault_health", "plugin": "platform"},
        {"name": "mkt_run", "plugin": "marketing"},
    ]
    filtered = filter_tools(tools, "marketing")
    names = [t["name"] for t in filtered]
    assert names == ["mkt_run"]


def test_disabled_plugin_not_listed(monkeypatch):
    monkeypatch.setenv("HUB_DISABLED_PLUGINS", "corp")
    ids = {p.id for p in list_plugins()}
    assert "corp" not in ids
    assert get_plugin("corp") is not None
    assert get_plugin("corp").enabled is False


def test_every_inventoried_slug_has_plugin():
    assert inventoried_slugs_missing_plugin() == []
    assert plugin_for_slug("temporal") == "workflows"
    assert plugin_for_slug("vault") is None
