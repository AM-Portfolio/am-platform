from __future__ import annotations

_NAVY_TOP = "#1A1A2E"
_NAVY_MID = "#16213E"
_NAVY_DEEP = "#0F3460"
_CTA = "#6C63FF"
_TEXT = "#2D3436"
_MUTED = "#636E72"


def _shell(*, preheader: str, headline: str, body_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>{headline}</title>
</head>
<body style="margin:0;padding:0;background:{_NAVY_TOP};font-family:Segoe UI,Roboto,Helvetica,Arial,sans-serif;">
  <div style="display:none;max-height:0;overflow:hidden;opacity:0;">{preheader}</div>
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
    style="background:linear-gradient(160deg,{_NAVY_TOP} 0%,{_NAVY_MID} 55%,{_NAVY_DEEP} 100%);">
    <tr>
      <td align="center" style="padding:24px 12px;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;">
          <tr>
            <td align="center" style="padding:0 4px 16px;">
              <div style="font-size:24px;font-weight:700;letter-spacing:0.12em;color:#FFFFFF;">ASRAX</div>
              <div style="margin-top:5px;font-size:12px;color:rgba(255,255,255,0.7);">Help &amp; Support</div>
            </td>
          </tr>
          <tr>
            <td style="background:#FFFFFF;border-radius:18px;padding:26px 24px 20px;">
              <h1 style="margin:0 0 10px;font-size:20px;color:{_TEXT};">{headline}</h1>
              <div style="font-size:14px;line-height:1.55;color:{_MUTED};">{body_html}</div>
              <p style="margin:18px 0 0;font-size:11px;color:{_MUTED};">noreply@asrax.in</p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def _esc(value: str) -> str:
    return (
        (value or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _row(label: str, value: str) -> str:
    return (
        f'<tr><td style="padding:4px 0;font-weight:600;color:{_TEXT};width:140px;">'
        f"{_esc(label)}</td>"
        f'<td style="padding:4px 0;color:{_MUTED};">{_esc(value)}</td></tr>'
    )


def build_ticket_created_email(
    *,
    ticket_code: str,
    issue_id: str,
    title: str,
    description: str,
    category: str,
    module: str,
    platform: str,
    status: str,
    email: str,
    created_at: str,
    page_url: str,
    attachment_urls: list[str],
) -> tuple[str, str, str]:
    subject = f"Asrax support ticket {ticket_code} received"
    attachments = ", ".join(attachment_urls) if attachment_urls else "(none)"
    rows = "".join(
        [
            _row("Ticket", ticket_code),
            _row("Issue ID", issue_id),
            _row("Title", title),
            _row("Category", category),
            _row("Module", module),
            _row("Platform", platform),
            _row("Status", status),
            _row("Email", email),
            _row("Created", created_at),
            _row("Page", page_url or "(n/a)"),
            _row("Attachments", attachments),
        ]
    )
    body_html = (
        f"<p>We received your support ticket.</p>"
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
        f"{rows}</table>"
        f"<p style=\"margin-top:12px;\"><strong>Description</strong></p>"
        f"<p>{_esc(description) or '(empty)'}</p>"
    )
    plain = (
        f"Ticket {ticket_code} received\n"
        f"ID: {issue_id}\nTitle: {title}\nCategory: {category}\n"
        f"Module: {module}\nPlatform: {platform}\nStatus: {status}\n"
        f"Email: {email}\nCreated: {created_at}\nPage: {page_url}\n"
        f"Attachments: {attachments}\n\nDescription:\n{description}\n"
    )
    html = _shell(
        preheader=f"Ticket {ticket_code} received",
        headline="Support ticket received",
        body_html=body_html,
    )
    return subject, html, plain


def build_ticket_closed_email(
    *,
    ticket_code: str,
    issue_id: str,
    title: str,
    closed_by_name: str | None,
    resolved_at: str | None,
    note: str | None,
) -> tuple[str, str, str]:
    subject = f"Asrax support ticket {ticket_code} was closed"
    closer = closed_by_name or "Support"
    rows = "".join(
        [
            _row("Ticket", ticket_code),
            _row("Issue ID", issue_id),
            _row("Title", title),
            _row("Closed by", closer),
            _row("Resolved at", resolved_at or ""),
        ]
    )
    note_html = (
        f"<p style=\"margin-top:12px;\"><strong>Note</strong></p><p>{_esc(note)}</p>"
        if note
        else ""
    )
    body_html = (
        f"<p>Your support ticket has been closed.</p>"
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
        f"{rows}</table>{note_html}"
    )
    plain = (
        f"Ticket {ticket_code} closed\n"
        f"ID: {issue_id}\nTitle: {title}\nClosed by: {closer}\n"
        f"Resolved at: {resolved_at or ''}\n"
        f"Note: {note or ''}\n"
    )
    html = _shell(
        preheader=f"Ticket {ticket_code} closed",
        headline="Support ticket closed",
        body_html=body_html,
    )
    return subject, html, plain
