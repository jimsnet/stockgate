"""Integration tests use a throw-away Postgres with the real migrations (wms_common.testing_pg)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from wms_common.db import Database
from wms_common.testing import Keys, install_test_context, make_settings
from wms_common.testing_pg import migrated_database, truncate

from wms_workflow.main import create
from wms_workflow.settings import Settings

from .helpers import Env

SERVICE_ROOT = Path(__file__).resolve().parents[1]

TABLES = [
    "workflow.scan_log",
    "workflow.settings",
    "workflow.people",
    "workflow.correction_lines",
    "workflow.corrections",
    "workflow.numbering",
    "workflow.inspection_decisions",
    "workflow.transfer_transit",
    "workflow.transfer_lines",
    "workflow.transfers",
    "workflow.transfer_routes",
    "workflow.dispatch_items",
    "workflow.dispatch_allocations",
    "workflow.dispatch_lines",
    "workflow.dispatches",
    "workflow.order_reservations",
    "workflow.customer_order_lines",
    "workflow.customer_orders",
    "workflow.recipe_lines",
    "workflow.recipes",
    "workflow.issue_outputs",
    "workflow.issue_consumptions",
    "workflow.issue_reservations",
    "workflow.issue_lines",
    "workflow.issues",
    "workflow.inspection_lines",
    "workflow.inspections",
    "workflow.receipt_lines",
    "workflow.receipts",
    "workflow.purchase_order_lines",
    "workflow.purchase_orders",
    "workflow.suppliers",
    "workflow.code_counters",
    "workflow.skus",
    "workflow.uoms",
    "workflow.facilities",
    "workflow.stores",
    "workflow.inbox",
    "workflow.outbox",
]


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with migrated_database(SERVICE_ROOT, "workflow") as url:
        yield url


@pytest.fixture
def clean_db(pg_url: str) -> str:
    truncate(pg_url, TABLES)
    return pg_url


@pytest.fixture
async def env(clean_db: str) -> AsyncIterator[Env]:
    keys = Keys()
    db = Database(clean_db)
    settings = make_settings(Settings, consumer_enabled=False, sweeper_enabled=False)
    assert isinstance(settings, Settings)
    app = create(settings)
    http = install_test_context(app, settings, keys, db=db)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        environment = Env(client, db, keys)
        await environment.seed_catalog()
        yield environment
    await db.dispose()
    await http.aclose()
