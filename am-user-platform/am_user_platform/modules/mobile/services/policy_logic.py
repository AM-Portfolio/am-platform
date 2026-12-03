"""Pure helpers for mobile update policy merge and history (unit-testable)."""

from __future__ import annotations

HISTORY_KEEP = 50  # retain enough for ops; floor uses newest 3
LAST_N_SUPPORTED = 3


def compute_auto_min(history_newest_first: list[int]) -> int:
    """Oldest of the last N distinct builds; 0 if fewer than N builds."""
    if len(history_newest_first) < LAST_N_SUPPORTED:
        return 0
    return int(history_newest_first[LAST_N_SUPPORTED - 1])


def append_build_history(
    history_newest_first: list[int], build: int
) -> list[int]:
    """Prepend build if new; keep newest-first unique list capped."""
    cleaned = [int(b) for b in history_newest_first if int(b) != int(build)]
    next_hist = [int(build), *cleaned][:HISTORY_KEEP]
    return next_hist


def effective_min(auto_min: int, helm_min_override: int) -> int:
    return max(int(auto_min or 0), int(helm_min_override or 0))


def merge_policy(
    *,
    helm_mode: str,
    helm_message: str | None,
    helm_min: int,
    helm_latest_version: str,
    helm_latest_build: int,
    helm_store_url: str | None,
    revision: str,
    platform: str,
    channel: str,
    db_latest_version: str | None,
    db_latest_build: int | None,
    db_store_url: str | None,
    db_auto_min: int | None,
) -> dict:
    """Merge Helm switch fields with DB latest overlay."""
    has_db = db_latest_build is not None and int(db_latest_build) > 0
    latest_version = (
        db_latest_version
        if has_db and db_latest_version is not None
        else helm_latest_version
    )
    latest_build = int(db_latest_build) if has_db else int(helm_latest_build or 0)
    store_url = (
        db_store_url if has_db and db_store_url else helm_store_url
    )
    auto = int(db_auto_min or 0) if has_db else 0
    return {
        "revision": revision,
        "platform": platform,
        "channel": channel,
        "mode": helm_mode,
        "latest_version": latest_version or "",
        "latest_build": latest_build,
        "min_supported_build": effective_min(auto, helm_min),
        "store_url": store_url or None,
        "message": helm_message,
    }
