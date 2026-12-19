from am_mcp_hub.adapters.business_data import build_business_and_data_tools
from am_mcp_hub.adapters.notifications_obs import build_notifications_and_tempo_tools
from am_mcp_hub.adapters.ops_infra import build_ops_and_release_tools
from am_mcp_hub.adapters.registry import is_tool_allowed
from am_mcp_hub.adapters.vault_tools import build_vault_tools
from am_mcp_hub.adapters.workflows_dev import build_workflows_and_dev_tools
from am_mcp_hub.services.auth import AuthContext


def _all_domain_tools() -> dict[str, dict]:
    items = (
        build_notifications_and_tempo_tools()
        + build_workflows_and_dev_tools()
        + build_ops_and_release_tools()
        + build_vault_tools()
        + build_business_and_data_tools()
    )
    return {t["name"]: t for t in items}


def test_all_new_domain_tools_registered():
    tools = _all_domain_tools()
    expected = {
        "novu_list_workflows",
        "novu_trigger",
        "novu_subscriber_get",
        "engage_campaigns",
        "tempo_search_traces",
        "tempo_get_trace",
        "temporal_list_workflows",
        "n8n_list_workflows",
        "n8n_trigger_webhook",
        "postman_list_collections",
        "growthbook_list_features",
        "growthbook_toggle_feature",
        "bytebase_list_instances",
        "bytebase_create_issue",
        "keycloak_list_users",
        "keycloak_assign_roles",
        "cloudflare_list_zones",
        "gcloud_list_projects",
        "subscription_get_plan",
        "play_console_tracks",
        "codemagic_list_builds",
        "codemagic_trigger_build",
        "upstox_profile",
        "upstox_holdings",
        "asrax_product_catalog",
        "zoho_cliq_post_message",
        "linkedin_profile",
        "meta_insights",
        "youtube_analytics",
        "stitch_screens",
        "gemini_media_generate",
        "asrax_corp_docs",
        "openproject_list_projects",
        "vault_list_secrets",
        "vault_read_secret",
        "vault_write_secret",
    }
    assert expected <= set(tools.keys())


def test_domain_tools_per_env_rbac():
    tools = _all_domain_tools()
    live_user = AuthContext(
        subject="live-1",
        org_slug="asrax",
        roles=("am-user",),
        scopes=("mcp:read", "mcp:tools", "mcp:write"),
    )
    eng = AuthContext(
        subject="eng-1",
        org_slug="asrax",
        roles=("team-apps",),
        scopes=("mcp:read", "mcp:tools", "mcp:write"),
    )
    ops = AuthContext(
        subject="ops-1",
        org_slug="asrax",
        roles=("am-ops",),
        scopes=("mcp:read", "mcp:tools", "mcp:write"),
    )

    # Live user denied all internal domain tools in every env
    for name in ("upstox_profile", "novu_list_workflows", "tempo_search_traces"):
        for env in ("dev", "preprod", "prod"):
            assert is_tool_allowed(live_user, tools[name], env=env) is False

    # team-apps can toggle growthbook in dev, denied in prod
    assert is_tool_allowed(eng, tools["growthbook_toggle_feature"], env="dev") is True
    assert is_tool_allowed(eng, tools["growthbook_toggle_feature"], env="prod") is False

    # am-ops can trigger novu in dev/preprod/prod, write vault in dev, but denied vault write in prod & keycloak assign
    assert is_tool_allowed(ops, tools["novu_trigger"], env="prod") is True
    assert is_tool_allowed(ops, tools["vault_write_secret"], env="dev") is True
    assert is_tool_allowed(ops, tools["vault_write_secret"], env="prod") is False
    assert is_tool_allowed(ops, tools["keycloak_assign_roles"], env="dev") is False
