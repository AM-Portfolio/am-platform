"""Support issue service tests — require Postgres (skip if unavailable)."""

from __future__ import annotations

import asyncio
import uuid
from unittest.mock import AsyncMock, patch

import pytest

from am_platform_common import ConflictError, ForbiddenError

from am_user_platform.core.database import get_session_factory, init_db, ping_db
from am_user_platform.modules.support.models.db import SupportIssueStatus
from am_user_platform.modules.support.schemas.issue import (
    SupportIssueCreate,
    SupportIssueUpdate,
)
from am_user_platform.modules.support.services.issue_service import SupportIssueService


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(scope="module")
def postgres_ready() -> bool:
    if not _run(ping_db()):
        return False
    _run(init_db())
    return True


@pytest.fixture
def user_id() -> str:
    return f"support-user-{uuid.uuid4()}"


@pytest.fixture
def other_user_id() -> str:
    return f"support-user-{uuid.uuid4()}"


def test_create_list_edit_cancel(postgres_ready: bool, user_id: str) -> None:
    if not postgres_ready:
        pytest.skip("Postgres not available")

    async def _test() -> None:
        factory = get_session_factory()
        with patch(
            "am_user_platform.modules.support.services.issue_service.post_support_webhook",
            new_callable=AsyncMock,
        ) as webhook:
            async with factory() as db:
                svc = SupportIssueService(db)
                created = await svc.create(
                    user_id,
                    "user@example.com",
                    SupportIssueCreate(
                        title="Cannot login",
                        description="SSO fails",
                        category="bug",
                        platform="web",
                    ),
                )
                assert created.status == "open"
                listed = await svc.list_mine(user_id)
                assert listed.total >= 1
                assert any(i.id == created.id for i in listed.items)

                updated = await svc.update_mine(
                    user_id,
                    created.id,
                    SupportIssueUpdate(title="Cannot login on web"),
                )
                assert updated.title == "Cannot login on web"

                cancelled = await svc.cancel_mine(user_id, created.id)
                assert cancelled.status == "cancelled"

                with pytest.raises(ConflictError):
                    await svc.update_mine(
                        user_id,
                        created.id,
                        SupportIssueUpdate(title="nope"),
                    )

                await db.commit()
                assert webhook.await_count >= 3

    _run(_test())


def test_owner_isolation(
    postgres_ready: bool, user_id: str, other_user_id: str
) -> None:
    if not postgres_ready:
        pytest.skip("Postgres not available")

    async def _test() -> None:
        factory = get_session_factory()
        with patch(
            "am_user_platform.modules.support.services.issue_service.post_support_webhook",
            new_callable=AsyncMock,
        ):
            async with factory() as db:
                svc = SupportIssueService(db)
                created = await svc.create(
                    user_id,
                    "a@example.com",
                    SupportIssueCreate(title="Mine"),
                )
                with pytest.raises(ForbiddenError):
                    await svc.get_mine(other_user_id, created.id)
                await db.commit()

    _run(_test())


def test_status_callback_resolve(postgres_ready: bool, user_id: str) -> None:
    if not postgres_ready:
        pytest.skip("Postgres not available")

    async def _test() -> None:
        factory = get_session_factory()
        with patch(
            "am_user_platform.modules.support.services.issue_service.post_support_webhook",
            new_callable=AsyncMock,
        ):
            async with factory() as db:
                svc = SupportIssueService(db)
                created = await svc.create(
                    user_id,
                    "a@example.com",
                    SupportIssueCreate(title="Ops resolve me"),
                )
                resolved = await svc.apply_status_callback(
                    created.id, SupportIssueStatus.resolved.value
                )
                assert resolved.status == "resolved"
                assert resolved.resolved_at is not None
                await db.commit()

    _run(_test())
