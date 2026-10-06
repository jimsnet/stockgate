"""Integration tests use a throw-away Postgres with the real migrations (wms_common.testing_pg)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from wms_common.db import Database
from wms_common.objectstore import MemoryObjectStore
from wms_common.testing import TENANT, Keys, install_test_context, make_settings
from wms_common.testing_pg import migrated_database, truncate

from wms_platform.assets import AssetStore
from wms_platform.main import create
from wms_platform.seed import apply_seed
from wms_platform.settings import SeedSettings, Settings

SERVICE_ROOT = Path(__file__).resolve().parents[1]
OTHER_TENANT = "00000000-0000-4000-8000-000000000002"
BUCKET = "wms-branding"


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with migrated_database(SERVICE_ROOT, "platform") as url:
        yield url


@pytest.fixture
def clean_db(pg_url: str) -> str:
    truncate(
        pg_url,
        [
            "platform.tenant_hosts",
            "platform.themes",
            "platform.tenant_branding",
            "platform.tenants",
            "platform.feature_flags",
            "platform.outbox",
        ],
    )
    return pg_url


def seed_settings(**overrides: Any) -> SeedSettings:
    values: dict[str, Any] = {
        "default_tenant_id": TENANT,
        "default_tenant_slug": "acme",
        "seed_company_name": "Acme Corp",
        "seed_product_name": "Widget Hub",
        "seed_qr_uri_scheme": "wms://",
        "seed_hosts": "localhost, Widgets.Example.com",
    }
    values.update(overrides)
    return SeedSettings(**values)


@dataclass
class Env:
    client: httpx.AsyncClient
    db: Database
    keys: Keys
    store: MemoryObjectStore

    async def seed(self, **overrides: Any) -> dict[str, int]:
        async with self.db.session() as session:
            return await apply_seed(session, seed_settings(**overrides))

    async def sql(self, statement: str, **params: Any) -> None:
        async with self.db.session() as session:
            await session.execute(text(statement), params)

    async def rows(self, statement: str, **params: Any) -> list[dict[str, Any]]:
        async with self.db.session() as session:
            return [dict(row) for row in (await session.execute(text(statement), params)).mappings()]

    def admin(self, **claims: Any) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.keys.token(roles=['tenant_admin'], **claims)}"}


@pytest.fixture
async def env(clean_db: str) -> AsyncIterator[Env]:
    keys = Keys()
    db = Database(clean_db)
    settings = make_settings(Settings)
    assert isinstance(settings, Settings)
    store = MemoryObjectStore()
    app = create(settings, assets=AssetStore(store, BUCKET))
    http = install_test_context(app, settings, keys, db=db)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield Env(client, db, keys, store)
    await db.dispose()
    await http.aclose()
