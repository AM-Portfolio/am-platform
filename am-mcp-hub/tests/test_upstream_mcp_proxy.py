import json

import pytest

from am_mcp_hub.adapters.registry import is_tool_allowed
from am_mcp_hub.adapters.upstream_mcp import (
    _TOOLS_CACHE,
    build_upstream_tools,
    infer_required_scope,
    load_upstreams,
)
from am_mcp_hub.services.auth import AuthContext


def test_infer_required_scope():
    assert infer_required_scope("list_channels") == "mcp:read"
    assert infer_required_scope("get_run_status") == "mcp:read"
    assert infer_required_scope("create_draft") == "mcp:create"
    assert infer_required_scope("delete_order") == "mcp:write"
    assert infer_required_scope("api_am_portfolio_post") == "mcp:write"
    assert infer_required_scope("custom_tool") == "mcp:tools"


@pytest.mark.asyncio
async def test_upstream_tools_respect_roles_scopes_and_jwt(monkeypatch):
    _TOOLS_CACHE.clear()
    monkeypatch.setenv(
        "HUB_UPSTREAM_SERVERS",
        json.dumps(
            [
                {
                    "slug": "mkt-agent",
                    "url": "http://mkt/mcp",
                    "prefix": "mkt",
                    "visibility": "subscriber",
                    "required_roles": ["mkt_pro"],
                },
                {
                    "slug": "grafana",
                    "url": "http://grafana/mcp",
                    "prefix": "grafana",
                    "visibility": "internal",
                    "required_roles": ["platform_admin"],
                },
            ]
        ),
    )

    seen_auth_headers: list[str | None] = []

    class _FakeResp:
        def __init__(self, payload):
            self.status_code = 200
            self._payload = payload
            self.text = ""

        def json(self):
            return self._payload

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            seen_auth_headers.append((headers or {}).get("Authorization"))
            method = (json or {}).get("method")
            if method == "tools/list":
                if "mkt" in url:
                    return _FakeResp(
                        {
                            "result": {
                                "tools": [
                                    {"name": "list_channels", "description": "Read"},
                                    {"name": "create_campaign", "description": "Create"},
                                    {"name": "delete_campaign", "description": "Delete"},
                                ]
                            }
                        }
                    )
                return _FakeResp(
                    {"result": {"tools": [{"name": "query_logs", "description": "Logs"}]}}
                )
            return _FakeResp({"result": {"ok": True}})

    monkeypatch.setattr("am_mcp_hub.adapters.upstream_mcp.httpx.AsyncClient", _FakeClient)

    assert len(load_upstreams()) == 2
    tools = await build_upstream_tools(user_token="user-jwt-abc")
    by_name = {t["name"]: t for t in tools}

    assert set(by_name) == {
        "mkt_list_channels",
        "mkt_create_campaign",
        "mkt_delete_campaign",
        "grafana_query_logs",
    }

    mkt_read_only = AuthContext(
        subject="u1",
        org_slug="asrax",
        roles=("mkt_pro",),
        scopes=("mcp:read",),
    )
    assert is_tool_allowed(mkt_read_only, by_name["mkt_list_channels"]) is True
    assert is_tool_allowed(mkt_read_only, by_name["mkt_create_campaign"]) is False
    assert is_tool_allowed(mkt_read_only, by_name["mkt_delete_campaign"]) is False
    assert is_tool_allowed(mkt_read_only, by_name["grafana_query_logs"]) is False

    res = await by_name["mkt_list_channels"]["handler"]({})
    assert res["ok"] is True
    assert all(h == "Bearer user-jwt-abc" for h in seen_auth_headers)


