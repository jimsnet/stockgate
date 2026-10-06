"""Idempotent event consumption (ADR-008): the receiving half of the transactional outbox.

* Each service that consumes owns an ``inbox`` table (``create_inbox_table``). A handler runs in the SAME
  database transaction as the inbox insert, so a redelivered event is skipped and a handler's database
  effects are never applied twice. External side effects (an e-mail) can still repeat after a crash, which
  is the usual at-least-once trade-off.
* A message is committed to Kafka only after it was handled, skipped, or dead-lettered.
* A handler that keeps failing is retried with backoff, then copied to ``wms.dead-letter`` with the error, so
  one bad event never blocks the partition forever.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .db import Database
from .kafka import Message, Publisher, PublishError, Source

logger = logging.getLogger(__name__)

DEAD_LETTER_TOPIC = "wms.dead-letter"


class InvalidEnvelope(ValueError):
    pass


class Unprocessable(Exception):  # noqa: N818 - reads better at the raise site
    """Raised by a handler when retrying cannot help (bad payload): the event is dead-lettered at once."""


@dataclass(frozen=True)
class Envelope:
    event_id: UUID
    event_type: str
    occurred_at: str
    tenant_id: UUID
    actor: str | None
    schema_version: int
    payload: dict[str, Any]


def parse_envelope(raw: bytes) -> Envelope:
    try:
        data = json.loads(raw)
        return Envelope(
            event_id=UUID(data["event_id"]),
            event_type=str(data["event_type"]),
            occurred_at=str(data["occurred_at"]),
            tenant_id=UUID(data["tenant_id"]),
            actor=data.get("actor"),
            schema_version=int(data.get("schema_version", 1)),
            payload=dict(data.get("payload") or {}),
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise InvalidEnvelope(str(exc)) from exc


Handler = Callable[[AsyncSession, Envelope], Awaitable[None]]
FailureHook = Callable[[AsyncSession, Envelope, str], Awaitable[None]]


def create_inbox_table(op: Any, schema: str) -> None:
    """Use inside an Alembic ``upgrade()`` of any service that consumes events."""
    op.execute(
        f"""
        CREATE TABLE {schema}.inbox (
            consumer     text        NOT NULL,
            event_id     uuid        NOT NULL,
            event_type   text        NOT NULL,
            processed_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (consumer, event_id)
        )
        """
    )


def drop_inbox_table(op: Any, schema: str) -> None:
    op.execute(f"DROP TABLE IF EXISTS {schema}.inbox")


@dataclass(frozen=True)
class Outcome:
    status: str  # handled | duplicate | ignored | dead_lettered
    detail: str = ""


class EventProcessor:
    def __init__(
        self,
        db: Database,
        *,
        consumer: str,
        handlers: Mapping[str, Handler],
        dead_letter: Publisher,
        on_dead_letter: FailureHook | None = None,
        max_attempts: int = 5,
        backoff_s: float = 0.5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._db = db
        self._consumer = consumer
        self._handlers = dict(handlers)
        self._dead_letter = dead_letter
        self._on_dead_letter = on_dead_letter
        self._max_attempts = max_attempts
        self._backoff_s = backoff_s
        self._sleep = sleep

    async def process(self, message: Message) -> Outcome:
        try:
            envelope = parse_envelope(message.value)
        except InvalidEnvelope as exc:
            # Not ours to interpret and never going to parse: park it for a human, do not block the topic.
            await self._park(message, None, f"invalid envelope: {exc}", attempts=0)
            return Outcome("dead_lettered", "invalid envelope")

        handler = self._handlers.get(envelope.event_type)
        if handler is None:
            return Outcome("ignored", envelope.event_type)

        last_error = ""
        for attempt in range(1, self._max_attempts + 1):
            try:
                async with self._db.session() as session:
                    claimed = await session.execute(
                        text(
                            "INSERT INTO inbox (consumer, event_id, event_type) "
                            "VALUES (:c, :id, :t) ON CONFLICT DO NOTHING"
                        ),
                        {"c": self._consumer, "id": envelope.event_id, "t": envelope.event_type},
                    )
                    if not claimed.rowcount:  # type: ignore[attr-defined]
                        return Outcome("duplicate", str(envelope.event_id))
                    await handler(session, envelope)
                return Outcome("handled", str(envelope.event_id))
            except Unprocessable as exc:
                last_error = f"Unprocessable: {exc}"[:500]
                logger.warning(
                    "handler rejected event", extra={"event_id": str(envelope.event_id), "error": last_error}
                )
                await self._park(message, envelope, last_error, attempts=attempt)
                return Outcome("dead_lettered", last_error)
            except Exception as exc:  # noqa: BLE001 - any handler failure is retried, then parked
                last_error = f"{type(exc).__name__}: {exc}"[:500]
                logger.warning(
                    "handler failed",
                    extra={"event_id": str(envelope.event_id), "attempt": attempt, "error": last_error},
                )
                if attempt < self._max_attempts:
                    await self._sleep(self._backoff_s * 2 ** (attempt - 1))

        await self._park(message, envelope, last_error, attempts=self._max_attempts)
        return Outcome("dead_lettered", last_error)

    async def _park(self, message: Message, envelope: Envelope | None, error: str, *, attempts: int) -> None:
        record = {
            "original_topic": message.topic,
            "key": message.key.decode() if message.key else None,
            "event_id": str(envelope.event_id) if envelope else None,
            "event_type": envelope.event_type if envelope else None,
            "consumer": self._consumer,
            "attempts": attempts,
            "error": error,
            "failed_at": datetime.now(UTC).isoformat(),
            "raw": message.value.decode("utf-8", "replace"),
        }
        await self._dead_letter.publish(
            DEAD_LETTER_TOPIC,
            message.topic.encode(),
            json.dumps(record, separators=(",", ":")).encode(),
            [("consumer", self._consumer.encode())],
        )  # a failure here propagates: the offset stays uncommitted and the message is retried
        logger.error("event dead-lettered", extra={k: v for k, v in record.items() if k != "raw"})
        if envelope is not None and self._on_dead_letter is not None:
            try:
                async with self._db.session() as session:
                    await self._on_dead_letter(session, envelope, error)
            except Exception:  # noqa: BLE001 - bookkeeping must not undo the dead-lettering
                logger.exception("dead-letter hook failed", extra={"event_id": str(envelope.event_id)})


class ConsumerRunner:
    """Pull messages one at a time, process them, commit. Exposes a liveness probe."""

    def __init__(self, source: Source, processor: EventProcessor, *, poll_timeout_s: float = 1.0) -> None:
        self._source = source
        self._processor = processor
        self._poll = poll_timeout_s
        self._stop = asyncio.Event()
        self._last_loop = time.monotonic()
        self.counts: dict[str, int] = {}
        self.last_error: str | None = None

    async def run(self) -> None:
        backoff = 0.0
        while not self._stop.is_set():
            try:
                message = await self._source.next(self._poll)
                self._last_loop = time.monotonic()
                if message is None:
                    continue
                outcome = await self._processor.process(message)
                await self._source.commit()
                self.counts[outcome.status] = self.counts.get(outcome.status, 0) + 1
                self.last_error = None
                backoff = 0.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep the loop alive; the message is redelivered
                self.last_error = f"{type(exc).__name__}: {exc}"[:300]
                logger.exception("consumer loop error")
                backoff = min(max(backoff * 2, 1.0), 30.0)
                try:
                    await asyncio.wait_for(self._stop.wait(), backoff)
                except TimeoutError:
                    pass

    def stop(self) -> None:
        self._stop.set()

    async def probe(self) -> None:
        if time.monotonic() - self._last_loop > 60:
            raise RuntimeError("consumer loop is not polling")
        if self.last_error:
            raise RuntimeError(f"consumer error: {self.last_error}")


__all__ = [
    "DEAD_LETTER_TOPIC",
    "ConsumerRunner",
    "Envelope",
    "EventProcessor",
    "Handler",
    "InvalidEnvelope",
    "Outcome",
    "PublishError",
    "Unprocessable",
    "create_inbox_table",
    "drop_inbox_table",
    "parse_envelope",
]
