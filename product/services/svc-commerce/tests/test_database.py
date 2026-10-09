from __future__ import annotations

from uuid import UUID

from sqlalchemy import text
from wms_common.db import Database
from wms_common.outbox import enqueue_event
from wms_common.testing import TENANT


async def test_migrations_applied(pg_url: str) -> None:
    db = Database(pg_url)
    async with db.session() as session:
        version = (
            await session.execute(text("SELECT version_num FROM commerce.alembic_version"))
        ).scalar_one()
    await db.dispose()
    assert version


async def test_events_are_written_to_the_outbox(pg_url: str) -> None:
    db = Database(pg_url)
    async with db.session() as session:
        event_id = await enqueue_event(
            session,
            domain="commerce",
            tenant_id=UUID(TENANT),
            event_type="commerce.smoke_tested",
            aggregate_type="smoke",
            aggregate_id="agg-1",
            payload={"hello": "world"},
            actor="user-1",
        )
    async with db.session() as session:
        row = (
            (
                await session.execute(
                    text("SELECT topic, published_at FROM commerce.outbox WHERE id = :id"), {"id": event_id}
                )
            )
            .mappings()
            .one()
        )
    await db.dispose()
    assert row["topic"] == "wms.commerce.events"
    assert row["published_at"] is None
