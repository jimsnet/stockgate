from __future__ import annotations

from sqlalchemy import text
from wms_common.db import Database


async def test_migrations_applied(pg_url: str) -> None:
    db = Database(pg_url)
    async with db.session() as session:
        version = (
            await session.execute(text("SELECT version_num FROM notification.alembic_version"))
        ).scalar_one()
    await db.dispose()
    assert version
