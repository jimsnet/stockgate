"""Event consumption: idempotency, retry, dead-lettering and the runner loop (real Postgres, fake Kafka)."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections import deque
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from wms_common.consumer import (
    ConsumerRunner,
    Envelope,
    EventProcessor,
    InvalidEnvelope,
    parse_envelope,
)
from wms_common.db import Database
from wms_common.kafka import Headers, Message
from wms_common.testing import TENANT
from wms_common.testing_pg import outbox_database

SCHEMA = "notification"


@pytest.fixture(scope="module")
def pg_url() -> Iterator[str]:
    with outbox_database([SCHEMA], inbox=True) as url:
        yield url


@pytest.fixture
async def db(pg_url: str) -> AsyncIterator[Database]:
    database = Database(pg_url)
    async with database.session() as session:
        await session.execute(text("CREATE TABLE IF NOT EXISTS effects (event_id uuid, note text)"))
        await session.execute(text("TRUNCATE effects, inbox"))
    yield database
    await database.dispose()


@dataclass
class Dead:
    sent: list[tuple[str, bytes, dict[str, object]]] = field(default_factory=list)
    fail: bool = False

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None:
        if self.fail:
            raise RuntimeError("kafka down")
        self.sent.append((topic, key, json.loads(value)))


def event(event_type: str = "demo.ping", event_id: uuid.UUID | None = None) -> Message:
    envelope = {
        "event_id": str(event_id or uuid.uuid4()),
        "event_type": event_type,
        "occurred_at": "2026-10-06T00:00:00+00:00",
        "tenant_id": TENANT,
        "actor": "user-1",
        "schema_version": 1,
        "payload": {"n": 1},
    }
    return Message("wms.notification.commands", b"k", json.dumps(envelope).encode(), {})


async def record_effect(session: AsyncSession, envelope: Envelope) -> None:
    await session.execute(
        text("INSERT INTO effects (event_id, note) VALUES (:id, 'done')"), {"id": envelope.event_id}
    )


async def count(db: Database, table: str) -> int:
    async with db.session() as session:
        return int((await session.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one())  # noqa: S608


async def no_sleep(_: float) -> None:
    return None


def processor(db: Database, dead: Dead, handler=record_effect, **kw) -> EventProcessor:  # type: ignore[no-untyped-def]
    return EventProcessor(
        db,
        consumer="test",
        handlers={"demo.ping": handler},
        dead_letter=dead,
        sleep=no_sleep,
        **kw,
    )


def test_envelope_parsing() -> None:
    parsed = parse_envelope(event().value)
    assert parsed.event_type == "demo.ping" and str(parsed.tenant_id) == TENANT and parsed.payload == {"n": 1}
    for raw in (b"not json", b"{}", b'{"event_id": "nope"}'):
        with pytest.raises(InvalidEnvelope):
            parse_envelope(raw)


async def test_an_event_is_handled_once_even_when_delivered_twice(db: Database) -> None:
    dead = Dead()
    message = event()
    p = processor(db, dead)

    assert (await p.process(message)).status == "handled"
    assert (await p.process(message)).status == "duplicate"

    assert await count(db, "effects") == 1 and await count(db, "inbox") == 1


async def test_unknown_event_types_are_ignored_not_parked(db: Database) -> None:
    dead = Dead()
    outcome = await processor(db, dead).process(event("someone.else"))
    assert outcome.status == "ignored" and dead.sent == [] and await count(db, "inbox") == 0


async def test_a_failing_handler_leaves_no_trace_and_is_retried_then_dead_lettered(db: Database) -> None:
    dead = Dead()
    calls = 0
    hooks: list[str] = []

    async def broken(session: AsyncSession, envelope: Envelope) -> None:
        nonlocal calls
        calls += 1
        await record_effect(session, envelope)  # must be rolled back with the failure
        raise RuntimeError("smtp refused")

    async def on_dead(session: AsyncSession, envelope: Envelope, error: str) -> None:
        hooks.append(error)

    p = processor(db, dead, broken, max_attempts=3, on_dead_letter=on_dead)
    message = event()

    outcome = await p.process(message)

    assert outcome.status == "dead_lettered" and calls == 3
    assert await count(db, "effects") == 0 and await count(db, "inbox") == 0
    topic, key, record = dead.sent[0]
    assert topic == "wms.dead-letter" and key == b"wms.notification.commands"
    assert record["event_type"] == "demo.ping" and record["attempts"] == 3
    assert "smtp refused" in str(record["error"]) and hooks and "smtp refused" in hooks[0]


async def test_a_handler_that_recovers_is_not_dead_lettered(db: Database) -> None:
    dead = Dead()
    calls = 0

    async def flaky(session: AsyncSession, envelope: Envelope) -> None:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise RuntimeError("temporary")
        await record_effect(session, envelope)

    outcome = await processor(db, dead, flaky, max_attempts=5).process(event())
    assert outcome.status == "handled" and calls == 3 and dead.sent == []


async def test_an_unparseable_message_is_parked(db: Database) -> None:
    dead = Dead()
    outcome = await processor(db, dead).process(Message("wms.notification.commands", None, b"garbage", {}))
    assert outcome.status == "dead_lettered"
    assert dead.sent[0][2]["raw"] == "garbage" and dead.sent[0][2]["event_id"] is None


async def test_if_the_dead_letter_topic_is_unreachable_the_error_propagates(db: Database) -> None:
    async def broken(session: AsyncSession, envelope: Envelope) -> None:
        raise RuntimeError("nope")

    p = processor(db, Dead(fail=True), broken, max_attempts=1)
    with pytest.raises(RuntimeError, match="kafka down"):  # offset is not committed: redelivery
        await p.process(event())


@dataclass
class FakeSource:
    queue: deque[Message] = field(default_factory=deque)
    commits: int = 0

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def next(self, timeout_s: float) -> Message | None:
        if self.queue:
            return self.queue.popleft()
        await asyncio.sleep(0.01)
        return None

    async def commit(self) -> None:
        self.commits += 1


async def test_the_runner_processes_commits_and_survives_a_failure(db: Database) -> None:
    source = FakeSource(deque([event(), event()]))
    runner = ConsumerRunner(source, processor(db, Dead()), poll_timeout_s=0.01)
    task = asyncio.create_task(runner.run())
    for _ in range(100):
        if source.commits == 2:
            break
        await asyncio.sleep(0.02)
    await runner.probe()
    runner.stop()
    await asyncio.wait_for(task, 2)

    assert source.commits == 2 and runner.counts == {"handled": 2}
    assert await count(db, "effects") == 2


async def test_a_loop_error_is_reported_by_the_probe_and_the_message_is_not_committed(db: Database) -> None:
    class Boom:
        async def process(self, message: Message) -> object:
            raise RuntimeError("db down")

    source = FakeSource(deque([event()]))
    runner = ConsumerRunner(source, Boom(), poll_timeout_s=0.01)  # type: ignore[arg-type]
    task = asyncio.create_task(runner.run())
    await asyncio.sleep(0.2)
    runner.stop()
    await asyncio.wait_for(task, 3)

    assert source.commits == 0
    with pytest.raises(RuntimeError, match="db down"):
        await runner.probe()
