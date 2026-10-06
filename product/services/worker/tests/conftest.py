"""Relay tests run against a throw-away Postgres with real outbox tables (skipped when none is reachable)."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from wms_common.db import Database
from wms_common.testing import TENANT
from wms_common.testing_pg import outbox_database

from wms_worker.publisher import Headers, PublishError
from wms_worker.settings import Settings

SCHEMAS = ["catalog", "inventory"]


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with outbox_database(SCHEMAS) as url:
        yield url


@pytest.fixture
async def db(pg_url: str) -> AsyncIterator[Database]:
    database = Database(pg_url)
    async with database.session() as session:
        for schema in SCHEMAS:
            await session.execute(text(f'TRUNCATE "{schema}".outbox'))
    yield database
    await database.dispose()


@pytest.fixture
def settings(pg_url: str) -> Settings:
    return Settings(
        relay_schemas=SCHEMAS,  # type: ignore[arg-type]
        relay_poll_interval_s=0.05,
        relay_max_attempts=3,
        database_url=pg_url,
        oidc_allowed_issuers=["http://localhost/auth/realms/wms"],  # type: ignore[arg-type]
    )


@dataclass
class Sent:
    topic: str
    key: str
    value: dict[str, object]
    headers: dict[str, str]


@dataclass
class FakePublisher:
    """Records what would have gone to Kafka; ``fail`` decides per message whether delivery fails."""

    sent: list[Sent] = field(default_factory=list)
    fail: dict[str, PublishError] = field(default_factory=dict)  # by event_type
    started: bool = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.started = False

    async def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None:
        decoded = {k: v.decode() for k, v in headers}
        error = self.fail.get(decoded["event_type"])
        if error and topic != "wms.dead-letter":
            raise error
        self.sent.append(Sent(topic, key.decode(), json.loads(value), decoded))


async def add_event(
    db: Database,
    schema: str,
    *,
    event_type: str = "demo.happened",
    key: str = "agg-1",
    age_s: int = 0,
    published: bool = False,
    topic: str | None = None,
) -> uuid.UUID:
    event_id = uuid.uuid4()
    occurred = datetime.now(UTC) - timedelta(seconds=age_s)
    envelope = {
        "event_id": str(event_id),
        "event_type": event_type,
        "occurred_at": occurred.isoformat(),
        "tenant_id": TENANT,
        "actor": "user-1",
        "schema_version": 1,
        "payload": {"n": 1},
    }
    async with db.session() as session:
        await session.execute(
            text(
                f'INSERT INTO "{schema}".outbox (id, tenant_id, topic, key, event_type, aggregate_type, '
                "aggregate_id, payload, occurred_at, published_at) "
                "VALUES (:id, :t, :topic, :key, :et, 'demo', :key, CAST(:payload AS jsonb), :occ, :pub)"
            ),
            {
                "id": event_id,
                "t": uuid.UUID(TENANT),
                "topic": topic or f"wms.{schema}.events",
                "key": key,
                "et": event_type,
                "payload": json.dumps(envelope),
                "occ": occurred,
                "pub": occurred if published else None,
            },
        )
    return event_id


async def row(db: Database, schema: str, event_id: uuid.UUID) -> dict[str, object]:
    async with db.session() as session:
        result = await session.execute(
            text(f'SELECT published_at, attempts, last_error FROM "{schema}".outbox WHERE id = :id'),
            {"id": event_id},
        )
        return dict(result.mappings().one())
