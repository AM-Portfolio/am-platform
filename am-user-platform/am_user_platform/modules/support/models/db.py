from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from am_user_platform.core.database import Base

SUPPORT_SCHEMA = "support"


class SupportIssueStatus(str, enum.Enum):
    open = "open"
    in_progress = "in_progress"
    resolved = "resolved"
    closed = "closed"
    cancelled = "cancelled"


class SupportCommentAuthorType(str, enum.Enum):
    user = "user"
    resolver = "resolver"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SupportIssue(Base):
    __tablename__ = "support_issues"
    __table_args__ = (
        Index("ix_support_issues_user_created", "user_id", "created_at"),
        Index("ix_support_issues_ticket_number", "ticket_number", unique=True),
        {"schema": SUPPORT_SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ticket_number: Mapped[int] = mapped_column(Integer, nullable=False)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="bug")
    platform: Mapped[str] = mapped_column(String(32), nullable=False, default="web")
    module: Mapped[str] = mapped_column(String(64), nullable=False, default="other")
    title_preset_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    attachment_urls: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list
    )
    status: Mapped[SupportIssueStatus] = mapped_column(
        Enum(
            SupportIssueStatus,
            name="support_issue_status",
            schema=SUPPORT_SCHEMA,
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=SupportIssueStatus.open,
    )
    closed_by_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    closed_by_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
        nullable=False,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    comments: Mapped[list[SupportIssueComment]] = relationship(
        "SupportIssueComment",
        back_populates="issue",
        cascade="all, delete-orphan",
        order_by="SupportIssueComment.created_at",
    )

    @property
    def ticket_code(self) -> str:
        return f"#TKT-{int(self.ticket_number):04d}"


class SupportIssueComment(Base):
    __tablename__ = "support_issue_comments"
    __table_args__ = (
        Index("ix_support_comments_issue_created", "issue_id", "created_at"),
        {"schema": SUPPORT_SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    issue_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{SUPPORT_SCHEMA}.support_issues.id", ondelete="CASCADE"),
        nullable=False,
    )
    author_type: Mapped[SupportCommentAuthorType] = mapped_column(
        Enum(
            SupportCommentAuthorType,
            name="support_comment_author_type",
            schema=SUPPORT_SCHEMA,
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
    )
    author_user_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    author_name: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    author_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    issue: Mapped[SupportIssue] = relationship("SupportIssue", back_populates="comments")
