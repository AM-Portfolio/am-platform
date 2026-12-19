from __future__ import annotations

from pathlib import Path
import pytest

from am_platform_security.service_schema import ServiceSpec, clear_services_cache, load_all_services


def test_rejects_http_upstream_default_and_non_finance_am_user():
    with pytest.raises(ValueError, match="https://"):
        ServiceSpec.model_validate(
            {
                "id": "infra",
                "upstreams": [
                    {
                        "slug": "bad",
                        "url_env": "BAD_URL",
                        "default_url": "http://bad.svc.cluster.local/mcp",
                        "prefix": "bad",
                    }
                ],
            }
        )

    with pytest.raises(ValueError, match="am-user"):
        ServiceSpec.model_validate({"id": "platform", "connect_roles": ["am-user", "am-admin"]})

    with pytest.raises(ValueError, match="am-user"):
        ServiceSpec.model_validate(
            {"id": "platform", "tools": [{"name": "x", "description": "x", "roles": ["am-user"]}]}
        )

    with pytest.raises(ValueError, match="auth_env"):
        ServiceSpec.model_validate(
            {
                "id": "infra",
                "upstreams": [
                    {
                        "slug": "supops",
                        "url_env": "SUPOPS_MCP_URL",
                        "default_url": "https://sup.asrax.in/api/mcp",
                        "prefix": "supops",
                        "auth_mode": "bearer_env",
                    }
                ],
            }
        )


def test_missing_dir_returns_empty_and_duplicate_id_rejected(tmp_path: Path):
    clear_services_cache()
    assert dict(load_all_services(str(tmp_path / "missing"))) == {}
    (tmp_path / "a.yaml").write_text("id: dup\n", encoding="utf-8")
    (tmp_path / "b.yaml").write_text("id: dup\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate service id"):
        load_all_services(str(tmp_path))
    clear_services_cache()


def test_rejects_duplicate_tool_names(tmp_path: Path):
    clear_services_cache()
    (tmp_path / "a.yaml").write_text(
        "id: a\ntools:\n  - name: dup_tool\n    description: A\n", encoding="utf-8"
    )
    (tmp_path / "b.yaml").write_text(
        "id: b\ntools:\n  - name: dup_tool\n    description: B\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Duplicate tool"):
        load_all_services(str(tmp_path))
    clear_services_cache()


def test_all_17_production_services_load_and_validate():
    clear_services_cache()
    services = load_all_services()
    expected_ids = {
        "platform", "developer", "infra", "observability", "workflows",
        "notifications", "data", "marketing", "finance", "support",
        "jarvis", "release", "market-data", "product", "corp",
        "billing", "identity", "vault",
    }
    assert set(services.keys()) == expected_ids
    assert any(t.name == "grafana_query_logs" for t in services["observability"].tools)
    assert any(t.name == "tempo_list_tags" for t in services["observability"].tools)
    assert any(t.name == "temporal_start_workflow" and t.mode in ("create", "write") for t in services["workflows"].tools)
    assert any(t.name == "temporal_create_namespace" and t.mode == "create" for t in services["workflows"].tools)
    assert any(t.name == "github_create_pull" and t.mode == "create" for t in services["developer"].tools)
    assert any(t.name == "get_portfolio_summary" for t in services["finance"].tools)
    assert any(t.name == "api_am_portfolio_getAllPortfoliosIntelligence" for t in services["finance"].tools)
    assert len(services["finance"].tools) >= 900
    assert any(u.slug == "am-mcp-server" and u.prefix == "" for u in services["finance"].upstreams)
    assert any(t.name == "kafka_list_topics" for t in services["infra"].tools)
    assert any(t.name == "kafka_create_topic" and t.mode == "create" for t in services["infra"].tools)
    assert any(t.name == "keycloak_list_roles" for t in services["identity"].tools)
    assert any(t.name == "keycloak_remove_roles" and t.mode == "write" for t in services["identity"].tools)
    assert any(t.name == "vault_patch_secret" and t.mode == "write" for t in services["vault"].tools)
    assert any(t.name == "vault_destroy_secret" and tuple(t.roles) == ("am-admin",) and t.mode == "write" for t in services["vault"].tools)
    assert any(u.slug == "supops" for u in services["infra"].upstreams)

