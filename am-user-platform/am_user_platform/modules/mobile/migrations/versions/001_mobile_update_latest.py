"""Create schema mobile + mobile_update_latest.

    python -m am_user_platform.modules.mobile.migrations.versions.001_mobile_update_latest
"""

from __future__ import annotations

import asyncio

from am_user_platform.core.database import init_db
from am_user_platform.core.log_utils import get_logger

logger = get_logger("migration.001_mobile_update_latest")

MIGRATION_ID = "001_mobile_update_latest"
DESCRIPTION = "Create schema mobile and table mobile_update_latest"


async def upgrade() -> None:
    logger.info("Running migration", extra={"id": MIGRATION_ID})
    await init_db()
    logger.info("Migration complete", extra={"id": MIGRATION_ID})


async def downgrade() -> None:
    raise NotImplementedError(
        "Downgrade not supported; use DROP SCHEMA mobile CASCADE in non-prod only"
    )


def main() -> None:
    asyncio.run(upgrade())


if __name__ == "__main__":
    main()
