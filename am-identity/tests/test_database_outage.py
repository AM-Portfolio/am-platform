"""Web and app login must not wait on an unreachable sign-in database."""

from __future__ import annotations

import pytest

from am_identity.core.config import get_settings
from am_identity.db import database
from am_identity.services import handoff_store


def test_postgres_connections_give_up_quickly():
    engine = database.make_engine("postgresql://u:p@db.invalid:5432/platform")
    assert database.connect_args("postgresql+asyncpg://x") == {"timeout": 3, "command_timeout": 5}
    assert engine.url.drivername == "postgresql+asyncpg"


@pytest.mark.asyncio
async def test_a_failed_database_is_left_alone_for_a_while(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()
    attempts = []

    async def unreachable():
        attempts.append(1)
        raise OSError("database unreachable")

    now = [1000.0]
    monkeypatch.setattr(database, "get_session_factory", unreachable)
    monkeypatch.setattr(handoff_store, "_now", lambda: now[0])
    handoffs = handoff_store.SharedHandoffs()

    code = await handoffs.put({"user": "u"}, ttl=60)
    await handoffs.put({"user": "u"}, ttl=60)
    assert len(attempts) == 1
    assert await handoffs.take(code) == {"user": "u"}
    now[0] += 31
    await handoffs.put({"user": "u"}, ttl=60)
    assert len(attempts) == 2
