"""Transactional outbox (ADR-008).

A service writes the event row in the SAME transaction as its state change; the worker publishes rows to
Kafka and marks them published (at-least-once; consumers are idempotent on ``event_id``).

Each service schema owns an ``outbox`` table created by ``create_outbox_table`` in its first migration.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

WORKER_APP_ROLE = "wms_worker_app"

_INSERT = text(
    """
    INSERT INTO outbox
        (id, tenant_id, topic, key, event_type, aggregate_type, aggregate_id, payload, occurred_at)
    VALUES (:id, :tenant_id, :topic, :key, :event_type, :aggregate_type, :aggregate_id,
            CAST(:payload AS jsonb), :occurred_at)
    """
)


def create_outbox_table(op: Any, schema: str) -> None:
    """Use inside an Alembic ``upgrade()``. ``op`` is ``alembic.op``."""
    op.execute(
        f"""
        CREATE TABLE {schema}.outbox (
            id             uuid PRIMARY KEY,
            tenant_id      uuid        NOT NULL,
            topic          text        NOT NULL,
            key            text        NOT NULL,
            event_type     text        NOT NULL,
            aggregate_type text        NOT NULL,
            aggregate_id   text        NOT NULL,
            payload        jsonb       NOT NULL,
            occurred_at    timestamptz NOT NULL,
            published_at   timestamptz,
            attempts       integer     NOT NULL DEFAULT 0,
            last_error     text
        )
        """
    )
    op.execute(
        f"CREATE INDEX outbox_unpublished_idx ON {schema}.outbox (occurred_at) WHERE published_at IS NULL"
    )
    # The worker relays every service's outbox: it may read, mark published, and purge. Nothing else.
    op.execute(f"GRANT SELECT, UPDATE, DELETE ON {schema}.outbox TO {WORKER_APP_ROLE}")


def drop_outbox_table(op: Any, schema: str) -> None:
    op.execute(f"DROP TABLE IF EXISTS {schema}.outbox")


async def enqueue_event(
    session: AsyncSession,
    *,
    domain: str,
    tenant_id: UUID,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    payload: dict[str, Any],
    actor: str | None,
    schema_version: int = 1,
    key: str | None = None,
    topic: str | None = None,
) -> UUID:
    """Append an event to this service's outbox inside the caller's transaction.

    ``topic`` defaults to the service's event topic ``wms.<domain>.events``; commands addressed to another
    service (for example ``wms.notification.commands``) pass it explicitly.
    """
    event_id = uuid.uuid4()
    occurred_at = datetime.now(UTC)
    envelope = {
        "event_id": str(event_id),
        "event_type": event_type,
        "occurred_at": occurred_at.isoformat(),
        "tenant_id": str(tenant_id),
        "actor": actor,
        "schema_version": schema_version,
        "payload": payload,
    }
    await session.execute(
        _INSERT,
        {
            "id": event_id,
            "tenant_id": tenant_id,
            "topic": topic or f"wms.{domain}.events",
            "key": key or aggregate_id,
            "event_type": event_type,
            "aggregate_type": aggregate_type,
            "aggregate_id": aggregate_id,
            "payload": json.dumps(envelope, default=str),
            "occurred_at": occurred_at,
        },
    )
    return event_id
