"""Relay one schema's outbox to Kafka.

Guarantees (ADR-008):
* **At-least-once.** A row is marked published only after the broker acknowledged it, in the same transaction
  that holds the row lock. A crash between the two re-sends the row; consumers de-duplicate on ``event_id``.
* **Ordered per key.** Rows go out strictly in ``occurred_at`` order, one at a time, and the batch stops
  at the first failure. A per-schema advisory lock means two worker instances never relay one schema at once.
* **Poison messages do not block forever.** Permanent rejections are counted; after ``relay_max_attempts``
  the row is copied to the dead-letter topic with the error and marked published.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.db import Database
from wms_common.kafka import Publisher, PublishError

from .settings import Settings

logger = logging.getLogger(__name__)

PURGE_BATCH = 5000


@dataclass
class RelayResult:
    published: int = 0
    dead_lettered: int = 0
    error: str | None = None  # set when the batch stopped early
    busy: bool = False  # another instance holds the schema lock
    missing: bool = False  # the service has not created its outbox yet


@dataclass(frozen=True)
class PendingStats:
    count: int
    oldest_age_s: float


def _value(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()


def _headers(row: Any) -> list[tuple[str, bytes]]:
    envelope = row["payload"] if isinstance(row["payload"], dict) else {}
    return [
        ("event_id", str(row["id"]).encode()),
        ("event_type", str(row["event_type"]).encode()),
        ("tenant_id", str(row["tenant_id"]).encode()),
        ("schema_version", str(envelope.get("schema_version", 1)).encode()),
        ("content-type", b"application/json"),
    ]


async def _outbox_exists(session: AsyncSession, schema: str) -> bool:
    found = await session.execute(
        text("SELECT to_regclass(:name) IS NOT NULL"), {"name": f'"{schema}".outbox'}
    )
    return bool(found.scalar_one())


async def relay_schema(db: Database, publisher: Publisher, schema: str, settings: Settings) -> RelayResult:
    result = RelayResult()
    async with db.session() as session:
        locked = await session.execute(
            text("SELECT pg_try_advisory_xact_lock(hashtextextended(:name, 0))"),
            {"name": f"wms.outbox.{schema}"},
        )
        if not locked.scalar_one():
            result.busy = True
            return result
        if not await _outbox_exists(session, schema):
            result.missing = True
            return result

        rows = (
            (
                await session.execute(
                    text(
                        "SELECT id, topic, key, event_type, tenant_id, payload, attempts "
                        f'FROM "{schema}".outbox '
                        "WHERE published_at IS NULL ORDER BY occurred_at, id LIMIT :n FOR UPDATE"
                    ),
                    {"n": settings.relay_batch_size},
                )
            )
            .mappings()
            .all()
        )

        done: list[UUID] = []
        for row in rows:
            try:
                await publisher.publish(
                    row["topic"], row["key"].encode(), _value(row["payload"]), _headers(row)
                )
            except PublishError as exc:
                result.error = str(exc)
                if await _record_failure(session, publisher, schema, row, exc, settings):
                    done.append(row["id"])
                    result.dead_lettered += 1
                break
            done.append(row["id"])
            result.published += 1

        if done:
            await session.execute(
                text(
                    f'UPDATE "{schema}".outbox SET published_at = now() WHERE id = ANY(CAST(:ids AS uuid[]))'
                ),
                {"ids": done},
            )
    return result


async def _record_failure(
    session: AsyncSession, publisher: Publisher, schema: str, row: Any, exc: PublishError, settings: Settings
) -> bool:
    """Remember why a row failed. Returns True when the row was dead-lettered (so it counts as handled)."""
    error = str(exc)[:500]
    if not exc.permanent:
        # Broker trouble: do not burn attempts, just keep the reason visible.
        await session.execute(
            text(f'UPDATE "{schema}".outbox SET last_error = :e WHERE id = :id'),
            {"e": error, "id": row["id"]},
        )
        return False

    attempts = int(row["attempts"]) + 1
    if attempts < settings.relay_max_attempts:
        await session.execute(
            text(f'UPDATE "{schema}".outbox SET attempts = :a, last_error = :e WHERE id = :id'),
            {"a": attempts, "e": error, "id": row["id"]},
        )
        return False

    dead = {
        "original_topic": row["topic"],
        "key": row["key"],
        "event_id": str(row["id"]),
        "event_type": row["event_type"],
        "tenant_id": str(row["tenant_id"]),
        "source_schema": schema,
        "attempts": attempts,
        "error": error,
        "failed_at": datetime.now(UTC).isoformat(),
        "envelope": row["payload"],
    }
    try:
        await publisher.publish(
            settings.dead_letter_topic, row["topic"].encode(), _value(dead), _headers(row)
        )
    except PublishError as dead_exc:
        logger.error("dead-letter publish failed", extra={"event_id": str(row["id"]), "error": str(dead_exc)})
        return False
    await session.execute(
        text(f'UPDATE "{schema}".outbox SET attempts = :a, last_error = :e WHERE id = :id'),
        {"a": attempts, "e": error, "id": row["id"]},
    )
    logger.error(
        "event dead-lettered",
        extra={"event_id": str(row["id"]), "event_type": row["event_type"], "schema": schema, "error": error},
    )
    return True


async def purge_published(db: Database, schema: str, older_than_days: int) -> int:
    """Delete published rows older than the retention window, in bounded batches."""
    total = 0
    while True:
        async with db.session() as session:
            if not await _outbox_exists(session, schema):
                return total
            deleted = await session.execute(
                text(
                    f'DELETE FROM "{schema}".outbox WHERE id IN ('
                    f'SELECT id FROM "{schema}".outbox '
                    "WHERE published_at < now() - make_interval(days => :days) LIMIT :n)"
                ),
                {"days": older_than_days, "n": PURGE_BATCH},
            )
            count = int(deleted.rowcount or 0)  # type: ignore[attr-defined]
        total += count
        if count < PURGE_BATCH:
            return total


async def pending_stats(db: Database, schema: str) -> PendingStats:
    async with db.session() as session:
        if not await _outbox_exists(session, schema):
            return PendingStats(0, 0.0)
        row = (
            (
                await session.execute(
                    text(
                        "SELECT count(*) AS n, "
                        "COALESCE(EXTRACT(EPOCH FROM now() - min(occurred_at)), 0) AS age "
                        f'FROM "{schema}".outbox WHERE published_at IS NULL'
                    )
                )
            )
            .mappings()
            .one()
        )
    return PendingStats(int(row["n"]), float(row["age"]))
