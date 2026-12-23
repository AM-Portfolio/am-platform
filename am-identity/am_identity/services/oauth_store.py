"""Shared storage for AI-tool sign-in, so every identity replica sees the same state."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import secrets
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from cryptography.fernet import Fernet
from fastapi import HTTPException, status
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from am_identity.core.config import get_settings
from am_identity.db import database
from am_identity.db.models import OAuthClient, OAuthGrant, OAuthPending, OAuthToken
from am_identity.services.downstream import KeycloakUnavailable, SessionEnded, TokensUnchecked
from am_identity.services.secret_box import SecretBox

logger = logging.getLogger(__name__)

ACCESS_TTL = 900
REFRESH_TTL = 30 * 24 * 3600
_CLAIM_TTL = 60
_RENEW_WAIT = 15


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    scope: str
    expires_in: int = ACCESS_TTL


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

    # ---- grants and tool tokens -------------------------------------------------

    async def create_grant(
        self,
        *,
        user_id: str,
        client_id: str,
        email: str,
        roles: list[str],
        scope: str,
        audience: str,
        downstream: dict[str, Any],
    ) -> OAuthGrant:
        now = time.time()
        grant = OAuthGrant(
            id=secrets.token_urlsafe(24),
            user_id=user_id,
            client_id=client_id,
            email=email.strip().lower(),
            roles=json.dumps(roles),
            scope=scope,
            audience=audience,
            downstream_refresh="",
            created_at=now,
            last_used_at=now,
        )
        self._keep_downstream(grant, downstream)
        self.session.add(grant)
        await self.session.commit()
        return grant

    def _keep_downstream(self, grant: OAuthGrant, downstream: dict[str, Any]) -> None:
        grant.downstream_refresh = self.box.seal({"token": downstream["refresh_token"]})
        grant.downstream_access = self.box.seal({"token": downstream["access_token"]})
        grant.downstream_expires_at = time.time() + int(downstream.get("expires_in") or 0)

    async def issue_tokens(
        self,
        grant: OAuthGrant,
        *,
        access_ttl: int = ACCESS_TTL,
        include_refresh: bool = True,
    ) -> TokenPair:
        now = time.time()
        access = "amt_" + secrets.token_urlsafe(32)
        rows = [(access, "access", access_ttl)]
        refresh = ""
        if include_refresh:
            refresh = "amr_" + secrets.token_urlsafe(32)
            rows.append((refresh, "refresh", REFRESH_TTL))
        for token, kind, ttl in rows:
            self.session.add(
                OAuthToken(
                    token_hash=self.hash(token), grant_id=grant.id, kind=kind, expires_at=now + ttl
                )
            )
        await self.session.commit()
        return TokenPair(
            access_token=access, refresh_token=refresh, scope=grant.scope, expires_in=access_ttl
        )

    async def create_pat(
        self,
        *,
        user_id: str,
        email: str,
        roles: list[str],
        scope: str,
        audience: str,
        label: str,
        ttl_days: int,
        downstream: dict[str, Any],
    ) -> tuple[dict[str, Any], str]:
        """Mint a long-lived personal amt_* token backed by Keycloak offline_access."""
        now = time.time()
        ttl_seconds = ttl_days * 86400
        expires_at = now + ttl_seconds
        grant_id = secrets.token_urlsafe(24)
        client_id = f"pat:{grant_id}"
        await self.save_client(
            {
                "client_id": client_id,
                "client_name": label,
                "kind": "pat",
                "label": label,
                "expires_at": expires_at,
                "redirect_uris": [],
            }
        )
        grant = OAuthGrant(
            id=grant_id,
            user_id=user_id,
            client_id=client_id,
            email=email.strip().lower(),
            roles=json.dumps(roles),
            scope=scope,
            audience=audience,
            downstream_refresh="",
            created_at=now,
            last_used_at=now,
        )
        self._keep_downstream(grant, downstream)
        self.session.add(grant)
        await self.session.commit()
        pair = await self.issue_tokens(grant, access_ttl=ttl_seconds, include_refresh=False)
        return (
            {
                "token_id": grant.id,
                "label": label,
                "resource": audience,
                "scope": scope,
                "created_at": now,
                "expires_at": expires_at,
                "expires_in": ttl_seconds,
            },
            pair.access_token,
        )

    async def list_pats(self, user_id: str) -> list[dict[str, Any]]:
        """List long-lived personal MCP tokens owned by user_id (never returns plaintext)."""
        result = await self.session.execute(
            select(OAuthGrant)
            .where(OAuthGrant.user_id == user_id, OAuthGrant.client_id.startswith("pat:"))
            .order_by(OAuthGrant.created_at.desc())
        )
        grants = list(result.scalars())
        now = time.time()
        out: list[dict[str, Any]] = []
        for g in grants:
            meta = await self.get_client(g.client_id) or {}
            expires_at = float(meta.get("expires_at") or 0.0)
            if g.revoked_at is not None:
                state = "revoked"
            elif expires_at and expires_at <= now:
                state = "expired"
            else:
                state = "active"
            out.append(
                {
                    "token_id": g.id,
                    "label": meta.get("label") or g.client_id,
                    "resource": g.audience,
                    "scope": g.scope,
                    "created_at": g.created_at,
                    "last_used_at": g.last_used_at,
                    "expires_at": expires_at,
                    "revoked_at": g.revoked_at,
                    "status": state,
                }
            )
        await self.session.commit()
        return out

    async def revoke_pat(self, user_id: str, token_id: str) -> str | None:
        """Revoke a personal MCP token if owned by user_id; returns downstream refresh token."""
        result = await self.session.execute(
            select(OAuthGrant).where(
                OAuthGrant.id == token_id,
                OAuthGrant.user_id == user_id,
                OAuthGrant.client_id.startswith("pat:"),
                OAuthGrant.revoked_at.is_(None),
            )
        )
        grant = result.scalar_one_or_none()
        if grant is None:
            await self.session.commit()
            return None
        grant.revoked_at = time.time()
        refresh_tok = self.box.open(grant.downstream_refresh)["token"]
        await self.session.commit()
        return refresh_tok

    async def _token_row(self, token: str, kind: str) -> OAuthToken | None:
        row = await self.session.get(OAuthToken, self.hash(token), populate_existing=True)
        return row if row and row.kind == kind else None

    async def _grant(self, grant_id: str) -> OAuthGrant | None:
        return await self.session.get(OAuthGrant, grant_id, populate_existing=True)

    async def grant_id_for(self, refresh_token: str) -> str | None:
        row = await self._token_row(refresh_token, "refresh")
        await self.session.commit()
        return row.grant_id if row else None

    async def rotate_refresh(
        self,
        refresh_token: str,
        client_id: str,
        renew: Callable[[str], Awaitable[dict[str, Any]]],
    ) -> TokenPair | None:
        """Swap a refresh token for a new pair. None means `invalid_grant`.

        `renew` refreshes the tool's Keycloak session. If it raises anything other than
        SessionEnded, the token stays usable and the error reaches the caller.
        """
        row = await self._token_row(refresh_token, "refresh")
        grant = await self._grant(row.grant_id) if row else None
        if not grant or grant.client_id != client_id or grant.revoked_at:
            await self.session.commit()
            return None
        if row.used_at:  # someone kept a copy of an old token
            await self._end_grant(grant)
            return None
        now = time.time()
        token_hash = row.token_hash
        claim = await self.session.execute(
            update(OAuthToken)
            .where(
                OAuthToken.token_hash == token_hash,
                OAuthToken.used_at.is_(None),
                OAuthToken.expires_at > now,
                or_(OAuthToken.claimed_at.is_(None), OAuthToken.claimed_at < now - _CLAIM_TTL),
            )
            .values(claimed_at=now)
        )
        await self.session.commit()
        if claim.rowcount != 1:
            return None
        try:
            grant = await self.renew_downstream(grant.id, renew)
        except BaseException:
            await self._set_token(token_hash, claimed_at=None)
            raise
        if not grant:
            return None
        grant.last_used_at = time.time()
        await self._set_token(token_hash, used_at=time.time())
        return await self.issue_tokens(grant)

    async def renew_downstream(
        self,
        grant_id: str,
        renew: Callable[[str], Awaitable[dict[str, Any]]],
        *,
        min_remaining: float | None = None,
    ) -> OAuthGrant | None:
        """Refresh the grant's Keycloak session, one request at a time across replicas.

        With `min_remaining`, a token with that many seconds left is kept. Returns None
        when the grant is gone; a session Keycloak has ended revokes it.
        """
        deadline = time.time() + _RENEW_WAIT
        first_seen = None
        while True:
            grant = await self._grant(grant_id)
            await self.session.commit()
            if not grant or grant.revoked_at:
                return None
            if min_remaining is not None and grant.downstream_expires_at - time.time() >= min_remaining:
                return grant
            if first_seen is None:
                first_seen = grant.downstream_refresh
            elif grant.downstream_refresh != first_seen:
                if grant.downstream_expires_at > time.time():
                    return grant  # another request refreshed it while we waited
                first_seen = grant.downstream_refresh  # refreshed but never checked
            now = time.time()
            claim = await self.session.execute(
                update(OAuthGrant)
                .where(
                    OAuthGrant.id == grant_id,
                    OAuthGrant.downstream_refresh == grant.downstream_refresh,
                    or_(OAuthGrant.renewing_at.is_(None), OAuthGrant.renewing_at < now - _CLAIM_TTL),
                )
                .values(renewing_at=now)
                .execution_options(synchronize_session=False)
            )
            await self.session.commit()
            if claim.rowcount == 1:
                break
            if now >= deadline:
                raise KeycloakUnavailable("another refresh did not finish")
            await asyncio.sleep(0.05)

        try:
            downstream = await renew(self.box.open(grant.downstream_refresh)["token"])
        except SessionEnded:
            await self._end_grant(grant)
            return None
        except TokensUnchecked as exc:
            # Keycloak has already replaced the old refresh token. Keep the new one, but
            # hand nothing out until a later refresh can be checked.
            grant = await self._grant(grant_id)
            self._keep_downstream(grant, exc.tokens)
            grant.downstream_expires_at = 0.0
            grant.renewing_at = None
            await self.session.commit()
            raise
        except BaseException:
            grant = await self._grant(grant_id)
            grant.renewing_at = None
            await self.session.commit()
            raise
        grant = await self._grant(grant_id)
        grant.renewing_at = None
        if grant.revoked_at:  # disconnected while we were asking Keycloak
            await self.session.commit()
            return None
        self._keep_downstream(grant, downstream)
        if "roles" in downstream:
            grant.roles = json.dumps(downstream["roles"])
        if downstream.get("email"):
            grant.email = str(downstream["email"]).lower()
        await self.session.commit()
        return grant

    async def _set_token(self, token_hash: str, **values: Any) -> None:
        await self.session.execute(
            update(OAuthToken).where(OAuthToken.token_hash == token_hash).values(**values)
        )
        await self.session.commit()

    async def _end_grant(self, grant: OAuthGrant) -> None:
        grant.revoked_at = time.time()
        await self.session.commit()

    async def find_grant_by_access(self, token: str) -> OAuthGrant | None:
        row = await self._token_row(token, "access")
        grant = None
        if row and row.expires_at > time.time():
            grant = await self._grant(row.grant_id)
        if grant and grant.revoked_at:
            grant = None
        if grant:
            grant.last_used_at = time.time()
        await self.session.commit()
        return grant

    async def list_client_ids(self, user_id: str) -> list[str]:
        result = await self.session.execute(
            select(OAuthGrant.client_id)
            .where(OAuthGrant.user_id == user_id, OAuthGrant.revoked_at.is_(None))
            .distinct()
        )
        ids = list(result.scalars())
        await self.session.commit()
        return ids

    async def revoke(
        self, *, user_id: str | None = None, email: str | None = None, client_id: str | None = None
    ) -> list[str]:
        """End a user's grants. Returns their Keycloak refresh tokens so they can be ended too."""
        if not (user_id or email):
            raise ValueError("revoke needs a user")
        conditions = [OAuthGrant.revoked_at.is_(None)]
        if user_id:
            conditions.append(OAuthGrant.user_id == user_id)
        if email:
            conditions.append(func.lower(OAuthGrant.email) == email.strip().lower())
        if client_id:
            conditions.append(OAuthGrant.client_id == client_id)
        result = await self.session.execute(select(OAuthGrant).where(*conditions))
        tokens = []
        for grant in result.scalars():
            grant.revoked_at = time.time()
            tokens.append(self.box.open(grant.downstream_refresh)["token"])
        await self.session.commit()
        return tokens


@lru_cache(maxsize=1)
def local_secrets() -> tuple[str, str]:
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
        local_key, local_pepper = local_secrets()
        key, pepper = key or local_key, pepper or local_pepper
    try:
        box = SecretBox(key)
        factory = await database.get_session_factory()
    except Exception as exc:  # noqa: BLE001 - answer 503, do not leak details
        raise _unavailable(type(exc).__name__) from exc
    async with factory() as session:
        yield OAuthStore(session, box, pepper)
