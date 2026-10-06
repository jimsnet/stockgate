"""Kafka access shared by the relay worker and event-consuming services (needs the ``kafka`` extra).

Only this module imports ``aiokafka``, lazily, so services that never touch Kafka do not need it installed.
Everything else depends on the small protocols below, which tests replace with in-memory fakes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

Headers = Sequence[tuple[str, bytes]]


class PublishError(Exception):
    """A message could not be delivered.

    ``permanent`` means retrying the same message will never work (too large, unknown topic). Anything else
    (broker down, timeout) is worth retrying indefinitely.
    """

    def __init__(self, message: str, *, permanent: bool) -> None:
        super().__init__(message)
        self.permanent = permanent


class Publisher(Protocol):
    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None:
        """Deliver one message and wait for the broker's acknowledgement. Raises ``PublishError``."""
        ...


@dataclass(frozen=True)
class Message:
    topic: str
    key: bytes | None
    value: bytes
    headers: dict[str, str]
    partition: int = 0
    offset: int = 0


class Source(Protocol):
    """A consumer-group subscription with manual offset commits."""

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def next(self, timeout_s: float) -> Message | None:
        """The next message, or ``None`` if nothing arrived within ``timeout_s``."""
        ...

    async def commit(self) -> None:
        """Mark everything returned so far as processed."""
        ...


class KafkaPublisher:
    """Idempotent, fully acknowledged producer (``acks=all``): no duplicates from producer retries."""

    def __init__(self, bootstrap_servers: str, *, client_id: str, request_timeout_ms: int = 15000) -> None:
        from aiokafka import AIOKafkaProducer

        self._producer = AIOKafkaProducer(
            bootstrap_servers=bootstrap_servers,
            acks="all",
            enable_idempotence=True,
            linger_ms=5,
            request_timeout_ms=request_timeout_ms,
            client_id=client_id,
        )

    async def start(self) -> None:
        await self._producer.start()

    async def stop(self) -> None:
        await self._producer.stop()

    async def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None:
        from aiokafka.errors import KafkaError, UnknownTopicOrPartitionError

        try:
            await self._producer.send_and_wait(topic, value=value, key=key, headers=list(headers))
        except UnknownTopicOrPartitionError as exc:
            # Topic auto-creation is off (infra/kafka/topics.txt is the catalog): waiting will not create it.
            raise PublishError(f"unknown topic {topic}", permanent=True) from exc
        except KafkaError as exc:
            raise PublishError(f"{type(exc).__name__}: {exc}", permanent=not exc.retriable) from exc


class KafkaSource:
    def __init__(
        self, bootstrap_servers: str, *, topics: Sequence[str], group_id: str, client_id: str
    ) -> None:
        from aiokafka import AIOKafkaConsumer

        self._consumer = AIOKafkaConsumer(
            *topics,
            bootstrap_servers=bootstrap_servers,
            group_id=group_id,
            client_id=client_id,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
            isolation_level="read_committed",
        )

    async def start(self) -> None:
        await self._consumer.start()

    async def stop(self) -> None:
        await self._consumer.stop()

    async def next(self, timeout_s: float) -> Message | None:
        batches = await self._consumer.getmany(timeout_ms=int(timeout_s * 1000), max_records=1)
        for records in batches.values():
            for record in records:
                headers = {k: v.decode("utf-8", "replace") for k, v in (record.headers or [])}
                return Message(
                    topic=record.topic,
                    key=record.key,
                    value=record.value or b"",
                    headers=headers,
                    partition=record.partition,
                    offset=record.offset,
                )
        return None

    async def commit(self) -> None:
        await self._consumer.commit()
