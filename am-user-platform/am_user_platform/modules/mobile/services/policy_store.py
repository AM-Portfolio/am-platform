from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from am_user_platform.modules.mobile.models.db import MobileUpdateLatest
from am_user_platform.modules.mobile.services.policy_logic import (
    append_build_history,
    compute_auto_min,
)


class MobilePolicyStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_row(
        self, platform: str, channel: str
    ) -> MobileUpdateLatest | None:
        result = await self._session.execute(
            select(MobileUpdateLatest).where(
                MobileUpdateLatest.platform == platform,
                MobileUpdateLatest.channel == channel,
            )
        )
        return result.scalar_one_or_none()

    async def put_latest(
        self,
        *,
        platform: str,
        channel: str,
        latest_version: str,
        latest_build: int,
        store_url: str,
    ) -> MobileUpdateLatest:
        if not (store_url or "").strip():
            raise ValueError("store_url is required")
        build = int(latest_build)
        if build < 0:
            raise ValueError("latest_build must be >= 0")

        row = await self.get_row(platform, channel)
        if row is None:
            history = append_build_history([], build)
            row = MobileUpdateLatest(
                platform=platform,
                channel=channel,
                latest_version=latest_version,
                latest_build=build,
                store_url=store_url.strip(),
                build_history=history,
                auto_min_supported_build=compute_auto_min(history),
            )
            self._session.add(row)
            await self._session.flush()
            return row

        # Monotonic: never lower latest_build; still refresh url/version if same.
        if build < int(row.latest_build):
            return row

        history = list(row.build_history or [])
        if build > int(row.latest_build):
            history = append_build_history(history, build)
            row.latest_build = build
            row.latest_version = latest_version
            row.build_history = history
            row.auto_min_supported_build = compute_auto_min(history)
        else:
            # Same build: refresh metadata; history unchanged.
            row.latest_version = latest_version or row.latest_version
        row.store_url = store_url.strip()
        await self._session.flush()
        return row
