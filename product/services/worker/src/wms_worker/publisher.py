"""The relay's view of Kafka: one narrow interface, one real implementation (aiokafka)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

Headers = Sequence[tuple[str, bytes]]


class PublishError(Exception):
    """A message could not be delivered.

    ``permanent`` means retrying the same message will never work (too large, unknown topic): the relay
    counts those attempts and eventually dead-letters the row. Anything else (broker down, timeout) is
    retried forever with backoff and does not count.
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


class KafkaPublisher:
    """Idempotent, fully acknowledged producer (``acks=all``): no duplicates from producer retries."""

    def __init__(self, bootstrap_servers: str, *, request_timeout_ms: int = 15000) -> None:
        from aiokafka import AIOKafkaProducer

        self._producer = AIOKafkaProducer(
            bootstrap_servers=bootstrap_servers,
            acks="all",
            enable_idempotence=True,
            linger_ms=5,
            request_timeout_ms=request_timeout_ms,
            client_id="wms-worker",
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
            # Topic auto-creation is off (topics.txt is the catalog): waiting will not create it.
            raise PublishError(f"unknown topic {topic}", permanent=True) from exc
        except KafkaError as exc:
            raise PublishError(f"{type(exc).__name__}: {exc}", permanent=not exc.retriable) from exc
