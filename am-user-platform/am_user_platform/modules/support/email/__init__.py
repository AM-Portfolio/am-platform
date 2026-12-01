from __future__ import annotations

import logging
from typing import Any

from am_user_platform.core.config import get_settings
from am_user_platform.modules.support.email.smtp_client import (
    SmtpNotConfiguredError,
    send_support_email,
)
from am_user_platform.modules.support.email.templates import (
    build_ticket_closed_email,
    build_ticket_created_email,
)
from am_user_platform.modules.support.schemas.issue import SupportIssueResponse

logger = logging.getLogger(__name__)


def _smtp_config() -> dict[str, Any]:
    s = get_settings()
    return {
        "host": s.smtp_host,
        "port": s.smtp_port,
        "user": s.smtp_user,
        "password": s.smtp_password,
        "from_addr": s.smtp_from or s.smtp_user,
        "from_display_name": s.smtp_from_display_name,
        "ssl": s.smtp_ssl,
        "starttls": s.smtp_starttls,
    }


def notify_ticket_created(
    resp: SupportIssueResponse, *, page_url: str = "", app_version: str = ""
) -> None:
    """Best-effort create mail to owner + ops. Never raises to callers."""
    try:
        subject, html, plain = build_ticket_created_email(
            ticket_code=resp.ticket_code,
            issue_id=str(resp.id),
            title=resp.title,
            description=resp.description,
            category=resp.category,
            module=resp.module,
            platform=resp.platform,
            status=resp.status,
            email=resp.email,
            created_at=resp.created_at.isoformat(),
            page_url=page_url,
            attachment_urls=list(resp.attachment_urls or []),
        )
        smtp = _smtp_config()
        recipients: list[str] = []
        if resp.email.strip():
            recipients.append(resp.email.strip())
        ops = (get_settings().support_ops_email or "").strip()
        if ops and ops.lower() not in {r.lower() for r in recipients}:
            recipients.append(ops)
        if not recipients:
            logger.warning("No recipients for ticket create mail %s", resp.id)
            return
        for to in recipients:
            send_support_email(
                smtp=smtp,
                to_email=to,
                subject=subject,
                html_body=html,
                text_body=plain,
            )
    except SmtpNotConfiguredError:
        logger.warning("SMTP not configured; skipped ticket create mail")
    except Exception:
        logger.exception("Failed sending ticket create mail for %s", resp.id)


def notify_ticket_closed(resp: SupportIssueResponse, *, note: str | None = None) -> None:
    """Best-effort closed mail to owner only."""
    try:
        if not (resp.email or "").strip():
            return
        subject, html, plain = build_ticket_closed_email(
            ticket_code=resp.ticket_code,
            issue_id=str(resp.id),
            title=resp.title,
            closed_by_name=resp.closed_by_name,
            resolved_at=resp.resolved_at.isoformat() if resp.resolved_at else None,
            note=note,
        )
        send_support_email(
            smtp=_smtp_config(),
            to_email=resp.email.strip(),
            subject=subject,
            html_body=html,
            text_body=plain,
        )
    except SmtpNotConfiguredError:
        logger.warning("SMTP not configured; skipped ticket closed mail")
    except Exception:
        logger.exception("Failed sending ticket closed mail for %s", resp.id)
