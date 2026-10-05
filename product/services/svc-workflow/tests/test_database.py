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
            await session.execute(text("SELECT version_num FROM workflow.alembic_version"))
        ).scalar_one()
    await db.dispose()
    assert version


async def test_events_are_written_to_the_outbox_and_wait_for_the_relay(pg_url: str) -> None:
    db = Database(pg_url)
    async with db.session() as session:
        event_id = await enqueue_event(
            session,
            domain="workflow",
            tenant_id=UUID(TENANT),
            event_type="workflow.smoke_tested",
            aggregate_type="smoke",
            aggregate_id="agg-1",
            payload={"hello": "world"},
            actor="user-1",
        )
    async with db.session() as session:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT topic, key, event_type, published_at, payload "
                        "FROM workflow.outbox WHERE id = :id"
                    ),
                    {"id": event_id},
                )
            )
            .mappings()
            .one()
        )
    await db.dispose()

    assert row["topic"] == "wms.workflow.events"
    assert row["key"] == "agg-1"
    assert row["published_at"] is None
    assert row["payload"]["tenant_id"] == TENANT
    assert row["payload"]["payload"] == {"hello": "world"}
    assert row["payload"]["event_type"] == "workflow.smoke_tested"
