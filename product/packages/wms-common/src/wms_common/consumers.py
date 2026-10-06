"""Running a service's event consumers inside its FastAPI lifespan (needs the ``kafka`` extra).

A service declares one ``ConsumerSpec`` per subscription (own consumer group and inbox name), and calls
``Consumers.start`` / ``Consumers.stop`` from its startup and shutdown hooks. Each consumer gets its own
loop, health check and dead-letter path, so a slow or failing subscription never holds up another one.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from .consumer import ConsumerRunner, EventProcessor, FailureHook, Handler
from .context import AppContext
from .kafka import KafkaPublisher, KafkaSource, Publisher, Source


@dataclass(frozen=True)
class ConsumerSpec:
    name: str  # inbox consumer name, health check name and task name
    topics: Sequence[str]
    group_id: str  # naming: wms.<service>.<purpose>
    handlers: Mapping[str, Handler]
    on_dead_letter: FailureHook | None = None


@dataclass
class Consumers:
    """Collaborators are injectable: tests pass in-memory ``sources`` (by spec name) and ``dead_letter``."""

    specs: Sequence[ConsumerSpec]
    bootstrap_servers: str
    client_id: str
    max_attempts: int = 5
    sources: Mapping[str, Source] = field(default_factory=dict)
    dead_letter: Publisher | None = None
    runners: dict[str, ConsumerRunner] = field(default_factory=dict)
    _tasks: list[asyncio.Task[None]] = field(default_factory=list)
    _parts: list[Source | Publisher] = field(default_factory=list)

    async def start(self, ctx: AppContext) -> None:
        assert ctx.db is not None
        dead = self.dead_letter or KafkaPublisher(self.bootstrap_servers, client_id=self.client_id)
        await dead.start()
        self._parts.append(dead)
        for spec in self.specs:
            source = self.sources.get(spec.name) or KafkaSource(
                self.bootstrap_servers, topics=spec.topics, group_id=spec.group_id, client_id=self.client_id
            )
            await source.start()
            self._parts.append(source)
            processor = EventProcessor(
                ctx.db,
                consumer=spec.name,
                handlers=spec.handlers,
                dead_letter=dead,
                on_dead_letter=spec.on_dead_letter,
                max_attempts=self.max_attempts,
            )
            runner = ConsumerRunner(source, processor)
            self.runners[spec.name] = runner
            ctx.health.add(f"{spec.name}-consumer", runner.probe)
            self._tasks.append(asyncio.create_task(runner.run(), name=f"{spec.name}-consumer"))

    async def stop(self) -> None:
        for runner in self.runners.values():
            runner.stop()
        for task in self._tasks:
            try:
                await asyncio.wait_for(task, 10)
            except TimeoutError:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        # sources first, the shared dead-letter publisher last
        for part in reversed(self._parts):
            await part.stop()
        self._tasks.clear()
        self._parts.clear()
