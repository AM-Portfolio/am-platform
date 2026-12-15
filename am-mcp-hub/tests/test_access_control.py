"""An ordinary signed-in account must not reach internal tools or console routes."""

from __future__ import annotations

import re

import pytest
from httpx import ASGITransport, AsyncClient

from am_mcp_hub.core import database as dbmod
from am_mcp_hub.core.config import get_settings
from am_mcp_hub.main import app
from am_mcp_hub.services.auth import AuthContext, require_auth, require_mcp_auth

# Routes under /api/v1 that any signed-in account may call. The IDE routes filter by role.
OPEN_ROUTES = {
    "/api/v1/me",
    "/api/v1/ui-config",
    "/api/v1/ide/bootstrap",
    "/api/v1/ide/tools/execute",
}


def _ctx(*roles: str) -> AuthContext:
    return AuthContext(
        subject="someone",
        org_slug="asrax",
        roles=roles,
        scopes=("mcp:read", "mcp:tools"),
    )


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    # Keep the developer's real home credentials out of the test process.
    for name in ("HOME", "USERPROFILE", "LAPTOP_ASRAX_DIR", "LAPTOP_AM_DIR", "LOCAL_CREDS_DIR"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{(tmp_path / 'hub.db').as_posix()}")
    monkeypatch.setenv("HUB_DEV_BYPASS_AUTH", "0")
    monkeypatch.setenv("HUB_UPSTREAM_SERVERS", "[]")
    get_settings.cache_clear()
    dbmod._engine = None
    dbmod._session_factory = None
    yield
    app.dependency_overrides.clear()
    get_settings.cache_clear()
    dbmod._engine = None
    dbmod._session_factory = None


async def _client(*roles: str) -> AsyncClient:
    await dbmod.init_db()
    if roles:
        app.dependency_overrides[require_auth] = lambda: _ctx(*roles)
        app.dependency_overrides[require_mcp_auth] = lambda: _ctx(*roles)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _rpc(method: str, **params):
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}


@pytest.mark.asyncio
async def test_ordinary_user_is_refused_on_every_console_route():
    reachable = []
    async with await _client("viewer") as client:
        paths = {p: ops for p, ops in app.openapi()["paths"].items() if p.startswith("/api/v1")}
        assert len(paths) > 40  # guards against the sweep silently checking nothing
        for path, operations in paths.items():
            if path in OPEN_ROUTES:
                continue
            url = re.sub(r"\{[^}]+\}", "x", path)
            for method in operations:
                response = await client.request(method.upper(), url, json={})
                if response.status_code != 403:
                    reachable.append(f"{method.upper()} {path} -> {response.status_code}")
    assert reachable == []


@pytest.mark.asyncio
async def test_platform_admin_keeps_console_access():
    async with await _client("platform_admin") as client:
        for url in ("/api/v1/integrations", "/api/v1/local-creds/status", "/api/v1/asrax/skills"):
            assert (await client.get(url)).status_code == 200, url


@pytest.mark.asyncio
async def test_env_writer_keeps_env_access_only():
    async with await _client("env_writer:dev", "viewer") as client:
        # 404 here only means this test machine has no catalog folder.
        assert (await client.get("/api/v1/asrax/mcp-env-access")).status_code != 403
        assert (await client.get("/api/v1/local-creds/status")).status_code == 403


@pytest.mark.asyncio
async def test_ordinary_user_sees_reads_but_not_write_tools():
    write_hidden = {"task_claim", "task_complete", "list_rules", "list_mcp_launchers"}
    async with await _client("viewer") as client:
        listed = (await client.post("/mcp", json=_rpc("tools/list"))).json()
        names = {t["name"] for t in listed["result"]["tools"]}
        assert "list_skills" in names
        assert write_hidden.isdisjoint(names)

        rest = (await client.get("/mcp/tools")).json()
        rest_names = {t["name"] for t in rest["tools"]}
        assert write_hidden.isdisjoint(rest_names)

        for name in ("skill_detail", "catalog_overview"):
            got = await client.post(
                "/mcp", json=_rpc("prompts/get", name=name, arguments={"name": "am-mcp"})
            )
            assert got.json()["error"]["code"] == -32003, name


@pytest.mark.asyncio
async def test_ordinary_user_cannot_use_ide_routes_to_get_around_roles():
    async with await _client("viewer") as client:
        run = await client.post(
            "/api/v1/ide/tools/execute",
            json={"name": "task_claim", "arguments": {"task_id": "x"}, "approved": True},
        )
        assert run.status_code == 403

        boot = (await client.get("/api/v1/ide/bootstrap")).json()
        boot_names = [t["name"] for t in boot["mcp"]["tools"]]
        assert "task_claim" not in boot_names
        assert boot["agents"] == []
        assert boot["catalog"] == {}


@pytest.mark.asyncio
async def test_platform_admin_can_still_run_ide_tools():
    async with await _client("platform_admin") as client:
        run = await client.post(
            "/api/v1/ide/tools/execute", json={"name": "hub_status", "arguments": {}}
        )
        assert run.status_code == 200
        assert run.json()["ok"] is True


@pytest.mark.asyncio
async def test_google_proxy_requires_sign_in():
    async with await _client() as client:
        assert (await client.post("/google/mcp", json=_rpc("tools/list"))).status_code == 401
        assert (await client.get("/api/v1/google/status")).status_code == 401
