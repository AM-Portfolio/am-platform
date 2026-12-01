from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from am_platform_common import BadRequestError, ConflictError, ForbiddenError, NotFoundError

from am_user_platform.modules.support.email import (
    notify_ticket_closed,
    notify_ticket_created,
)
from am_user_platform.modules.support.models.db import (
    SupportCommentAuthorType,
    SupportIssue,
    SupportIssueComment,
    SupportIssueStatus,
)
from am_user_platform.modules.support.schemas.issue import (
    SupportCommentCreate,
    SupportCommentResponse,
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

    def _to_response(
        self, row: SupportIssue, *, comment_count: int | None = None
    ) -> SupportIssueResponse:
        data = SupportIssueResponse.model_validate(row)
        if comment_count is not None:
            data = data.model_copy(update={"comment_count": comment_count})
        return data

    async def _comment_count(self, issue_id: uuid.UUID) -> int:
        total = await self.session.scalar(
            select(func.count())
            .select_from(SupportIssueComment)
            .where(SupportIssueComment.issue_id == issue_id)
        )
        return int(total or 0)

    async def _next_ticket_number(self) -> int:
        current = await self.session.scalar(
            select(func.coalesce(func.max(SupportIssue.ticket_number), 0))
        )
        return int(current or 0) + 1

    async def create(
        self, user_id: str, email: str, payload: SupportIssueCreate
    ) -> SupportIssueResponse:
        row = SupportIssue(
            ticket_number=await self._next_ticket_number(),
            user_id=user_id,
            email=email or "",
            title=payload.title.strip(),
            description=payload.description or "",
            category=payload.category,
            platform=payload.platform,
            module=payload.module or "other",
            title_preset_id=payload.title_preset_id,
            attachment_urls=list(payload.attachment_urls or []),
            status=SupportIssueStatus.open,
        )
        self.session.add(row)
        await self.session.flush()
        await self.session.refresh(row)
        resp = self._to_response(row, comment_count=0)
        await post_support_webhook(
            "create",
            {
                "issue_id": str(resp.id),
                "ticket_code": resp.ticket_code,
                "ticket_number": resp.ticket_number,
                "user_id": resp.user_id,
                "email": resp.email,
                "title": resp.title,
                "description": resp.description,
                "category": resp.category,
                "platform": resp.platform,
                "module": resp.module,
                "title_preset_id": resp.title_preset_id or "",
                "attachment_urls": resp.attachment_urls,
                "status": resp.status,
                "page_url": payload.page_url or "",
                "app_version": payload.app_version or "",
                "created_at": resp.created_at.isoformat(),
            },
        )
        notify_ticket_created(
            resp,
            page_url=payload.page_url or "",
            app_version=payload.app_version or "",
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
        rows = list(result.scalars().all())
        items: list[SupportIssueResponse] = []
        for row in rows:
            count = await self._comment_count(row.id)
            items.append(self._to_response(row, comment_count=count))
        return SupportIssueListResponse(items=items, total=int(total or 0))

    async def get_mine(self, user_id: str, issue_id: uuid.UUID) -> SupportIssueResponse:
        row = await self._get_owned(user_id, issue_id)
        return self._to_response(row, comment_count=await self._comment_count(row.id))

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
        if payload.module is not None:
            row.module = payload.module
        if payload.attachment_urls is not None:
            row.attachment_urls = list(payload.attachment_urls)
        row.updated_at = _utcnow()
        await self.session.flush()
        await self.session.refresh(row)
        resp = self._to_response(
            row, comment_count=await self._comment_count(row.id)
        )
        await post_support_webhook(
            "update",
            {
                "issue_id": str(resp.id),
                "ticket_code": resp.ticket_code,
                "ticket_number": resp.ticket_number,
                "user_id": resp.user_id,
                "email": resp.email,
                "title": resp.title,
                "description": resp.description,
                "category": resp.category,
                "platform": resp.platform,
                "module": resp.module,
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
        resp = self._to_response(
            row, comment_count=await self._comment_count(row.id)
        )
        await post_support_webhook(
            "cancel",
            {
                "issue_id": str(resp.id),
                "ticket_code": resp.ticket_code,
                "user_id": resp.user_id,
                "status": resp.status,
                "updated_at": resp.updated_at.isoformat(),
            },
        )
        return resp

    async def apply_status_callback(
        self,
        issue_id: uuid.UUID,
        status_value: str,
        *,
        note: str | None = None,
        closed_by_name: str | None = None,
        closed_by_email: str | None = None,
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
        previous = row.status
        row.status = new_status
        row.updated_at = _utcnow()
        if closed_by_name is not None:
            row.closed_by_name = closed_by_name.strip() or None
        if closed_by_email is not None:
            row.closed_by_email = closed_by_email.strip() or None
        if new_status in (SupportIssueStatus.resolved, SupportIssueStatus.closed):
            row.resolved_at = _utcnow()
            if not row.closed_by_name and closed_by_name:
                row.closed_by_name = closed_by_name.strip()
        note_body = (note or "").strip()
        # Ignore poll/onEdit markers — real resolver text only.
        if note_body and note_body.lower() not in {
            "sheet-sync",
            "apps-script-onedit",
        }:
            self.session.add(
                SupportIssueComment(
                    issue_id=row.id,
                    author_type=SupportCommentAuthorType.resolver,
                    author_name=(closed_by_name or "Support").strip() or "Support",
                    author_email=(closed_by_email or None),
                    body=note_body,
                )
            )
        await self.session.flush()
        await self.session.refresh(row)
        resp = self._to_response(
            row, comment_count=await self._comment_count(row.id)
        )
        if (
            previous != SupportIssueStatus.closed
            and new_status == SupportIssueStatus.closed
        ):
            notify_ticket_closed(resp, note=note)
        return resp

    async def add_user_comment(
        self,
        user_id: str,
        issue_id: uuid.UUID,
        payload: SupportCommentCreate,
        *,
        author_name: str = "",
        author_email: str = "",
    ) -> SupportCommentResponse:
        row = await self._get_owned(user_id, issue_id)
        comment = SupportIssueComment(
            issue_id=row.id,
            author_type=SupportCommentAuthorType.user,
            author_user_id=user_id,
            author_name=(author_name or author_email or "You").strip() or "You",
            author_email=author_email or row.email or None,
            body=payload.body.strip(),
        )
        self.session.add(comment)
        row.updated_at = _utcnow()
        await self.session.flush()
        await self.session.refresh(comment)
        return SupportCommentResponse.model_validate(comment)

    async def list_comments(
        self, user_id: str, issue_id: uuid.UUID
    ) -> list[SupportCommentResponse]:
        await self._get_owned(user_id, issue_id)
        result = await self.session.execute(
            select(SupportIssueComment)
            .where(SupportIssueComment.issue_id == issue_id)
            .order_by(SupportIssueComment.created_at.asc())
        )
        return [
            SupportCommentResponse.model_validate(c) for c in result.scalars().all()
        ]

    async def add_resolver_comment(
        self,
        issue_id: uuid.UUID,
        *,
        body: str,
        author_name: str = "Support",
        author_email: str | None = None,
    ) -> SupportCommentResponse:
        row = await self.session.get(SupportIssue, issue_id)
        if row is None:
            raise NotFoundError(
                message="Support issue not found",
                error_code="SUPPORT_NOT_FOUND",
            )
        comment = SupportIssueComment(
            issue_id=row.id,
            author_type=SupportCommentAuthorType.resolver,
            author_name=(author_name or "Support").strip() or "Support",
            author_email=author_email,
            body=body.strip(),
        )
        self.session.add(comment)
        row.updated_at = _utcnow()
        await self.session.flush()
        await self.session.refresh(comment)
        return SupportCommentResponse.model_validate(comment)

    async def _get_owned(self, user_id: str, issue_id: uuid.UUID) -> SupportIssue:
        row = await self.session.get(
            SupportIssue,
            issue_id,
            options=(selectinload(SupportIssue.comments),),
        )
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
