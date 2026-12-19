"""Tests for scoped MCP initialize instructions."""

from __future__ import annotations

from am_mcp_hub.services.plugin_registry import build_mcp_instructions


def test_build_mcp_instructions_full_hub_lists_domains() -> None:
    text = build_mcp_instructions()
    assert "AM MCP Hub routes tools by domain plugin." in text
    assert "infra:" in text
    assert "observability:" in text
    assert "am-dev-realm" in text


def test_build_mcp_instructions_scoped_plugin() -> None:
    text = build_mcp_instructions("vault")
    assert "plugin 'vault'" in text
    assert "vault_" in text
    assert "mount='apps'" in text
