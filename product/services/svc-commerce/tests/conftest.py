"""Integration tests use a throw-away Postgres with the real migrations (wms_common.testing_pg)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from wms_common.db import Database
from wms_common.testing import Keys, install_test_context, make_settings
from wms_common.testing_pg import migrated_database, truncate

from wms_commerce.einvoice import EInvoiceKit, command_handlers
from wms_commerce.main import create
from wms_commerce.settings import Settings

from .helpers import Env, FakePortal, FakeSecrets

SERVICE_ROOT = Path(__file__).resolve().parents[1]

TABLES = [
    "commerce.people",
    "commerce.einvoice_deliveries",
    "commerce.einvoice_settings",
    "commerce.sales_invoice_lines",
    "commerce.sales_invoices",
    "commerce.dispatch_lines",
    "commerce.dispatches",
    "commerce.customer_order_lines",
    "commerce.customer_orders",
    "commerce.payment_allocations",
    "commerce.payments",
    "commerce.supplier_bill_lines",
    "commerce.supplier_bills",
    "commerce.purchase_order_lines",
    "commerce.purchase_orders",
    "commerce.document_history",
    "commerce.tax_rates",
    "commerce.tax_categories",
    "commerce.tax_components",
    "commerce.tax_regions",
    "commerce.tax_regimes",
    "commerce.settings",
    "commerce.tenant_profile",
    "commerce.facilities",
    "commerce.customers",
    "commerce.suppliers",
    "commerce.skus",
    "commerce.uoms",
    "commerce.code_counters",
    "commerce.inbox",
    "commerce.outbox",
]


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with migrated_database(SERVICE_ROOT, "commerce") as url:
        yield url


@pytest.fixture
def clean_db(pg_url: str) -> str:
    truncate(pg_url, TABLES)
    return pg_url


@pytest.fixture
async def env(clean_db: str) -> AsyncIterator[Env]:
    keys = Keys()
    db = Database(clean_db)
    settings = make_settings(Settings, consumer_enabled=False, einvoice_consumer_enabled=False)
    assert isinstance(settings, Settings)
    portal, secrets = FakePortal(), FakeSecrets()
    kit = EInvoiceKit(factory=portal.factory, secrets=secrets, db=db)
    app = create(settings, einvoice_kit=kit)
    http = install_test_context(app, settings, keys, db=db)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        environment = Env(client, db, keys, portal=portal, secrets=secrets)
        environment.handlers.update(command_handlers(kit))
        await environment.seed_catalog()
        yield environment
    await db.dispose()
    await http.aclose()
