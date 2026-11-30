from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SupportStatus = Literal[
    "open", "in_progress", "resolved", "closed", "cancelled"
]
SupportCategory = Literal["bug", "feedback", "question", "other"]
SupportPlatform = Literal["web", "ios", "android"]


class SupportIssueCreate(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    description: str = Field(default="", max_length=8000)
    category: SupportCategory = "bug"
    platform: SupportPlatform = "web"
    attachment_urls: list[str] = Field(default_factory=list, max_length=10)
    page_url: str | None = Field(default=None, max_length=1024)
    app_version: str | None = Field(default=None, max_length=64)


class SupportIssueUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=8000)
    category: SupportCategory | None = None
    attachment_urls: list[str] | None = Field(default=None, max_length=10)


class SupportIssueResponse(BaseModel):
    id: uuid.UUID
    user_id: str
    email: str
    title: str
    description: str
    category: str
    platform: str
    attachment_urls: list[str]
    status: SupportStatus
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None = None

    model_config = {"from_attributes": True}


class SupportIssueListResponse(BaseModel):
    items: list[SupportIssueResponse]
    total: int


class SupportStatusCallback(BaseModel):
    issue_id: uuid.UUID
    status: SupportStatus
    note: str | None = None
