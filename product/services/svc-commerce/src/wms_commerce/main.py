"""ASGI entrypoint: ``uvicorn wms_commerce.main:create --factory``."""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import FastAPI
from wms_common.app import create_app
from wms_common.consumers import Consumers, ConsumerSpec
from wms_common.context import AppContext
from wms_common.kafka import Publisher, Source

from . import __version__, customer_orders, purchase_orders, sales_invoices
from .bills import router as bills_router
from .exports import router as exports_router
from .payments import router as payments_router
from .replica import CATALOG_TOPIC, PLATFORM_TOPIC, catalog_handlers, platform_handlers
from .routes import router
from .settings import CATALOG_GROUP, PLATFORM_GROUP, WORKFLOW_GROUP, WORKFLOW_TOPIC, Settings
from .tax import router as tax_router
from .tenant_settings import router as settings_router


def create(
    settings: Settings | None = None,
    *,
    sources: Mapping[str, Source] | None = None,
    dead_letter: Publisher | None = None,
) -> FastAPI:
    """Collaborators are injectable so tests run the real consumers without Kafka."""
    settings = settings or Settings()
    workflow_handlers = {**purchase_orders.workflow_handlers(), **customer_orders.workflow_handlers()}
    consumers = Consumers(
        specs=[
            ConsumerSpec("commerce-catalog", [CATALOG_TOPIC], CATALOG_GROUP, catalog_handlers()),
            ConsumerSpec("commerce-platform", [PLATFORM_TOPIC], PLATFORM_GROUP, platform_handlers()),
            ConsumerSpec("commerce-workflow", [WORKFLOW_TOPIC], WORKFLOW_GROUP, workflow_handlers),
        ],
        bootstrap_servers=settings.kafka_bootstrap_servers,
        client_id="svc-commerce",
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
        title="Commerce service",
        version=__version__,
        routers=[
            router,
            settings_router,
            tax_router,
            purchase_orders.router,
            bills_router,
            payments_router,
            customer_orders.router,
            sales_invoices.router,
            exports_router,
        ],
        on_startup=on_startup,
        on_shutdown=on_shutdown,
    )
