"""ASGI entrypoint: ``uvicorn wms_inventory.main:create --factory``."""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import FastAPI
from wms_common.app import create_app
from wms_common.consumers import Consumers, ConsumerSpec
from wms_common.context import AppContext
from wms_common.kafka import Publisher, Source

from . import __version__
from .facility_insights import router as facility_insights_router
from .insights import router as insights_router
from .numbering import router as numbering_router
from .replica import CATALOG_TOPIC, catalog_handlers
from .routes import router
from .settings import CATALOG_GROUP, WORKFLOW_GROUP, Settings
from .stock import router as stock_router
from .trace import router as trace_router
from .transactions import router as transactions_router
from .workflow_requests import WORKFLOW_TOPIC, workflow_handlers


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
            ConsumerSpec("inventory-catalog", [CATALOG_TOPIC], CATALOG_GROUP, catalog_handlers()),
            ConsumerSpec("inventory-workflow", [WORKFLOW_TOPIC], WORKFLOW_GROUP, workflow_handlers()),
        ],
        bootstrap_servers=settings.kafka_bootstrap_servers,
        client_id="svc-inventory",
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
        title="Inventory service",
        version=__version__,
        routers=[
            router,
            transactions_router,
            stock_router,
            trace_router,
            numbering_router,
            insights_router,
            facility_insights_router,
        ],
        on_startup=on_startup,
        on_shutdown=on_shutdown,
    )
