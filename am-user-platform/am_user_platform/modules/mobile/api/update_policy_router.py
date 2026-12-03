"""Public GET + bot PUT for mobile release policy.

GET is anonymous (pre-auth). PUT requires SERVICE_TOKEN bearer and never
writes Helm mode / message / min override.
"""

from __future__ import annotations

import hmac
import json
from enum import Enum
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002 — runtime Depends

from am_platform_common import APIResponse

from am_user_platform.core.config import get_settings
from am_user_platform.core.database import get_db_session, get_session_factory
from am_user_platform.core.log_utils import get_logger
from am_user_platform.modules.mobile.services.policy_logic import merge_policy
from am_user_platform.modules.mobile.services.policy_store import MobilePolicyStore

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


class MobileUpdateLatestPut(BaseModel):
    platform: MobilePlatform
    channel: MobileReleaseChannel
    latest_version: str = Field(min_length=1)
    latest_build: int = Field(ge=0)
    store_url: str = Field(min_length=1)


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
    """Parse the Helm-provided policy and select one platform/channel rule."""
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
    except (TypeError, ValueError, json.JSONDecodeError, ValidationError) as error:
        logger.warning(
            "Invalid mobile update policy configuration; defaulting to off",
            extra={"error": str(error)},
        )
        return _default_policy(platform, channel)


def _require_service_token(
    authorization: str | None = Header(default=None),
) -> None:
    expected = (get_settings().service_token or "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SERVICE_TOKEN not configured",
        )
    provided = (authorization or "").strip()
    if provided.lower().startswith("bearer "):
        provided = provided[7:].strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid service token",
        )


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
    helm = resolve_update_policy(
        get_settings().mobile_update_policy_json, platform, channel
    )
    row = None
    try:
        factory = get_session_factory()
        async with factory() as session:
            row = await MobilePolicyStore(session).get_row(
                platform.value, channel.value
            )
    except Exception:
        logger.exception(
            "mobile update DB read failed; returning Helm-only policy",
            extra={"platform": platform.value, "channel": channel.value},
        )

    merged = merge_policy(
        helm_mode=helm.mode.value,
        helm_message=helm.message,
        helm_min=helm.min_supported_build,
        helm_latest_version=helm.latest_version,
        helm_latest_build=helm.latest_build,
        helm_store_url=helm.store_url,
        revision=helm.revision,
        platform=platform.value,
        channel=channel.value,
        db_latest_version=row.latest_version if row else None,
        db_latest_build=row.latest_build if row else None,
        db_store_url=row.store_url if row else None,
        db_auto_min=row.auto_min_supported_build if row else None,
    )
    policy = MobileUpdatePolicy(**merged)
    response.headers["Cache-Control"] = "public, max-age=300"
    return APIResponse(data=policy)


@router.put(
    "/update-policy/latest",
    response_model=APIResponse[MobileUpdatePolicy],
    summary="Bot: set latest store version/build (monotonic)",
)
async def put_update_policy_latest(
    body: MobileUpdateLatestPut,
    _: None = Depends(_require_service_token),
    session: AsyncSession = Depends(get_db_session),
) -> APIResponse[MobileUpdatePolicy]:
    store = MobilePolicyStore(session)
    try:
        row = await store.put_latest(
            platform=body.platform.value,
            channel=body.channel.value,
            latest_version=body.latest_version,
            latest_build=body.latest_build,
            store_url=body.store_url,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)
        ) from error

    helm = resolve_update_policy(
        get_settings().mobile_update_policy_json, body.platform, body.channel
    )
    merged = merge_policy(
        helm_mode=helm.mode.value,
        helm_message=helm.message,
        helm_min=helm.min_supported_build,
        helm_latest_version=helm.latest_version,
        helm_latest_build=helm.latest_build,
        helm_store_url=helm.store_url,
        revision=helm.revision,
        platform=body.platform.value,
        channel=body.channel.value,
        db_latest_version=row.latest_version,
        db_latest_build=row.latest_build,
        db_store_url=row.store_url,
        db_auto_min=row.auto_min_supported_build,
    )
    return APIResponse(data=MobileUpdatePolicy(**merged))
