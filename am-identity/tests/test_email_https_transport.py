import pytest

from am_identity.email import smtp_client


def test_send_auth_email_via_zeptomail_https(monkeypatch):
    monkeypatch.setenv("EMAIL_TRANSPORT", "https")
    monkeypatch.setenv("ZEPTO_API_KEY", "zoho-enc-secret")
    monkeypatch.setenv("SMTP_FROM", "noreply@asrax.in")

    captured = {}

    class _FakeResp:
        status_code = 201
        text = '{"message":"OK"}'

        def raise_for_status(self):
            return None

    def _fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _FakeResp()

    monkeypatch.setattr(smtp_client.httpx, "post", _fake_post)

    smtp_client.send_auth_email(
        smtp={"from_addr": "noreply@asrax.in", "from_display_name": "Asrax Accounts"},
        to_email="user@example.com",
        subject="Verify your email",
        html_body="<p>Hi</p>",
        text_body="Hi",
    )

    assert captured["url"] == "https://api.zeptomail.in/v1.1/email"
    assert captured["headers"]["Authorization"] == "Zoho-enczapikey zoho-enc-secret"
    assert captured["json"]["to"][0]["email_address"]["address"] == "user@example.com"
    assert captured["json"]["subject"] == "Verify your email"


def test_send_auth_email_via_zoho_mail_rest_with_refresh(monkeypatch):
    monkeypatch.setenv("EMAIL_TRANSPORT", "auto")
    monkeypatch.delenv("ZEPTO_API_KEY", raising=False)
    monkeypatch.setenv("ZOHO_MAIL_ACCOUNT_ID", "123456")
    monkeypatch.setenv("ZOHO_MAIL_CLIENT_ID", "cid")
    monkeypatch.setenv("ZOHO_MAIL_CLIENT_SECRET", "csec")
    monkeypatch.setenv("ZOHO_MAIL_REFRESH_TOKEN", "rtok")

    calls = []

    class _FakeResp:
        def __init__(self, payload):
            self.status_code = 200
            self._payload = payload
            self.text = ""

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    def _fake_post(url, headers=None, json=None, data=None, timeout=None):
        calls.append({"url": url, "headers": headers, "json": json, "data": data})
        if "oauth/v2/token" in url:
            return _FakeResp({"access_token": "zoho-access-xyz"})
        return _FakeResp({"status": {"code": 200}})

    monkeypatch.setattr(smtp_client.httpx, "post", _fake_post)

    smtp_client.send_auth_email(
        smtp={"from_addr": "noreply@asrax.in", "from_display_name": "Asrax Accounts"},
        to_email="user@example.com",
        subject="Reset password",
        html_body="<p>Code</p>",
        text_body="Code",
    )

    assert len(calls) == 2
    assert "accounts.zoho.in/oauth/v2/token" in calls[0]["url"]
    assert calls[1]["url"] == "https://mail.zoho.in/api/accounts/123456/messages"
    assert calls[1]["headers"]["Authorization"] == "Zoho-oauthtoken zoho-access-xyz"
    assert calls[1]["json"]["toAddress"] == "user@example.com"


def test_send_auth_email_https_mode_requires_config(monkeypatch):
    monkeypatch.setenv("EMAIL_TRANSPORT", "https")
    for k in ("ZEPTO_API_KEY", "ZEPTO_SEND_MAIL_TOKEN", "ZOHO_MAIL_ACCOUNT_ID", "EMAIL_HTTPS_URL"):
        monkeypatch.delenv(k, raising=False)

    with pytest.raises(smtp_client.SmtpNotConfiguredError):
        smtp_client.send_auth_email(
            smtp={"from_addr": "noreply@asrax.in"},
            to_email="user@example.com",
            subject="Test",
            html_body="<p>x</p>",
            text_body="x",
        )
