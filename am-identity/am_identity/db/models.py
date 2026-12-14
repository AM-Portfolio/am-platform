"""AI-tool sign-in tables. They live in their own schema of the shared database."""

from __future__ import annotations

from sqlalchemy import Float, ForeignKey, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "identity_mcp"


class Base(DeclarativeBase):
    pass


class OAuthClient(Base):
    __tablename__ = "oauth_clients"
    __table_args__ = {"schema": SCHEMA}

    client_id: Mapped[str] = mapped_column(String(2048), primary_key=True)
    record: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float)


class OAuthPending(Base):
    """Short-lived, single-use items: handoffs, consent sessions, codes."""

    __tablename__ = "oauth_pending"
    __table_args__ = {"schema": SCHEMA}

    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[float] = mapped_column(Float, index=True)


class OAuthGrant(Base):
    __tablename__ = "oauth_grants"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    client_id: Mapped[str] = mapped_column(String(2048))
    email: Mapped[str] = mapped_column(String(320))
    roles: Mapped[str] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(String(512))
    audience: Mapped[str] = mapped_column(String(2048))
    downstream_refresh: Mapped[str] = mapped_column(Text)
    downstream_access: Mapped[str | None] = mapped_column(Text, nullable=True)
    downstream_expires_at: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[float] = mapped_column(Float)
    last_used_at: Mapped[float] = mapped_column(Float)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Set while the Keycloak session is being refreshed, so only one request does it.
    renewing_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class OAuthToken(Base):
    __tablename__ = "oauth_tokens"
    __table_args__ = {"schema": SCHEMA}

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    grant_id: Mapped[str] = mapped_column(ForeignKey(f"{SCHEMA}.oauth_grants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    expires_at: Mapped[float] = mapped_column(Float)
    used_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Set while one refresh is in progress, so a second cannot reach Keycloak.
    claimed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
