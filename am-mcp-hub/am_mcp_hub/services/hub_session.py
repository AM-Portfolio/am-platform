"""Signed HttpOnly session cookies for Asrax browser login on am-mcp-hub."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from functools import lru_cache
from typing import Any

from fastapi import Request

from am_mcp_hub.core.config import get_settings

SESSION_COOKIE = "am_hub_session"
OAUTH_STATE_COOKIE = "am_hub_oauth_state"


@lru_cache(maxsize=1)
def _fallback_secret() -> str:
    return secrets.token_urlsafe(32)


def session_secret() -> str:
    configured = (get_settings().hub_session_secret or "").strip()
    return configured or _fallback_secret()


def _b64_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def sign_payload(payload: dict[str, Any], ttl_seconds: int, *, secret: str | None = None) -> str:
    key = (secret or session_secret()).encode("utf-8")
    body = dict(payload)
    body["exp"] = int(time.time()) + max(1, int(ttl_seconds))
    encoded = _b64_encode(json.dumps(body, separators=(",", ":")).encode("utf-8"))
    sig = _b64_encode(hmac.new(key, encoded.encode("ascii"), hashlib.sha256).digest())
    return f"{encoded}.{sig}"


def verify_payload(raw: str | None, *, secret: str | None = None) -> dict[str, Any] | None:
    if not raw or "." not in raw:
        return None
    encoded, sig = raw.split(".", 1)
    if not encoded or not sig:
        return None
    key = (secret or session_secret()).encode("utf-8")
    expected = _b64_encode(hmac.new(key, encoded.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        data = json.loads(_b64_decode(encoded).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if int(data.get("exp") or 0) <= int(time.time()):
        return None
    return data


def session_token_from_request(request: Request) -> str:
    raw = request.cookies.get(SESSION_COOKIE)
    data = verify_payload(raw)
    if not data:
        return ""
    tok = data.get("access_token")
    return str(tok).strip() if isinstance(tok, str) else ""
