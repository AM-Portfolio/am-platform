from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from am_platform_common import BadRequestError, ConflictError, ForbiddenError, NotFoundError

from am_user_platform.modules.support.models.db import SupportIssue, SupportIssueStatus
from am_user_platform.modules.support.schemas.issue import (
    SupportIssueCreate,
    SupportIssueListResponse,
    SupportIssueResponse,
    SupportIssueUpdate,
)
from am_user_platform.modules.support.services.webhook import post_support_webhook

_EDITABLE = {SupportIssueStatus.open, SupportIssueStatus.in_progress}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SupportIssueService:
    def __init__(self, session: AsyncSession):
        self.session = session

    def _to_response(self, row: SupportIssue) -> SupportIssueResponse:
        return SupportIssueResponse.model_validate(row)

    async def create(
        self, user_id: str, email: str, payload: SupportIssueCreate
    ) -> SupportIssueResponse:
        row = SupportIssue(
            user_id=user_id,
            email=email or "",
            title=payload.title.strip(),
            description=payload.description or "",
            category=payload.category,
            platform=payload.platform,
            attachment_urls=list(payload.attachment_urls or []),
            status=SupportIssueStatus.open,
        )
        self.session.add(row)
        await self.session.flush()
        await self.session.refresh(row)
        resp = self._to_response(row)
        await post_support_webhook(
            "create",
            {
                "issue_id": str(resp.id),
                "user_id": resp.user_id,
                "email": resp.email,
                "title": resp.title,
                "description": resp.description,
                "category": resp.category,
                "platform": resp.platform,
                "attachment_urls": resp.attachment_urls,
                "status": resp.status,
                "page_url": payload.page_url or "",
                "app_version": payload.app_version or "",
                "created_at": resp.created_at.isoformat(),
            },
        )
        return resp

    async def list_mine(
        self, user_id: str, *, limit: int = 50, offset: int = 0
    ) -> SupportIssueListResponse:
        total = await self.session.scalar(
            select(func.count())
            .select_from(SupportIssue)
            .where(SupportIssue.user_id == user_id)
        )
        result = await self.session.execute(
            select(SupportIssue)
            .where(SupportIssue.user_id == user_id)
            .order_by(SupportIssue.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        items = [self._to_response(r) for r in result.scalars().all()]
        return SupportIssueListResponse(items=items, total=int(total or 0))

    async def get_mine(self, user_id: str, issue_id: uuid.UUID) -> SupportIssueResponse:
        row = await self._get_owned(user_id, issue_id)
        return self._to_response(row)

    async def update_mine(
        self, user_id: str, issue_id: uuid.UUID, payload: SupportIssueUpdate
    ) -> SupportIssueResponse:
        row = await self._get_owned(user_id, issue_id)
        if row.status not in _EDITABLE:
            raise ConflictError(
                message=f"Cannot edit ticket in status {row.status.value}",
                error_code="SUPPORT_NOT_EDITABLE",
            )
        if payload.title is not None:
            row.title = payload.title.strip()
        if payload.description is not None:
            row.description = payload.description
        if payload.category is not None:
            row.category = payload.category
        if payload.attachment_urls is not None:
            row.attachment_urls = list(payload.attachment_urls)
        row.updated_at = _utcnow()
        await self.session.flush()
        await self.session.refresh(row)
        resp = self._to_response(row)
        await post_support_webhook(
            "update",
            {
                "issue_id": str(resp.id),
                "user_id": resp.user_id,
                "email": resp.email,
                "title": resp.title,
                "description": resp.description,
                "category": resp.category,
                "platform": resp.platform,
                "attachment_urls": resp.attachment_urls,
                "status": resp.status,
                "updated_at": resp.updated_at.isoformat(),
            },
        )
        return resp

    async def cancel_mine(
        self, user_id: str, issue_id: uuid.UUID
    ) -> SupportIssueResponse:
        row = await self._get_owned(user_id, issue_id)
        if row.status not in _EDITABLE:
            raise ConflictError(
                message=f"Cannot delete ticket in status {row.status.value}",
                error_code="SUPPORT_NOT_CANCELLABLE",
            )
        row.status = SupportIssueStatus.cancelled
        row.updated_at = _utcnow()
        await self.session.flush()
        await self.session.refresh(row)
        resp = self._to_response(row)
        await post_support_webhook(
            "cancel",
            {
                "issue_id": str(resp.id),
                "user_id": resp.user_id,
                "status": resp.status,
                "updated_at": resp.updated_at.isoformat(),
            },
        )
        return resp

    async def apply_status_callback(
        self, issue_id: uuid.UUID, status_value: str
    ) -> SupportIssueResponse:
        try:
            new_status = SupportIssueStatus(status_value)
        except ValueError as exc:
            raise BadRequestError(
                message=f"Invalid status: {status_value}",
                error_code="SUPPORT_INVALID_STATUS",
            ) from exc
        row = await self.session.get(SupportIssue, issue_id)
        if row is None:
            raise NotFoundError(
                message="Support issue not found",
                error_code="SUPPORT_NOT_FOUND",
            )
        row.status = new_status
        row.updated_at = _utcnow()
        if new_status in (SupportIssueStatus.resolved, SupportIssueStatus.closed):
            row.resolved_at = _utcnow()
        await self.session.flush()
        await self.session.refresh(row)
        return self._to_response(row)

    async def _get_owned(self, user_id: str, issue_id: uuid.UUID) -> SupportIssue:
        row = await self.session.get(SupportIssue, issue_id)
        if row is None:
            raise NotFoundError(
                message="Support issue not found",
                error_code="SUPPORT_NOT_FOUND",
            )
        if row.user_id != user_id:
            raise ForbiddenError(
                message="Not your support issue",
                error_code="SUPPORT_FORBIDDEN",
            )
        return row
