"""Regression test for Vault adapter sending X-Vault-Token instead of raw Authorization."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from am_mcp_hub.adapters.vault_tools import build_vault_tools


@pytest.mark.asyncio
async def test_vault_tools_send_x_vault_token_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VAULT_ADDR", "https://vault.asrax.in")
    monkeypatch.setenv("VAULT_TOKEN", "dummy-vault-token")

    tools = {t["name"]: t["handler"] for t in build_vault_tools()}

    mock_resp = MagicMock()
    mock_resp.is_success = True
    mock_resp.status_code = 200
    mock_resp.headers = {"content-type": "application/json"}
    mock_resp.json.return_value = {"data": {"keys": ["am-mcp-hub"]}}

    mock_client = AsyncMock()
    mock_client.request = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with patch("am_mcp_hub.adapters._http_bridge.httpx.AsyncClient", return_value=mock_client):
        res = await tools["vault_list_mounts"]({})

    assert res["ok"] is True
    sent_headers = mock_client.request.call_args.kwargs["headers"]
    assert sent_headers["X-Vault-Token"] == "dummy-vault-token"
    assert "Authorization" not in sent_headers
