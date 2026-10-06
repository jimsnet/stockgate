"""Integration tests use a throw-away Postgres with the real migrations (wms_common.testing_pg)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from wms_common.db import Database
from wms_common.testing import Keys, install_test_context, make_settings
from wms_common.testing_pg import migrated_database, truncate

from wms_qr.main import create
from wms_qr.settings import Settings

from .helpers import Env

SERVICE_ROOT = Path(__file__).resolve().parents[1]
TABLES = [
    "qr.supplier_codes",
    "qr.label_prints",
    "qr.documents",
    "qr.transit",
    "qr.reservations",
    "qr.holdings",
    "qr.stock_codes",
    "qr.stores",
    "qr.facilities",
    "qr.skus",
    "qr.inbox",
    "qr.outbox",
]


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with migrated_database(SERVICE_ROOT, "qr") as url:
        yield url


@pytest.fixture
async def env(pg_url: str) -> AsyncIterator[Env]:
    truncate(pg_url, TABLES)
    keys = Keys()
    db = Database(pg_url)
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
