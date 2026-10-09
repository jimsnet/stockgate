"""ASGI entrypoint: ``uvicorn wms_workflow.main:create --factory``."""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import FastAPI
from wms_common.app import create_app
from wms_common.consumers import Consumers, ConsumerSpec
from wms_common.context import AppContext
from wms_common.kafka import Publisher, Source

from . import __version__, customer_orders, dispatches, purchase_orders
from .corrections import router as corrections_router
from .insights import router as insights_router
from .inspections import router as inspections_router
from .inspector_insights import router as inspector_insights_router
from .inventory_events import INVENTORY_TOPIC, inventory_handlers
from .issues import router as issues_router
from .numbering import router as numbering_router
from .production_insights import router as production_insights_router
from .receipts import router as receipts_router
from .recipes import router as recipes_router
from .replica import CATALOG_TOPIC, catalog_handlers
from .routes import router
from .scans import router as scans_router
from .settings import CATALOG_GROUP, COMMERCE_GROUP, INVENTORY_GROUP, Settings
from .sweeper import Sweeper
from .tenant_settings import router as tenant_settings_router
from .transfer_routes import router as transfer_routes_router
from .transfers import router as transfers_router
from .wastage import router as wastage_router


def create(
    settings: Settings | None = None,
    *,
    sources: Mapping[str, Source] | None = None,
    dead_letter: Publisher | None = None,
) -> FastAPI:
    """Collaborators are injectable so tests run the real consumers without Kafka."""
    settings = settings or Settings()
    commerce_handlers = {**purchase_orders.commerce_handlers(), **customer_orders.commerce_handlers()}
    consumers = Consumers(
        specs=[
            ConsumerSpec("workflow-catalog", [CATALOG_TOPIC], CATALOG_GROUP, catalog_handlers()),
            ConsumerSpec("workflow-inventory", [INVENTORY_TOPIC], INVENTORY_GROUP, inventory_handlers()),
            ConsumerSpec(
                "workflow-commerce", [purchase_orders.COMMERCE_TOPIC], COMMERCE_GROUP, commerce_handlers
            ),
        ],
        bootstrap_servers=settings.kafka_bootstrap_servers,
        client_id="svc-workflow",
        max_attempts=settings.consumer_max_attempts,
        sources=sources or {},
        dead_letter=dead_letter,
    )
    sweeper = Sweeper(settings.sweeper_interval_s)

    async def on_startup(ctx: AppContext) -> None:
        if settings.consumer_enabled:
            await consumers.start(ctx)
        if settings.sweeper_enabled:
            sweeper.start(ctx)

    async def on_shutdown(_ctx: AppContext) -> None:
        await sweeper.stop()
        await consumers.stop()

    return create_app(
        settings,
        title="Workflow service",
        version=__version__,
        routers=[
            router,
            tenant_settings_router,
            numbering_router,
            receipts_router,
            purchase_orders.router,
            customer_orders.router,
            dispatches.router,
            inspections_router,
            issues_router,
            recipes_router,
            transfer_routes_router,
            transfers_router,
            corrections_router,
            scans_router,
            wastage_router,
            insights_router,
            production_insights_router,
            inspector_insights_router,
        ],
        on_startup=on_startup,
        on_shutdown=on_shutdown,
    )
