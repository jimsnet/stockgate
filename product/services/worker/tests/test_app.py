from __future__ import annotations

import asyncio

import httpx
from wms_common.db import Database

from wms_worker.main import create
from wms_worker.settings import Settings

from .conftest import FakePublisher, add_event, row


async def test_the_app_starts_the_relay_and_reports_ready(db: Database, settings: Settings) -> None:
    publisher = FakePublisher()
    app = create(settings, publisher)
    async with app.router.lifespan_context(app):
        assert publisher.started
        event_id = await add_event(db, "catalog", event_type="catalog.live")
        for _ in range(100):
            if (await row(db, "catalog", event_id))["published_at"] is not None:
                break
            await asyncio.sleep(0.05)
        assert (await row(db, "catalog", event_id))["published_at"] is not None

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            ready = await client.get("/readyz")
            assert ready.status_code == 200
            assert ready.json()["checks"]["relay"] == "ok"
            assert (await client.get("/healthz")).status_code == 200
    assert not publisher.started  # stopped cleanly


def test_schema_names_are_validated() -> None:
    import pytest

    with pytest.raises(ValueError, match="invalid schema name"):
        Settings(relay_schemas=["catalog; DROP TABLE x"])  # type: ignore[arg-type]
