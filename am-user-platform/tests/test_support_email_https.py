import pytest

from am_user_platform.modules.support.email import smtp_client


def test_send_support_email_via_zeptomail_https(monkeypatch):
    monkeypatch.setenv("EMAIL_TRANSPORT", "https")
    monkeypatch.setenv("ZEPTO_API_KEY", "zoho-enc-support")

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

    smtp_client.send_support_email(
        smtp={"from_addr": "support@asrax.in", "from_display_name": "Asrax Support"},
        to_email="user@example.com",
        subject="Ticket #123",
        html_body="<p>Opened</p>",
        text_body="Opened",
    )

    assert captured["url"] == "https://api.zeptomail.in/v1.1/email"
    assert captured["headers"]["Authorization"] == "Zoho-enczapikey zoho-enc-support"
    assert captured["json"]["to"][0]["email_address"]["address"] == "user@example.com"


def test_send_support_email_https_mode_requires_config(monkeypatch):
    monkeypatch.setenv("EMAIL_TRANSPORT", "https")
    for k in ("ZEPTO_API_KEY", "ZEPTO_SEND_MAIL_TOKEN", "ZOHO_MAIL_ACCOUNT_ID", "EMAIL_HTTPS_URL"):
        monkeypatch.delenv(k, raising=False)

    with pytest.raises(smtp_client.SmtpNotConfiguredError):
        smtp_client.send_support_email(
            smtp={"from_addr": "support@asrax.in"},
            to_email="user@example.com",
            subject="Test",
            html_body="<p>x</p>",
            text_body="x",
        )