@pytest.mark.asyncio
async def test_upstream_cache_isolated_by_token_and_bearer_env(monkeypatch):
    _TOOLS_CACHE.clear()
    monkeypatch.setenv("POSTIZ_API_KEY", "pk_secret_123")
    monkeypatch.setenv(
        "HUB_UPSTREAM_SERVERS",
        json.dumps(
            [
                {
                    "slug": "am-mcp-server",
                    "url": "http://core/mcp",
                    "prefix": "core",
                    "visibility": "internal",
                    "required_roles": ["platform_admin"],
                    "auth_mode": "forward_user_jwt",
                },
                {
                    "slug": "postiz",
                    "url": "http://postiz/mcp",
                    "prefix": "postiz",
                    "visibility": "subscriber",
                    "required_roles": ["mkt_pro"],
                    "auth_mode": "bearer_env",
                    "auth_env": "POSTIZ_API_KEY",
                },
            ]
        ),
    )

    seen_auth: dict[str, list[str | None]] = {"core": [], "postiz": []}

    class _FakeResp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload
            self.headers = {}
            self.text = ""

        def json(self):
            return self._payload

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            auth = (headers or {}).get("Authorization")
            if "core" in url:
                seen_auth["core"].append(auth)
                if auth != "Bearer valid-jwt":
                    return _FakeResp(401, {"error": "unauthorized"})
                return _FakeResp(200, {"result": {"tools": [{"name": "list_orders", "description": "Orders"}]}})
            seen_auth["postiz"].append(auth)
            if auth != "Bearer pk_secret_123":
                return _FakeResp(401, {"error": "missing key"})
            return _FakeResp(200, {"result": {"tools": [{"name": "list_posts", "description": "Posts"}]}})

    monkeypatch.setattr("am_mcp_hub.adapters.upstream_mcp.httpx.AsyncClient", _FakeClient)

    # First call without user JWT gets 401 on core, 200 on postiz
    t1 = await build_upstream_tools(user_token=None)
    assert [t["name"] for t in t1] == ["postiz_list_posts"]

    # Second call with valid JWT must NOT be blocked by cached empty core result
    t2 = await build_upstream_tools(user_token="valid-jwt")
    assert {t["name"] for t in t2} == {"core_list_orders", "postiz_list_posts"}
    assert seen_auth["postiz"] == ["Bearer pk_secret_123"]
    assert seen_auth["core"] == [None, "Bearer valid-jwt"]


@pytest.mark.asyncio
async def test_upstream_sse_transport(monkeypatch):
    _TOOLS_CACHE.clear()
    monkeypatch.setenv(
        "HUB_UPSTREAM_SERVERS",
        json.dumps(
            [
                {
                    "slug": "am-mcp-server",
                    "url": "http://core:8080/sse",
                    "prefix": "core",
                    "visibility": "internal",
                    "required_roles": ["platform_admin"],
                    "auth_mode": "forward_user_jwt",
                }
            ]
        ),
    )

    posted: list[tuple[str, dict]] = []

    class _FakeStreamResp:
        def __init__(self):
            self.status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_lines(self):
            yield "event: endpoint"
            yield "data: /mcp/message?sessionId=s1"
            yield ""
            yield "event: message"
            yield 'data: {"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2024-11-05"}}'
            yield ""
            yield "event: message"
            yield 'data: {"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"list_domains","description":"Domains"}]}}'
            yield ""

    class _FakePostResp:
        def __init__(self):
            self.status_code = 202
            self.text = ""
            self.headers = {}

    class _FakeSseClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, headers=None):
            assert method == "GET"
            assert url == "http://core:8080/sse"
            assert (headers or {}).get("Authorization") == "Bearer jwt-sse"
            return _FakeStreamResp()

        async def post(self, url, headers=None, json=None):
            posted.append((url, json))
            return _FakePostResp()

    monkeypatch.setattr("am_mcp_hub.adapters.upstream_mcp.httpx.AsyncClient", _FakeSseClient)

    tools = await build_upstream_tools(user_token="jwt-sse")
    assert [t["name"] for t in tools] == ["core_list_domains"]
    assert posted[0][0] == "http://core:8080/mcp/message?sessionId=s1"
    assert [p[1]["method"] for p in posted] == ["initialize", "notifications/initialized", "tools/list"]
