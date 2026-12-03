"""Contract tests for the public mobile update-policy endpoint."""

from fastapi.testclient import TestClient

from am_user_platform.main import app
from am_user_platform.modules.mobile.api.update_policy_router import (
    MobileReleaseChannel,
    MobilePlatform,
    MobileUpdateMode,
    resolve_update_policy,
)


def test_resolve_update_policy_selects_platform_and_channel() -> None:
    policy = resolve_update_policy(
        '{"revision":"test-1","policies":{"android:internal":'
        '{"mode":"required","latest_version":"2.0.3",'
        '"latest_build":414,"min_supported_build":414}}}',
        MobilePlatform.android,
        MobileReleaseChannel.internal,
    )

    assert policy.revision == "test-1"
    assert policy.mode == MobileUpdateMode.required
    assert policy.latest_build == 414
    assert policy.min_supported_build == 414


def test_resolve_update_policy_fails_open_for_invalid_json() -> None:
    policy = resolve_update_policy(
        "not-json", MobilePlatform.ios, MobileReleaseChannel.internal
    )

    assert policy.mode == MobileUpdateMode.off
    assert policy.revision == "default-off"


def test_resolve_update_policy_fails_open_for_invalid_mode() -> None:
    policy = resolve_update_policy(
        '{"revision":"bad-mode","policies":{"android:internal":'
        '{"mode":"force-now","latest_version":"2.0.3","latest_build":414}}}',
        MobilePlatform.android,
        MobileReleaseChannel.internal,
    )

    assert policy.mode == MobileUpdateMode.off
    assert policy.revision == "default-off"


def test_update_policy_endpoint_returns_a_success_envelope() -> None:
    client = TestClient(app)

    response = client.get(
        "/v1/user-platform/mobile/update-policy",
        params={"platform": "android", "channel": "internal"},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=300"
    body = response.json()["data"]
    assert body["platform"] == "android"
    assert body["channel"] == "internal"
    assert body["mode"] == "off"
