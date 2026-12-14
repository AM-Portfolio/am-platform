from __future__ import annotations

import logging
import os
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate, make_msgid
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class SmtpNotConfiguredError(RuntimeError):
    pass


def _refresh_zoho_access_token() -> str:
    cid = (os.getenv("ZOHO_MAIL_CLIENT_ID") or os.getenv("ZOHO_CLIENT_ID") or "").strip()
    csec = (os.getenv("ZOHO_MAIL_CLIENT_SECRET") or os.getenv("ZOHO_CLIENT_SECRET") or "").strip()
    rtok = (os.getenv("ZOHO_MAIL_REFRESH_TOKEN") or os.getenv("ZOHO_REFRESH_TOKEN") or "").strip()
    if not (cid and csec and rtok):
        raise SmtpNotConfiguredError(
            "Zoho Mail REST API requires ZOHO_MAIL_ACCESS_TOKEN or ZOHO_CLIENT_ID/SECRET/REFRESH_TOKEN"
        )
    accounts_url = (os.getenv("ZOHO_ACCOUNTS_URL") or "https://accounts.zoho.in").rstrip("/")
    resp = httpx.post(
        f"{accounts_url}/oauth/v2/token",
        data={
            "refresh_token": rtok,
            "client_id": cid,
            "client_secret": csec,
            "grant_type": "refresh_token",
        },
        timeout=15.0,
    )
    resp.raise_for_status()
    token = str((resp.json() or {}).get("access_token") or "").strip()
    if not token:
        raise RuntimeError("Zoho OAuth token response missing access_token")
    return token


def _resolve_zoho_access_token() -> str:
    cid = (os.getenv("ZOHO_MAIL_CLIENT_ID") or os.getenv("ZOHO_CLIENT_ID") or "").strip()
    csec = (os.getenv("ZOHO_MAIL_CLIENT_SECRET") or os.getenv("ZOHO_CLIENT_SECRET") or "").strip()
    rtok = (os.getenv("ZOHO_MAIL_REFRESH_TOKEN") or os.getenv("ZOHO_REFRESH_TOKEN") or "").strip()
    if cid and csec and rtok:
        return _refresh_zoho_access_token()
    direct = (os.getenv("ZOHO_MAIL_ACCESS_TOKEN") or "").strip()
    if direct:
        return direct
    raise SmtpNotConfiguredError(
        "Zoho Mail REST API requires ZOHO_MAIL_ACCESS_TOKEN or ZOHO_CLIENT_ID/SECRET/REFRESH_TOKEN"
    )


def _try_send_https(
    *,
    from_addr: str,
    display: str,
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> bool:
    zepto_key = (os.getenv("ZEPTO_API_KEY") or os.getenv("ZEPTO_SEND_MAIL_TOKEN") or "").strip()
    if zepto_key:
        url = (os.getenv("ZEPTO_API_URL") or "https://api.zeptomail.in/v1.1/email").strip()
        resp = httpx.post(
            url,
            headers={
                "Authorization": f"Zoho-enczapikey {zepto_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json={
                "from": {"address": from_addr, "name": display},
                "to": [{"email_address": {"address": to_email}}],
                "subject": subject,
                "htmlbody": html_body,
                "textbody": text_body,
            },
            timeout=20.0,
        )
        resp.raise_for_status()
        logger.info("Auth email sent via ZeptoMail HTTPS to %s subject=%s", to_email, subject)
        return True

    zoho_acct = (os.getenv("ZOHO_MAIL_ACCOUNT_ID") or "").strip()
    if zoho_acct:
        token = _resolve_zoho_access_token()
        mail_base = (os.getenv("ZOHO_MAIL_BASE_URL") or "https://mail.zoho.in").rstrip("/")
        zoho_from = (os.getenv("ZOHO_MAIL_FROM") or from_addr).strip()
        resp = httpx.post(
            f"{mail_base}/api/accounts/{zoho_acct}/messages",
            headers={
                "Authorization": f"Zoho-oauthtoken {token}",
                "Content-Type": "application/json",
            },
            json={
                "fromAddress": zoho_from,
                "toAddress": to_email,
                "subject": subject,
                "content": html_body or text_body,
                "mailFormat": "html" if html_body else "plaintext",
            },
            timeout=20.0,
        )
        resp.raise_for_status()
        logger.info("Auth email sent via Zoho Mail HTTPS to %s subject=%s", to_email, subject)
        return True

    https_url = (os.getenv("EMAIL_HTTPS_URL") or "").strip()
    if https_url:
        api_key = (os.getenv("EMAIL_HTTPS_API_KEY") or "").strip()
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        resp = httpx.post(
            https_url,
            headers=headers,
            json={
                "from": formataddr((display, from_addr)),
                "to": [to_email],
                "subject": subject,
                "html": html_body,
                "text": text_body,
            },
            timeout=20.0,
        )
        resp.raise_for_status()
        logger.info("Auth email sent via generic HTTPS to %s subject=%s", to_email, subject)
        return True

    return False


def send_auth_email(
    *,
    smtp: dict[str, Any],
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> None:
    host = str(smtp.get("host") or "")
    user = str(smtp.get("user") or "")
    password = str(smtp.get("password") or "")
    from_addr = str(smtp.get("from_addr") or user or os.getenv("SMTP_FROM") or "")
    display = str(smtp.get("from_display_name") or "Asrax Accounts")
    port = int(smtp.get("port") or 465)
    use_ssl = bool(smtp.get("ssl", True))
    use_starttls = bool(smtp.get("starttls", False))

    transport = (os.getenv("EMAIL_TRANSPORT") or "auto").strip().lower()
    if transport != "smtp":
        if from_addr and _try_send_https(
            from_addr=from_addr,
            display=display,
            to_email=to_email,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
        ):
            return
        if transport == "https":
            raise SmtpNotConfiguredError(
                "HTTPS email transport requested (EMAIL_TRANSPORT=https) but no provider configured "
                "(need ZEPTO_API_KEY, ZOHO_MAIL_ACCOUNT_ID, or EMAIL_HTTPS_URL + SMTP_FROM)"
            )

    if not host or not user or not password or not from_addr:
        raise SmtpNotConfiguredError(
            "SMTP is not configured (need SMTP_HOST/USER/PASSWORD/FROM or KEYCLOAK_SMTP_*)"
        )

    message = MIMEMultipart("alternative")
    message["Subject"] = subject
    message["From"] = formataddr((display, from_addr))
    message["To"] = to_email
    message["Date"] = formatdate(localtime=False)
    message["Message-ID"] = make_msgid(domain="asrax.in")
    message["Reply-To"] = from_addr
    message.attach(MIMEText(text_body, "plain", "utf-8"))
    message.attach(MIMEText(html_body, "html", "utf-8"))

    if use_ssl:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(host, port, context=context, timeout=30) as server:
            server.login(user, password)
            server.sendmail(from_addr, [to_email], message.as_string())
    else:
        with smtplib.SMTP(host, port, timeout=30) as server:
            if use_starttls:
                server.starttls(context=ssl.create_default_context())
            server.login(user, password)
            server.sendmail(from_addr, [to_email], message.as_string())

    logger.info("Auth email sent to %s subject=%s", to_email, subject)
