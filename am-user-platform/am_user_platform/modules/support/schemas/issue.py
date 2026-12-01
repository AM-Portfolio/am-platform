from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, computed_field

SupportStatus = Literal[
    "open", "in_progress", "resolved", "closed", "cancelled"
]
SupportCategory = Literal["bug", "feedback", "question", "other"]
SupportPlatform = Literal["web", "ios", "android"]
SupportModule = Literal[
    "dashboard",
    "portfolio",
    "trade",
    "market",
    "news",
    "ai_chat",
    "account",
    "admin",
    "other",
]
SupportCommentAuthor = Literal["user", "resolver"]


class SupportIssueCreate(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    description: str = Field(default="", max_length=8000)
    category: SupportCategory = "bug"
    platform: SupportPlatform = "web"
    module: SupportModule = "other"
    title_preset_id: str | None = Field(default=None, max_length=128)
    attachment_urls: list[str] = Field(default_factory=list, max_length=10)
    page_url: str | None = Field(default=None, max_length=1024)
    app_version: str | None = Field(default=None, max_length=64)


class SupportIssueUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=8000)
    category: SupportCategory | None = None
    module: SupportModule | None = None
    attachment_urls: list[str] | None = Field(default=None, max_length=10)


class SupportCommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=8000)


class SupportCommentResponse(BaseModel):
    id: uuid.UUID
    issue_id: uuid.UUID
    author_type: SupportCommentAuthor
    author_user_id: str | None = None
    author_name: str
    author_email: str | None = None
    body: str
    created_at: datetime

    model_config = {"from_attributes": True}


class SupportIssueResponse(BaseModel):
    id: uuid.UUID
    ticket_number: int
    user_id: str
    email: str
    title: str
    description: str
    category: str
    platform: str
    module: str = "other"
    title_preset_id: str | None = None
    attachment_urls: list[str]
    status: SupportStatus
    closed_by_name: str | None = None
    closed_by_email: str | None = None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None = None
    comment_count: int = 0

    model_config = {"from_attributes": True}

    @computed_field  # type: ignore[prop-decorator]
    @property
    def ticket_code(self) -> str:
        return f"#TKT-{int(self.ticket_number):04d}"


class SupportIssueListResponse(BaseModel):
    items: list[SupportIssueResponse]
    total: int


class SupportStatusCallback(BaseModel):
    issue_id: uuid.UUID
    status: SupportStatus
    note: str | None = None
    closed_by_name: str | None = Field(default=None, max_length=256)
    closed_by_email: str | None = Field(default=None, max_length=320)


class SupportCommentCallback(BaseModel):
    issue_id: uuid.UUID
    body: str = Field(min_length=1, max_length=8000)
    author_name: str = Field(default="Support", max_length=256)
    author_email: str | None = Field(default=None, max_length=320)
