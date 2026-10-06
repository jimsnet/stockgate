"""ASGI entrypoint: ``uvicorn wms_qr.main:create --factory``."""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import FastAPI
from wms_common.app import create_app
from wms_common.consumers import Consumers, ConsumerSpec
from wms_common.context import AppContext
from wms_common.kafka import Publisher, Source

from . import __version__
from .labels import router as labels_router
from .projection import (
    CATALOG_TOPIC,
    INVENTORY_TOPIC,
    WORKFLOW_TOPIC,
    catalog_handlers,
    inventory_handlers,
    workflow_handlers,
)
from .resolve import router as resolve_router
from .routes import router
from .settings import CATALOG_GROUP, INVENTORY_GROUP, WORKFLOW_GROUP, Settings


def create(
    settings: Settings | None = None,
    *,
    sources: Mapping[str, Source] | None = None,
    dead_letter: Publisher | None = None,
) -> FastAPI:
    """Collaborators are injectable so tests run the real consumers without Kafka."""
    settings = settings or Settings()
    consumers = Consumers(
        specs=[
            ConsumerSpec("qr-catalog", [CATALOG_TOPIC], CATALOG_GROUP, catalog_handlers()),
            ConsumerSpec("qr-inventory", [INVENTORY_TOPIC], INVENTORY_GROUP, inventory_handlers()),
            ConsumerSpec("qr-workflow", [WORKFLOW_TOPIC], WORKFLOW_GROUP, workflow_handlers()),
        ],
        bootstrap_servers=settings.kafka_bootstrap_servers,
        client_id="svc-qr",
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
        title="QR service",
        version=__version__,
        routers=[router, resolve_router, labels_router],
        on_startup=on_startup,
        on_shutdown=on_shutdown,
    )
