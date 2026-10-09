"""ASGI entrypoint: ``uvicorn wms_catalog.main:create --factory``."""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import FastAPI
from wms_common.app import create_app
from wms_common.consumers import Consumers, ConsumerSpec
from wms_common.context import AppContext
from wms_common.kafka import Publisher, Source

from . import __version__
from .routes import router
from .settings import Settings
from .stock_positions import INVENTORY_GROUP, INVENTORY_TOPIC, inventory_handlers


def create(
    settings: Settings | None = None,
    *,
    sources: Mapping[str, Source] | None = None,
    dead_letter: Publisher | None = None,
) -> FastAPI:
    settings = settings or Settings()
    consumers = Consumers(
        specs=[ConsumerSpec("catalog-inventory", [INVENTORY_TOPIC], INVENTORY_GROUP, inventory_handlers())],
        bootstrap_servers=settings.kafka_bootstrap_servers,
        client_id="svc-catalog",
        max_attempts=settings.consumer_max_attempts,
        sources=sources or {},
        dead_letter=dead_letter,
    )

    async def on_startup(ctx: AppContext) -> None:
        if settings.consumer_enabled:
            await consumers.start(ctx)

    async def on_shutdown(_ctx: AppContext) -> None:
        await consumers.stop()

    return create_app(
        settings,
        title="Catalog service",
        version=__version__,
        routers=[router],
        on_startup=on_startup,
        on_shutdown=on_shutdown,
    )
