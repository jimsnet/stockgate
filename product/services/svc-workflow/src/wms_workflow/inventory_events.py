"""Inventory's answers to posting requests (``wms.inventory.events``).

Only events about one of our documents matter, and only when they carry the idempotency key the document
is waiting for (``pending_key``): anything else (a posting made outside workflow, a late answer to an
earlier attempt, a redelivery) is ignored.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.consumer import Envelope, Handler

from . import corrections, customer_orders, dispatches, inspections, issues, receipts, transfers
from . import documents as docs
from .common import Row

INVENTORY_TOPIC = "wms.inventory.events"
POSTING_REJECTED = "inventory.posting_rejected"
ANSWERS = (
    "inventory.stock_received",
    "inventory.qc_passed",
    "inventory.qc_failed",
    "inventory.stock_consumed",
    "inventory.stock_reserved",
    "inventory.reservation_released",
    "inventory.transfer_shipped",
    "inventory.transfer_received",
    "inventory.adjusted",
    "inventory.stock_dispatched",
)

Posted = Callable[[AsyncSession, Row, str, dict[str, Any], str], Awaitable[None]]
Rejected = Callable[[AsyncSession, Row, dict[str, Any], str], Awaitable[None]]
_MODULES: dict[str, tuple[Posted, Rejected]] = {
    receipts.DOC: (receipts.on_posted, receipts.on_rejected),
    inspections.DOC: (inspections.on_posted, inspections.on_rejected),
    issues.DOC: (issues.on_posted, issues.on_rejected),
    transfers.DOC: (transfers.on_posted, transfers.on_rejected),
    corrections.DOC: (corrections.on_posted, corrections.on_rejected),
    customer_orders.DOC: (customer_orders.on_posted, customer_orders.on_rejected),
    dispatches.DOC: (dispatches.on_posted, dispatches.on_rejected),
}


async def _waiting(session: AsyncSession, envelope: Envelope) -> Row | None:
    payload = envelope.payload
    document_type, key = payload.get("document_type"), payload.get("idempotency_key")
    if document_type not in _MODULES or not key:
        return None
    try:
        document_id = UUID(str(payload.get("document_id")))
    except ValueError:
        return None
    table = docs.DOCUMENTS[document_type][0]
    row = (
        (
            await session.execute(
                text(f"SELECT * FROM workflow.{table} WHERE tenant_id = :t AND id = :i FOR UPDATE"),  # noqa: S608
                {"t": envelope.tenant_id, "i": document_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None or row["pending_key"] != key:
        return None
    return row


async def handle_answer(session: AsyncSession, envelope: Envelope) -> None:
    row = await _waiting(session, envelope)
    if row is not None:
        on_posted, _ = _MODULES[envelope.payload["document_type"]]
        await on_posted(session, row, envelope.event_type, envelope.payload, envelope.actor or "inventory")


async def handle_rejection(session: AsyncSession, envelope: Envelope) -> None:
    row = await _waiting(session, envelope)
    if row is not None:
        _, on_rejected = _MODULES[envelope.payload["document_type"]]
        problem = docs.rejection(envelope.payload, envelope.occurred_at)
        await on_rejected(session, row, problem, envelope.actor or "inventory")


def inventory_handlers() -> dict[str, Handler]:
    return {**dict.fromkeys(ANSWERS, handle_answer), POSTING_REJECTED: handle_rejection}
