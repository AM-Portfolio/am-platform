from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from am_user_platform.core.database import Base

MOBILE_SCHEMA = "mobile"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MobileUpdateLatest(Base):
    """Per platform/channel latest store build + history for last-N min floor."""

    __tablename__ = "mobile_update_latest"
    __table_args__ = (
        UniqueConstraint(
            "platform",
            "channel",
            name="uq_mobile_update_latest_platform_channel",
        ),
        {"schema": MOBILE_SCHEMA},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    latest_version: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    latest_build: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    store_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Newest-first distinct build numbers.
    build_history: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), nullable=False, default=list
    )
    auto_min_supported_build: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
        nullable=False,
    )
