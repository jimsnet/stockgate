"""ASGI entrypoint: ``uvicorn wms_inventory.main:create --factory``."""

from __future__ import annotations

import asyncio
import contextlib

from fastapi import FastAPI
from wms_common.app import create_app
from wms_common.consumer import ConsumerRunner, EventProcessor
from wms_common.context import AppContext
from wms_common.kafka import KafkaPublisher, KafkaSource, Publisher, Source

from . import __version__
from .replica import CATALOG_TOPIC, catalog_handlers
from .routes import router
from .settings import CATALOG_GROUP, Settings
from .stock import router as stock_router
from .transactions import router as transactions_router


def create(
    settings: Settings | None = None,
    *,
    source: Source | None = None,
    dead_letter: Publisher | None = None,
) -> FastAPI:
    """Collaborators are injectable so tests run the real consumer without Kafka."""
    settings = settings or Settings()
    running: dict[str, object] = {}

    async def on_startup(ctx: AppContext) -> None:
        if not settings.consumer_enabled:
            return
        assert ctx.db is not None
        the_dead = dead_letter or KafkaPublisher(settings.kafka_bootstrap_servers, client_id="svc-inventory")
        the_source = source or KafkaSource(
            settings.kafka_bootstrap_servers,
            topics=[CATALOG_TOPIC],
            group_id=CATALOG_GROUP,
            client_id="svc-inventory",
        )
        await the_dead.start()
        await the_source.start()
        processor = EventProcessor(
            ctx.db,
            consumer="inventory-catalog",
            handlers=catalog_handlers(),
            dead_letter=the_dead,
            max_attempts=settings.consumer_max_attempts,
        )
        runner = ConsumerRunner(the_source, processor)
        ctx.health.add("catalog-consumer", runner.probe)
        running.update(runner=runner, source=the_source, dead=the_dead)
        running["task"] = asyncio.create_task(runner.run(), name="inventory-catalog-consumer")

    async def on_shutdown(_ctx: AppContext) -> None:
        runner = running.get("runner")
        task = running.get("task")
        if isinstance(runner, ConsumerRunner):
            runner.stop()
        if isinstance(task, asyncio.Task):
            try:
                await asyncio.wait_for(task, 10)
            except TimeoutError:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        for name in ("source", "dead"):
            part = running.get(name)
            if part is not None:
                await part.stop()  # type: ignore[attr-defined]

    return create_app(
        settings,
        title="Inventory service",
        version=__version__,
        routers=[router, transactions_router, stock_router],
        on_startup=on_startup,
        on_shutdown=on_shutdown,
    )
