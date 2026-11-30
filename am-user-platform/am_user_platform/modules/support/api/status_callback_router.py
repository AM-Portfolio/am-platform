"""Ops status callback — shared secret from n8n Sheet → Postgres."""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, status

from am_platform_common import APIResponse

from am_user_platform.core.config import get_settings
from am_user_platform.deps import get_support_issue_service
from am_user_platform.modules.support.schemas.issue import (
    SupportIssueResponse,
    SupportStatusCallback,
)
from am_user_platform.modules.support.services.issue_service import SupportIssueService

# Same public ingress prefix as user APIs (`/v1/user-platform`); auth is shared secret.
router = APIRouter(prefix="/v1/user-platform/support", tags=["support-internal"])


def _require_callback_secret(
    x_support_callback_secret: str | None = Header(default=None),
) -> None:
    expected = (get_settings().support_status_callback_secret or "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SUPPORT_STATUS_CALLBACK_SECRET not configured",
        )
    provided = (x_support_callback_secret or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid support callback secret",
        )


@router.post(
    "/status-callback",
    response_model=APIResponse[SupportIssueResponse],
)
async def status_callback(
    payload: SupportStatusCallback,
    _: None = Depends(_require_callback_secret),
    service: SupportIssueService = Depends(get_support_issue_service),
):
    data = await service.apply_status_callback(payload.issue_id, payload.status)
    return APIResponse(data=data)
