"""Unit tests for last-3 min, merge, and history helpers."""

from am_user_platform.modules.mobile.services.policy_logic import (
    append_build_history,
    compute_auto_min,
    effective_min,
    merge_policy,
)


def test_compute_auto_min_needs_three_builds() -> None:
    assert compute_auto_min([]) == 0
    assert compute_auto_min([425]) == 0
    assert compute_auto_min([425, 420]) == 0
    assert compute_auto_min([425, 420, 414]) == 414
    assert compute_auto_min([425, 420, 414, 410]) == 414


def test_append_build_history_dedupes_and_prepends() -> None:
    hist = append_build_history([420, 414], 425)
    assert hist == [425, 420, 414]
    again = append_build_history(hist, 425)
    assert again == [425, 420, 414]


def test_effective_min_takes_max() -> None:
    assert effective_min(414, 0) == 414
    assert effective_min(414, 420) == 420
    assert effective_min(0, 400) == 400


def test_merge_policy_db_wins_latest_helm_wins_mode() -> None:
    merged = merge_policy(
        helm_mode="optional",
        helm_message="hello",
        helm_min=400,
        helm_latest_version="2.0.2",
        helm_latest_build=413,
        helm_store_url=None,
        revision="r1",
        platform="android",
        channel="production",
        db_latest_version="2.0.3",
        db_latest_build=425,
        db_store_url="https://play.google.com/store/apps/details?id=x",
        db_auto_min=414,
    )
    assert merged["mode"] == "optional"
    assert merged["message"] == "hello"
    assert merged["latest_build"] == 425
    assert merged["latest_version"] == "2.0.3"
    assert merged["store_url"].startswith("https://play.google.com")
    assert merged["min_supported_build"] == 414  # max(414, 400)


def test_merge_policy_helm_min_raises_floor() -> None:
    merged = merge_policy(
        helm_mode="required",
        helm_message=None,
        helm_min=420,
        helm_latest_version="",
        helm_latest_build=0,
        helm_store_url=None,
        revision="r1",
        platform="ios",
        channel="production",
        db_latest_version="2.0.3",
        db_latest_build=425,
        db_store_url="https://apps.apple.com/app/id1",
        db_auto_min=414,
    )
    assert merged["min_supported_build"] == 420
