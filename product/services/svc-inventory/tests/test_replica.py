"""The local catalog copy: upserts by version, idempotent consumption through the inbox."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field

from sqlalchemy import text
from wms_common.consumer import EventProcessor
from wms_common.kafka import Headers, Message
from wms_common.testing import TENANT

from wms_inventory.replica import CATALOG_TOPIC, catalog_handlers

from .helpers import BOLT, OTHER_TENANT, Env, sku


@dataclass
class FakeDead:
    sent: list[dict[str, object]] = field(default_factory=list)

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None:
        self.sent.append(json.loads(value))


async def no_sleep(_: float) -> None:
    return None


def message(event_type: str, payload: dict[str, object], event_id: uuid.UUID | None = None) -> Message:
    envelope = {
        "event_id": str(event_id or uuid.uuid4()),
        "event_type": event_type,
        "occurred_at": "2026-10-06T00:00:00+00:00",
        "tenant_id": TENANT,
        "actor": "catalog",
        "schema_version": 1,
        "payload": payload,
    }
    return Message(CATALOG_TOPIC, b"k", json.dumps(envelope).encode(), {})


async def test_newer_versions_replace_older_ones_and_late_events_are_ignored(env: Env) -> None:
    await env.event(
        "catalog.sku_updated",
        {**sku(BOLT, "BOLT", "lot_quantity", requires_qc=False, version=3), "changed": ["requires_qc"]},
    )
    await env.event("catalog.sku_updated", sku(BOLT, "BOLT", "lot_quantity", version=2))
    rows = await env.rows("SELECT requires_qc, version FROM inventory.skus WHERE id = :i", i=BOLT)
    assert rows == [{"requires_qc": False, "version": 3}]

    # a resent catalog carries the same version: it refreshes the copy (here a copy that drifted)
    async with env.db.session() as session:
        await session.execute(text("UPDATE inventory.skus SET requires_qc = true WHERE id = :i"), {"i": BOLT})
    await env.event("catalog.sku_updated", sku(BOLT, "BOLT", "lot_quantity", requires_qc=False, version=3))
    rows = await env.rows("SELECT requires_qc, version FROM inventory.skus WHERE id = :i", i=BOLT)
    assert rows == [{"requires_qc": False, "version": 3}]


async def test_tenants_have_separate_copies(env: Env) -> None:
    await env.event("catalog.sku_created", sku(BOLT, "OTHER-BOLT", "lot_quantity"), tenant=OTHER_TENANT)
    rows = await env.rows(
        "SELECT tenant_id::text AS t, sku_code FROM inventory.skus WHERE id = :i ORDER BY 2", i=BOLT
    )
    assert rows == [{"t": TENANT, "sku_code": "BOLT"}, {"t": OTHER_TENANT, "sku_code": "OTHER-BOLT"}]


async def test_consumer_skips_redelivery_ignores_other_events_and_parks_bad_payloads(env: Env) -> None:
    dead = FakeDead()
    processor = EventProcessor(
        env.db, consumer="inventory-catalog", handlers=catalog_handlers(), dead_letter=dead, sleep=no_sleep
    )
    event_id = uuid.uuid4()
    store = {
        "id": str(uuid.uuid4()),
        "code": "NEW",
        "name": "New",
        "kind_code": "storehouse",
        "allocatable": True,
        "is_default": False,
        "status": "active",
        "version": 1,
    }
    assert (await processor.process(message("catalog.store_created", store, event_id))).status == "handled"
    assert (await processor.process(message("catalog.store_created", store, event_id))).status == "duplicate"
    assert (await processor.process(message("catalog.department_created", {"id": "x"}))).status == "ignored"
    outcome = await processor.process(message("catalog.sku_created", {"id": "not-a-sku"}))
    assert outcome.status == "dead_lettered"
    assert dead.sent[0]["event_type"] == "catalog.sku_created"
    assert await env.rows("SELECT code FROM inventory.stores WHERE code = 'NEW'") == [{"code": "NEW"}]
