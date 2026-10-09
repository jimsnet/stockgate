"""Postings requested by workflow over Kafka: posted with the user as actor, or answered with a rejection."""

from __future__ import annotations

import json
import uuid
from typing import Any
from uuid import UUID

from wms_common.consumer import Envelope
from wms_common.testing import TENANT

from wms_inventory.workflow_requests import handle_posting_request

from .helpers import ACME, NUT, WH1, Env, key

DOC_ID = str(uuid.uuid4())


async def request(env: Env, transaction: dict[str, Any], actor: str = "user-42") -> None:
    envelope = Envelope(
        event_id=uuid.uuid4(),
        event_type="workflow.posting_requested",
        occurred_at="2026-10-06T00:00:00+00:00",
        tenant_id=UUID(TENANT),
        actor=actor,
        schema_version=1,
        payload={"transaction": transaction},
    )
    async with env.db.session() as session:
        await handle_posting_request(session, envelope)


def receipt(quantity: str, idempotency_key: str | None = None) -> dict[str, Any]:
    return {
        "kind": "receipt",
        "idempotency_key": idempotency_key or key(),
        "document_type": "inbound_receipt",
        "document_id": DOC_ID,
        "lines": [{"sku_id": NUT, "facility_id": WH1, "quantity": quantity, "supplier_id": ACME}],
    }


async def outbox(env: Env) -> list[dict[str, Any]]:
    rows = await env.rows(
        "SELECT event_type, payload FROM inventory.outbox "
        "WHERE event_type <> 'inventory.position_changed' ORDER BY occurred_at"
    )
    events = []
    for row in rows:
        envelope = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
        events.append({"type": row["event_type"], **envelope})
    return events


async def test_request_is_posted_with_the_user_as_actor_and_a_redelivery_posts_nothing(env: Env) -> None:
    body = receipt("5", "wf:receipt:1")
    await request(env, body)
    await request(env, body)
    assert await env.rows("SELECT actor FROM inventory.transactions") == [{"actor": "user-42"}]
    assert await env.rows("SELECT DISTINCT actor FROM inventory.ledger_entries") == [{"actor": "user-42"}]
    events = await outbox(env)
    assert [e["type"] for e in events] == ["inventory.stock_received"]
    assert events[0]["payload"]["document_id"] == DOC_ID


async def test_refused_posting_leaves_nothing_but_a_rejection_event(env: Env) -> None:
    consume = {
        "kind": "consumption",
        "idempotency_key": "wf:issue:1",
        "document_type": "stock_issue",
        "document_id": DOC_ID,
        "lines": [{"stock_item_id": str(uuid.uuid4()), "facility_id": WH1, "store_id": WH1, "quantity": "1"}],
    }
    await request(env, consume)
    await request(env, {**receipt("1"), "lines": [{"sku_id": NUT, "facility_id": WH1, "quantity": "-1"}]})
    assert await env.rows("SELECT id FROM inventory.transactions") == []
    events = await outbox(env)
    assert [(e["type"], e["payload"]["code"]) for e in events] == [
        ("inventory.posting_rejected", "STOCK_ITEM_NOT_FOUND"),
        ("inventory.posting_rejected", "VALIDATION_ERROR"),
    ]
    first = events[0]["payload"]
    assert (first["idempotency_key"], first["document_id"], first["status"]) == ("wf:issue:1", DOC_ID, 404)
    assert events[1]["payload"]["extras"]["errors"][0]["loc"][0] == "receipt"
