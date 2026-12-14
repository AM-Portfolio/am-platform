"""Ends AI-tool access when the user's account says so."""

from __future__ import annotations

import logging

from fastapi import Depends

from am_identity.db import database
from am_identity.services.downstream import DownstreamKeycloak, get_downstream_keycloak
from am_identity.services.oauth_store import get_oauth_store

logger = logging.getLogger(__name__)


class ToolAccess:
    def __init__(self, keycloak: DownstreamKeycloak) -> None:
        self._keycloak = keycloak

    async def end(self, *, user_id: str | None = None, email: str | None = None) -> None:
        """Disconnect every tool. Never raises: the account action has already happened."""
        if database.missing_settings() or not (user_id or email):
            return
        try:
            async for store in get_oauth_store():
                for refresh_token in await store.revoke(user_id=user_id, email=email):
                    await self._keycloak.revoke(refresh_token)
        except Exception as exc:  # noqa: BLE001
            logger.error("AI tools NOT disconnected after an account change: %s", type(exc).__name__)


def get_tool_access(
    keycloak: DownstreamKeycloak = Depends(get_downstream_keycloak),
) -> ToolAccess:
    return ToolAccess(keycloak)
