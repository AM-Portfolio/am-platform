"""Where one-time app-to-app handoff codes are kept."""

from __future__ import annotations

import logging
import secrets
import time
from typing import Any

from am_identity.core.config import get_settings
from am_identity.db import database
from am_identity.services.oauth_store import OAuthStore, local_secrets
from am_identity.services.secret_box import SecretBox

logger = logging.getLogger(__name__)

_RETRY_AFTER = 30
_now = time.time


class MemoryHandoffs:
    """One process only. Used when the shared database is not available."""

    def __init__(self) -> None:
        self._codes: dict[str, tuple[float, dict[str, Any]]] = {}

    async def put(self, payload: dict[str, Any], ttl: int) -> str:
        now = time.time()
        for code in [c for c, (expires, _) in self._codes.items() if expires <= now]:
            del self._codes[code]
        code = secrets.token_urlsafe(32)
        self._codes[code] = (now + ttl, payload)
        return code

    async def take(self, code: str) -> dict[str, Any] | None:
        expires, payload = self._codes.pop(code, (0.0, None))
        return payload if expires > time.time() else None


class SharedHandoffs:
    """Kept in the sign-in database so any replica can redeem them.

    Login must not depend on that database, so codes fall back to memory when it fails.
    """

    def __init__(self) -> None:
        self._memory = MemoryHandoffs()
        self._retry_at = 0.0

    async def _run(self, operation):
        if database.missing_settings() or _now() < self._retry_at:
            return None
        settings = get_settings()
        key, pepper = settings.mcp_token_encryption_key, settings.mcp_token_pepper
        if not key or not pepper:
            local_key, local_pepper = local_secrets()
            key, pepper = key or local_key, pepper or local_pepper
        try:
            factory = await database.get_session_factory()
            async with factory() as session:
                return await operation(OAuthStore(session, SecretBox(key), pepper))
        except Exception as exc:  # noqa: BLE001 - login keeps working
            logger.error("Shared handoff storage failed: %s", type(exc).__name__)
            self._retry_at = _now() + _RETRY_AFTER
            return None

    async def put(self, payload: dict[str, Any], ttl: int) -> str:
        code = await self._run(lambda store: store.put_pending("handoff", payload, ttl))
        return code or await self._memory.put(payload, ttl)

    async def take(self, code: str) -> dict[str, Any] | None:
        found = await self._memory.take(code)
        return found or await self._run(lambda store: store.take_pending("handoff", code))
