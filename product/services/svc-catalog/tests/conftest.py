"""Integration tests use a throw-away Postgres with the real migrations (wms_common.testing_pg)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from helpers import Env
from wms_common.db import Database
from wms_common.testing import Keys, install_test_context, make_settings
from wms_common.testing_pg import migrated_database, truncate

from wms_catalog.main import create
from wms_catalog.settings import Settings

SERVICE_ROOT = Path(__file__).resolve().parents[1]

TABLES = [
    "catalog.stock_positions",
    "catalog.inbox",
    "catalog.customers",
    "catalog.suppliers",
    "catalog.skus",
    "catalog.uoms",
    "catalog.stores",
    "catalog.store_kinds",
    "catalog.departments",
    "catalog.facilities",
    "catalog.tenant_defaults",
    "catalog.outbox",
]


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with migrated_database(SERVICE_ROOT, "catalog") as url:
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
        yield Env(client, db, keys)
    await db.dispose()
    await http.aclose()
