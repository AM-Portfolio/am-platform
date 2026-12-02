from __future__ import annotations

import logging
from typing import Any

import httpx

from am_user_platform.core.config import get_settings

logger = logging.getLogger(__name__)


async def post_support_webhook(event: str, payload: dict[str, Any]) -> None:
    """Fire-and-log n8n webhook for create/update/cancel sheet sync."""
    settings = get_settings()
    url = (settings.support_issues_webhook_url or "").strip()
    if not url:
        logger.info("support_webhook_skipped event=%s (URL empty)", event)
        return
    body = {"event": event, **payload}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(url, json=body)
        if response.status_code >= 400:
            logger.warning(
                "support_webhook_failed event=%s status=%s body=%s",
                event,
                response.status_code,
                response.text[:300],
            )
    except Exception:
        logger.exception("support_webhook_error event=%s", event)
