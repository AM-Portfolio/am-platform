"""Database for AI-tool sign-in. Only ever creates its own schema and tables."""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from am_identity.core.config import get_settings
from am_identity.db.models import SCHEMA, Base

logger = logging.getLogger(__name__)

_LOCAL_ENVS = {"dev", "local", "test"}
_factory: async_sessionmaker[AsyncSession] | None = None
_engine: AsyncEngine | None = None
_schema_ready = False


class NotConfigured(RuntimeError):
    pass


def is_local_env() -> bool:
    return get_settings().app_env.lower() in _LOCAL_ENVS


def missing_settings() -> list[str]:
    """Names of settings AI-tool sign-in needs and does not have. None in dev/test."""
    if is_local_env():
        return []
    settings = get_settings()
    values = {
        "IDENTITY_DATABASE_URL": settings.identity_database_url,
        "MCP_TOKEN_ENCRYPTION_KEY": settings.mcp_token_encryption_key,
        "MCP_TOKEN_PEPPER": settings.mcp_token_pepper,
        "MCP_ALLOWED_RESOURCES": settings.mcp_allowed_resources,
        "MCP_CLIENT_SECRET": settings.mcp_client_secret,
    }
    return [name for name, value in values.items() if not value.strip()]


def connect_args(url: str) -> dict:
    """Give up quickly on an unreachable Postgres: login requests may be waiting."""
    return {"timeout": 3, "command_timeout": 5} if url.startswith("postgresql") else {}


def make_engine(url: str) -> AsyncEngine:
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    if not url.startswith("sqlite"):
        return create_async_engine(url, pool_pre_ping=True, connect_args=connect_args(url))
    options = {"poolclass": StaticPool} if url.endswith("://") else {}
    return create_async_engine(url, **options).execution_options(
        schema_translate_map={SCHEMA: None}
    )


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def create_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            await conn.exec_driver_sql(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        await conn.run_sync(Base.metadata.create_all)


async def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _engine, _factory, _schema_ready
    if _factory is None:
        url = get_settings().identity_database_url.strip()
        if not url:
            if not is_local_env():
                raise NotConfigured("IDENTITY_DATABASE_URL")
            url = "sqlite+aiosqlite://"
        _engine = make_engine(url)
        _factory = make_session_factory(_engine)
    if not _schema_ready:
        await create_schema(_engine)
        _schema_ready = True
    return _factory


async def init_db() -> None:
    """Prepare tables at startup. Never stops identity: sign-in retries on first use."""
    missing = missing_settings()
    if missing:
        logger.error("AI-tool sign-in is off; missing settings: %s", ", ".join(missing))
        return
    try:
        await get_session_factory()
    except Exception as exc:  # noqa: BLE001 - login must keep working
        logger.error("AI-tool sign-in database is not ready: %s", type(exc).__name__)


def reset() -> None:
    """Forget the engine (tests)."""
    global _engine, _factory, _schema_ready
    _engine, _factory, _schema_ready = None, None, False
