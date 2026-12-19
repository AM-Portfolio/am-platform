"""Regression tests for ArgoCD/MinIO default URLs and Helm Vault mappings."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import yaml

from am_mcp_hub.adapters.ops_infra import build_ops_and_release_tools


@pytest.mark.asyncio
async def test_argocd_and_minio_use_settings_default_url_when_env_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGOCD_URL", raising=False)
    monkeypatch.delenv("MINIO_URL", raising=False)

    tools = {t["name"]: t["handler"] for t in build_ops_and_release_tools()}

    mock_rest = AsyncMock(return_value={"ok": True})
    with patch("am_mcp_hub.adapters.ops_infra.rest_json", mock_rest):
        await tools["argocd_list_apps"]({})
        await tools["minio_list_buckets"]({})

    assert mock_rest.call_count == 2
    argocd_call = mock_rest.call_args_list[0]
    minio_call = mock_rest.call_args_list[1]
    assert argocd_call.kwargs["default_base_url"] == "https://argocd.asrax.in"
    assert minio_call.kwargs["default_base_url"] == "https://minio.asrax.in"


def test_helm_vault_mappings_include_required_urls_and_tokens() -> None:
    mappings_path = Path(__file__).resolve().parents[1] / "helm" / "vault-mappings.yaml"
    data = yaml.safe_load(mappings_path.read_text(encoding="utf-8"))
    mappings = data["vault"]["secretPaths"]["mcp-hub"]["mappings"]

    expected = {
        "ARGOCD_URL",
        "ARGOCD_AUTH_TOKEN",
        "MINIO_URL",
        "MINIO_ACCESS_TOKEN",
        "BYTEBASE_URL",
        "KEYCLOAK_ADMIN_URL",
        "AM_ENGAGE_URL",
        "SUBSCRIPTION_SERVICE_URL",
        "OPENPROJECT_URL",
        "ASRAX_PRODUCT_URL",
        "LITELLM_URL",
        "LITELLM_MASTER_KEY",
        "GOOGLE_WORKSPACE_MCP_URL",
        "GROWTHBOOK_API_URL",
        "NOVU_API_URL",
        "KEYCLOAK_ADMIN_USER",
        "KEYCLOAK_ADMIN_PASSWORD",
    }
    assert expected.issubset(mappings.keys())
