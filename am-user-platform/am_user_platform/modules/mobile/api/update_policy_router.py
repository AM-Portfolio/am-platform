"""Public, environment-scoped mobile release policy endpoint.

The endpoint deliberately returns no account-specific data and therefore does
not require a user token. Mobile clients use it before authentication to decide
whether the installed app can continue, should suggest an update, or needs a
mandatory update.
"""

from __future__ import annotations

import json
from enum import Enum
from typing import Any

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field

from am_platform_common import APIResponse

from am_user_platform.core.config import get_settings
from am_user_platform.core.log_utils import get_logger

logger = get_logger("mobile-update-policy")

router = APIRouter(prefix="/v1/user-platform/mobile", tags=["mobile-release"])


class MobilePlatform(str, Enum):
    android = "android"
    ios = "ios"


class MobileReleaseChannel(str, Enum):
    internal = "internal"
    production = "production"


class MobileUpdateMode(str, Enum):
    off = "off"
    optional = "optional"
    required = "required"


class MobileUpdatePolicy(BaseModel):
    """The update rule for one platform and distribution channel."""

    revision: str = Field(
        description="Policy revision, useful for support diagnostics and caching."
    )
    platform: MobilePlatform
    channel: MobileReleaseChannel
    mode: MobileUpdateMode = MobileUpdateMode.off
    latest_version: str = Field(
        default="", description="Store-facing marketing version, for example 2.0.3."
    )
    latest_build: int = Field(
        default=0, ge=0, description="Latest mobile build number."
    )
    min_supported_build: int = Field(
        default=0,
        ge=0,
        description="Builds below this number must update before continuing.",
    )
    store_url: str | None = Field(
        default=None,
        description="Play Store, App Store, or internal-test installation URL.",
    )
    message: str | None = Field(
        default=None, description="Optional release message shown to the user."
    )


def _default_policy(
    platform: MobilePlatform, channel: MobileReleaseChannel
) -> MobileUpdatePolicy:
    """Fail open while a release policy has not been configured."""
    return MobileUpdatePolicy(
        revision="default-off",
        platform=platform,
        channel=channel,
        mode=MobileUpdateMode.off,
    )


def resolve_update_policy(
    raw_policy: str,
    platform: MobilePlatform,
    channel: MobileReleaseChannel,
) -> MobileUpdatePolicy:
    """Parse the Helm-provided policy and select one platform/channel rule.

    The expected setting shape is::

        {"revision": "2026-11-30", "policies": {
          "android:internal": {"mode": "off", "latest_build": 413}
        }}

    Invalid or missing configuration never blocks the app; it yields the safe
    ``off`` policy and is logged so the deployment can be corrected.
    """
    if not raw_policy.strip():
        return _default_policy(platform, channel)

    try:
        payload: Any = json.loads(raw_policy)
        if not isinstance(payload, dict):
            raise ValueError("policy document must be a JSON object")
        revision = str(payload.get("revision", "configured"))
        policies = payload.get("policies", {})
        if not isinstance(policies, dict):
            raise ValueError("policies must be a JSON object")
        selected = policies.get(f"{platform.value}:{channel.value}")
        if selected is None:
            return _default_policy(platform, channel)
        if not isinstance(selected, dict):
            raise ValueError("selected policy must be a JSON object")
        return MobileUpdatePolicy(
            revision=revision,
            platform=platform,
            channel=channel,
            **selected,
        )
    except (TypeError, ValueError, json.JSONDecodeError) as error:
        logger.warning(
            "Invalid mobile update policy configuration; defaulting to off",
            extra={"error": str(error)},
        )
        return _default_policy(platform, channel)


@router.get(
    "/update-policy",
    response_model=APIResponse[MobileUpdatePolicy],
    summary="Get the mobile app update policy",
)
async def get_update_policy(
    response: Response,
    platform: MobilePlatform = Query(description="Installed mobile platform."),
    channel: MobileReleaseChannel = Query(
        description="Distribution channel: internal testing or public production."
    ),
) -> APIResponse[MobileUpdatePolicy]:
    policy = resolve_update_policy(
        get_settings().mobile_update_policy_json, platform, channel
    )
    response.headers["Cache-Control"] = "public, max-age=300"
    return APIResponse(data=policy)
