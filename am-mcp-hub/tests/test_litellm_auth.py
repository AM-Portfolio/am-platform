"""Regression test for litellm_list_models falling back to LITELLM_MASTER_KEY."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from am_mcp_hub.adapters.registry import build_tools
from am_mcp_hub.services.catalog import EnabledIntegration


@pytest.mark.asyncio
async def test_litellm_list_models_uses_env_master_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-litellm-test")
    monkeypatch.setenv("LITELLM_URL", "https://litellm.asrax.in")

    enabled = [
        EnabledIntegration(
            slug="litellm",
            display_name="LiteLLM",
            adapter_type="litellm",
            description=None,
            vault_path=None,
            settings={},
            enabled=True,
        )
    ]
    tools = {t["name"]: t["handler"] for t in await build_tools(enabled)}

    mock_resp = MagicMock()
    mock_resp.is_success = True
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"data": [{"id": "gpt-4o"}]}

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with patch("am_mcp_hub.adapters.registry.httpx.AsyncClient", return_value=mock_client):
        res = await tools["litellm_list_models"]({})

    assert res["ok"] is True
    sent_headers = mock_client.get.call_args.kwargs["headers"]
    assert sent_headers["Authorization"] == "Bearer sk-litellm-test"
