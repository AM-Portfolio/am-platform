from __future__ import annotations

import json
import pytest
import httpx

from am_mcp_hub.adapters.upstream_mcp import (
    UpstreamServerConfig,
    _auth_headers,
    build_default_upstreams,
    fetch_upstream_tools,
    _TOOLS_CACHE,
)


def test_dev_upstream_urls():
    by_slug = {u.slug: u for u in build_default_upstreams("dev")}
    assert by_slug["am-dev-agent"].url == "http://am-dev-agent-dev.am-apps-dev.svc.cluster.local:8095/mcp"
    assert by_slug["am-fin-agent"].url == "http://am-fin-agent-dev.am-agents-dev.svc.cluster.local:8101/ai/mcp"
    assert by_slug["am-support-agent"].url == "http://am-support-agent.am-agents-dev.svc.cluster.local:8080/mcp"
    assert by_slug["jarvis-api"].url == "http://jarvis-api.am-apps-dev.svc.cluster.local:8080/mcp"
    assert by_slug["supops"].url == "https://sup.asrax.in/api/mcp"


def test_auth_headers_include_user_agent():
    cfg = UpstreamServerConfig(slug="supops", url="https://sup.asrax.in/api/mcp", prefix="supops")
    hdrs = _auth_headers(cfg, None)
    assert hdrs["User-Agent"] == "am-mcp-hub/1.0"


@pytest.mark.asyncio
async def test_fetch_upstream_tools_initializes_session_when_required(monkeypatch):
    _TOOLS_CACHE.clear()
    seen_methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        method = body.get("method")
        seen_methods.append(method)
        if method == "tools/list" and "Mcp-Session-Id" not in request.headers:
            return httpx.Response(400, json={"error": {"message": "First request must be initialize"}})
        if method == "initialize":
            return httpx.Response(200, headers={"Mcp-Session-Id": "sess-123"}, json={"jsonrpc": "2.0", "id": 0, "result": {}})
        if method == "notifications/initialized":
            return httpx.Response(202, json={})
        if method == "tools/list":
            assert request.headers.get("Mcp-Session-Id") == "sess-123"
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"tools": [{"name": "query", "description": "Query"}]}})
        return httpx.Response(500)

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient

    class PatchedClient(orig_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)
    cfg = UpstreamServerConfig(slug="gitnexus", url="https://gitnexus.asrax.in/api/mcp", prefix="gitnexus")
    tools = await fetch_upstream_tools(cfg)
    assert len(tools) == 1
    assert tools[0]["name"] == "query"
    assert seen_methods == ["tools/list", "initialize", "notifications/initialized", "tools/list"]
