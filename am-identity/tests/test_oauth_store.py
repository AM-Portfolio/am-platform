from __future__ import annotations

import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from fastapi import HTTPException
from sqlalchemy import text

from am_identity.core.config import get_settings
from am_identity.db import database
from am_identity.db.models import Base
from am_identity.services.oauth_store import OAuthStore, get_oauth_store
from am_identity.services.secret_box import SecretBox

KEY = Fernet.generate_key().decode()
pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def two_stores(tmp_path):
    """Two engines on one file stand in for two replicas."""
    url = f"sqlite+aiosqlite:///{(tmp_path / 'oauth.db').as_posix()}"
    engines = [database.make_engine(url) for _ in range(2)]
    await database.create_schema(engines[0])
    sessions = [database.make_session_factory(e)() for e in engines]
    yield tuple(OAuthStore(s, SecretBox(KEY), "pepper") for s in sessions)
    for session, engine in zip(sessions, engines):
        await session.close()
        await engine.dispose()


async def raw_rows(store) -> str:
    rows = await store.session.execute(text("SELECT * FROM oauth_pending"))
    return repr(rows.fetchall())


async def test_pending_item_is_visible_to_a_second_replica_and_usable_once(two_stores):
    a, b = two_stores
    key = await a.put_pending("code", {"client_id": "c1"}, ttl=300)
    assert await b.take_pending("code", key) == {"client_id": "c1"}
    assert await a.take_pending("code", key) is None


async def test_peek_leaves_the_item_in_place(two_stores):
    a, b = two_stores
    key = await a.put_pending("consent", {"x": 1}, ttl=60)
    assert await a.peek_pending("consent", key) == {"x": 1}
    assert await b.peek_pending("consent", key) == {"x": 1}


async def test_expired_item_is_not_returned(two_stores):
    a, _ = two_stores
    key = await a.put_pending("code", {"x": 1}, ttl=-1)
    assert await a.peek_pending("code", key) is None
    assert await a.take_pending("code", key) is None


async def test_item_of_one_kind_is_not_returned_as_another(two_stores):
    a, _ = two_stores
    key = await a.put_pending("consent", {"x": 1}, ttl=60)
    assert await a.take_pending("code", key) is None


async def test_neither_key_nor_payload_is_stored_in_clear(two_stores):
    a, _ = two_stores
    key = await a.put_pending("handoff", {"access_token": "secret-value"}, ttl=60)
    stored = await raw_rows(a)
    assert key not in stored and "secret-value" not in stored


async def test_client_is_visible_to_a_second_replica(two_stores):
    a, b = two_stores
    record = {"client_id": "mcp_1", "client_name": "Cursor", "redirect_uris": ["http://127.0.0.1/cb"]}
    await a.save_client(record)
    assert await b.get_client("mcp_1") == record
    assert await b.get_client("missing") is None


async def test_saving_a_client_again_replaces_it(two_stores):
    a, b = two_stores
    await a.save_client({"client_id": "https://app.example/meta", "client_name": "Old"})
    await a.save_client({"client_id": "https://app.example/meta", "client_name": "New"})
    assert (await b.get_client("https://app.example/meta"))["client_name"] == "New"


async def test_every_table_lives_in_its_own_schema():
    tables = Base.metadata.sorted_tables
    assert {t.name for t in tables} == {"oauth_clients", "oauth_pending", "oauth_grants", "oauth_tokens"}
    assert {t.schema for t in tables} == {"identity_mcp"}


@pytest.fixture
def settings_env(monkeypatch):
    def apply(**values):
        for name in ("IDENTITY_DATABASE_URL", "MCP_TOKEN_ENCRYPTION_KEY", "MCP_TOKEN_PEPPER"):
            monkeypatch.delenv(name, raising=False)
        for name, value in values.items():
            monkeypatch.setenv(name, value)
        get_settings.cache_clear()
        database.reset()

    yield apply
    get_settings.cache_clear()
    database.reset()


@pytest.mark.parametrize("app_env", ["preprod", "production"])
async def test_missing_settings_refuse_oauth_with_503(settings_env, app_env, monkeypatch):
    settings_env(APP_ENV=app_env)
    with pytest.raises(HTTPException) as error:
        await anext(get_oauth_store())
    assert error.value.status_code == 503


async def test_missing_settings_still_work_in_dev(settings_env):
    settings_env(APP_ENV="dev")
    async for store in get_oauth_store():
        key = await store.put_pending("code", {"x": 1}, ttl=60)
        assert await store.take_pending("code", key) == {"x": 1}


async def test_unreachable_database_does_not_stop_startup(settings_env):
    settings_env(APP_ENV="preprod", MCP_TOKEN_ENCRYPTION_KEY=KEY, MCP_TOKEN_PEPPER="p",
                 IDENTITY_DATABASE_URL="postgresql+asyncpg://u:p@127.0.0.1:1/platform")
    await database.init_db()
