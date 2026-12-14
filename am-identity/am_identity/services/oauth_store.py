"""Shared storage for AI-tool sign-in, so every identity replica sees the same state."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
from collections.abc import AsyncGenerator
from functools import lru_cache
from typing import Any

from cryptography.fernet import Fernet
from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from am_identity.core.config import get_settings
from am_identity.db import database
from am_identity.db.models import OAuthClient, OAuthPending
from am_identity.services.secret_box import SecretBox

logger = logging.getLogger(__name__)


class OAuthStore:
    def __init__(self, session: AsyncSession, box: SecretBox, pepper: str) -> None:
        self.session = session
        self.box = box
        self._pepper = pepper.encode()

    def hash(self, value: str) -> str:
        return hmac.new(self._pepper, value.encode(), hashlib.sha256).hexdigest()

    async def save_client(self, record: dict[str, Any]) -> None:
        await self.session.merge(
            OAuthClient(
                client_id=record["client_id"], record=json.dumps(record), created_at=time.time()
            )
        )
        await self.session.commit()

    async def get_client(self, client_id: str) -> dict[str, Any] | None:
        row = await self.session.get(OAuthClient, client_id, populate_existing=True)
        return json.loads(row.record) if row else None

    async def put_pending(self, kind: str, payload: dict[str, Any], ttl: int) -> str:
        key = secrets.token_urlsafe(32)
        now = time.time()
        await self.session.execute(delete(OAuthPending).where(OAuthPending.expires_at <= now - 60))
        self.session.add(
            OAuthPending(
                key_hash=self.hash(key),
                kind=kind,
                payload=self.box.seal(payload),
                expires_at=now + ttl,
            )
        )
        await self.session.commit()
        return key

    def _live(self, kind: str, key: str):
        return (
            OAuthPending.key_hash == self.hash(key),
            OAuthPending.kind == kind,
            OAuthPending.expires_at > time.time(),
        )

    async def peek_pending(self, kind: str, key: str) -> dict[str, Any] | None:
        result = await self.session.execute(
            select(OAuthPending.payload).where(*self._live(kind, key))
        )
        blob = result.scalar_one_or_none()
        await self.session.commit()
        return self.box.open(blob) if blob else None

    async def take_pending(self, kind: str, key: str) -> dict[str, Any] | None:
        """Read and remove in one statement, so only one caller can ever win."""
        result = await self.session.execute(
            delete(OAuthPending).where(*self._live(kind, key)).returning(OAuthPending.payload)
        )
        blob = result.scalar_one_or_none()
        await self.session.commit()
        return self.box.open(blob) if blob else None


@lru_cache(maxsize=1)
def _local_secrets() -> tuple[str, str]:
    """Per-process key and pepper for dev/test, where none are configured."""
    return Fernet.generate_key().decode(), secrets.token_urlsafe(32)


def _unavailable(reason: str) -> HTTPException:
    logger.error("AI-tool sign-in unavailable: %s", reason)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Sign-in for AI tools is temporarily unavailable",
    )


async def get_oauth_store() -> AsyncGenerator[OAuthStore, None]:
    """FastAPI dependency."""
    missing = database.missing_settings()
    if missing:
        raise _unavailable("missing settings: " + ", ".join(missing))
    settings = get_settings()
    key, pepper = settings.mcp_token_encryption_key, settings.mcp_token_pepper
    if not key or not pepper:
        local_key, local_pepper = _local_secrets()
        key, pepper = key or local_key, pepper or local_pepper
    try:
        box = SecretBox(key)
        factory = await database.get_session_factory()
    except Exception as exc:  # noqa: BLE001 - answer 503, do not leak details
        raise _unavailable(type(exc).__name__) from exc
    async with factory() as session:
        yield OAuthStore(session, box, pepper)
