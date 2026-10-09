"""Integration tests use a throw-away Postgres with the real migrations (wms_common.testing_pg)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from wms_common.db import Database
from wms_common.testing import Keys, install_test_context, make_settings
from wms_common.testing_pg import migrated_database, truncate

from wms_inventory.main import create
from wms_inventory.settings import Settings

from .helpers import Env

SERVICE_ROOT = Path(__file__).resolve().parents[1]

TABLES = [
    "inventory.numbering",
    "inventory.supplier_codes",
    "inventory.dispatch_lines",
    "inventory.transit",
    "inventory.reservations",
    "inventory.ledger_entries",
    "inventory.holdings",
    "inventory.stock_items",
    "inventory.packs",
    "inventory.transactions",
    "inventory.code_counters",
    "inventory.skus",
    "inventory.uoms",
    "inventory.facilities",
    "inventory.stores",
    "inventory.inbox",
    "inventory.outbox",
]


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with migrated_database(SERVICE_ROOT, "inventory") as url:
        yield url


@pytest.fixture
def clean_db(pg_url: str) -> str:
    truncate(pg_url, TABLES)
    return pg_url


@pytest.fixture
async def env(clean_db: str) -> AsyncIterator[Env]:
    keys = Keys()
    db = Database(clean_db)
    settings = make_settings(Settings, consumer_enabled=False)
    assert isinstance(settings, Settings)
    app = create(settings)
    http = install_test_context(app, settings, keys, db=db)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        environment = Env(client, db, keys)
        await environment.seed_catalog()
        yield environment
    await db.dispose()
    await http.aclose()
