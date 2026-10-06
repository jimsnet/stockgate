"""ASGI entrypoint: ``uvicorn wms_worker.main:create --factory``.

The worker has no business API. It runs under the same app factory as the services so it gets the same
secret loading, logging, health endpoints and telemetry; the relay loop is started in the lifespan.
"""

from __future__ import annotations

import asyncio
import contextlib

from fastapi import FastAPI
from wms_common.app import create_app
from wms_common.context import AppContext
from wms_common.kafka import KafkaPublisher, Publisher

from . import __version__
from .runner import RelayRunner
from .settings import Settings


def create(settings: Settings | None = None, publisher: Publisher | None = None) -> FastAPI:
    settings = settings or Settings()
    kafka: Publisher = publisher or KafkaPublisher(settings.kafka_bootstrap_servers, client_id="wms-worker")
    state: dict[str, asyncio.Task[None] | RelayRunner] = {}

    async def on_startup(ctx: AppContext) -> None:
        assert ctx.db is not None
        await kafka.start()
        runner = RelayRunner(ctx.db, kafka, settings)
        ctx.health.add("relay", runner.probe)
        state["runner"] = runner
        state["task"] = asyncio.create_task(runner.run(), name="outbox-relay")

    async def on_shutdown(_ctx: AppContext) -> None:
        runner = state.get("runner")
        task = state.get("task")
        if isinstance(runner, RelayRunner):
            runner.stop()
        if isinstance(task, asyncio.Task):
            try:
                await asyncio.wait_for(task, 10)
            except TimeoutError:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        await kafka.stop()

    return create_app(
        settings,
        title="Worker",
        version=__version__,
        uses_db=True,
        on_startup=on_startup,
        on_shutdown=on_shutdown,
    )
