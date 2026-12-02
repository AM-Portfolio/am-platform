"""User-facing support ticket APIs — JWT via gateway."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status

from am_platform_common import APIResponse
from am_platform_security import AuthContext, require_auth_context

from am_user_platform.deps import get_support_issue_service
from am_user_platform.modules.support.schemas.issue import (
    SupportCommentCreate,
    SupportCommentResponse,
    SupportIssueCreate,
    SupportIssueListResponse,
    SupportIssueResponse,
    SupportIssueUpdate,
)
from am_user_platform.modules.support.services.issue_service import SupportIssueService

UserAuth = require_auth_context()

router = APIRouter(prefix="/v1/user-platform/support", tags=["support"])


def _email_from_context(context: AuthContext) -> str:
    claims = context.claims or {}
    for key in ("email", "preferred_username", "upn"):
        value = claims.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _name_from_context(context: AuthContext) -> str:
    claims = context.claims or {}
    for key in ("name", "preferred_username", "email"):
        value = claims.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "You"


@router.get("/issues", response_model=APIResponse[SupportIssueListResponse])
async def list_my_issues(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    context: AuthContext = Depends(UserAuth),
    service: SupportIssueService = Depends(get_support_issue_service),
):
    data = await service.list_mine(context.subject, limit=limit, offset=offset)
    return APIResponse(data=data)


@router.post(
    "/issues",
    response_model=APIResponse[SupportIssueResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_issue(
    payload: SupportIssueCreate,
    context: AuthContext = Depends(UserAuth),
    service: SupportIssueService = Depends(get_support_issue_service),
):
    data = await service.create(
        context.subject, _email_from_context(context), payload
    )
    return APIResponse(data=data)


@router.get("/issues/{issue_id}", response_model=APIResponse[SupportIssueResponse])
async def get_issue(
    issue_id: uuid.UUID,
    context: AuthContext = Depends(UserAuth),
    service: SupportIssueService = Depends(get_support_issue_service),
):
    data = await service.get_mine(context.subject, issue_id)
    return APIResponse(data=data)


@router.patch("/issues/{issue_id}", response_model=APIResponse[SupportIssueResponse])
async def update_issue(
    issue_id: uuid.UUID,
    payload: SupportIssueUpdate,
    context: AuthContext = Depends(UserAuth),
    service: SupportIssueService = Depends(get_support_issue_service),
):
    data = await service.update_mine(context.subject, issue_id, payload)
    return APIResponse(data=data)


@router.delete("/issues/{issue_id}", response_model=APIResponse[SupportIssueResponse])
async def cancel_issue(
    issue_id: uuid.UUID,
    context: AuthContext = Depends(UserAuth),
    service: SupportIssueService = Depends(get_support_issue_service),
):
    data = await service.cancel_mine(context.subject, issue_id)
    return APIResponse(data=data)


@router.get(
    "/issues/{issue_id}/comments",
    response_model=APIResponse[list[SupportCommentResponse]],
)
async def list_comments(
    issue_id: uuid.UUID,
    context: AuthContext = Depends(UserAuth),
    service: SupportIssueService = Depends(get_support_issue_service),
):
    data = await service.list_comments(context.subject, issue_id)
    return APIResponse(data=data)


@router.post(
    "/issues/{issue_id}/comments",
    response_model=APIResponse[SupportCommentResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_comment(
    issue_id: uuid.UUID,
    payload: SupportCommentCreate,
    context: AuthContext = Depends(UserAuth),
    service: SupportIssueService = Depends(get_support_issue_service),
):
    data = await service.add_user_comment(
        context.subject,
        issue_id,
        payload,
        author_name=_name_from_context(context),
        author_email=_email_from_context(context),
    )
    return APIResponse(data=data)
