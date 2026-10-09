"""What a scan needs to know, kept current from other services' events (no cross-schema reads).

* ``wms.catalog.events``: SKUs, facilities and stores (upserted by version).
* ``wms.inventory.events``: the codes inventory created (packs and stock items), the quantity of every
  stock item per position and QC status (the sum of movements), reservations, stock in transit and the
  supplier codes received on packs.
* ``wms.workflow.events``: number and status of each workflow document.

Inventory's transactions arrive on different partitions, so their events may come in any order. Every
update here gives the same result in any order: quantities are added up, a reservation only moves on
(lower open quantity, active to released or consumed) and received transit stays received.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.consumer import Envelope, Handler
from wms_common.replica import CATALOG_TOPIC, ReplicaRecord
from wms_common.replica import catalog_handlers as _catalog_handlers

__all__ = ["CATALOG_TOPIC", "INVENTORY_TOPIC", "WORKFLOW_TOPIC", "catalog_handlers", "inventory_handlers"]

INVENTORY_TOPIC = "wms.inventory.events"
WORKFLOW_TOPIC = "wms.workflow.events"
STOCK_EVENTS = (
    "inventory.stock_received",
    "inventory.qc_passed",
    "inventory.qc_failed",
    "inventory.stock_consumed",
    "inventory.adjusted",
    "inventory.units_serialized",
    "inventory.stock_reserved",
    "inventory.reservation_released",
    "inventory.stock_dispatched",
    "inventory.transfer_shipped",
    "inventory.transfer_received",
)


class SkuRecord(ReplicaRecord):
    sku_code: str
    name: str
    tracking_mode: str
    base_uom_code: str
    requires_qc: bool
    status: str


class FacilityRecord(ReplicaRecord):
    code: str
    name: str
    path: str
    status: str


class StoreRecord(ReplicaRecord):
    code: str
    name: str
    kind_code: str
    status: str


def catalog_handlers() -> dict[str, Handler]:
    return _catalog_handlers(
        "qr",
        (
            ("sku", "skus", SkuRecord),
            ("facility", "facilities", FacilityRecord),
            ("store", "stores", StoreRecord),
        ),
    )


def _date(value: Any) -> date | None:
    return date.fromisoformat(value) if value else None


async def _code(session: AsyncSession, values: dict[str, Any]) -> None:
    await session.execute(
        text(
            "INSERT INTO qr.stock_codes (tenant_id, code, kind, target_id, sku_id, pack_id, unit_index, "
            "expiry_date) VALUES (:t, :code, :kind, :target, :sku, :pack, :unit, :exp) "
            "ON CONFLICT (tenant_id, code) DO UPDATE SET "
            "pack_id = coalesce(EXCLUDED.pack_id, qr.stock_codes.pack_id), "
            "unit_index = coalesce(EXCLUDED.unit_index, qr.stock_codes.unit_index), "
            "expiry_date = coalesce(EXCLUDED.expiry_date, qr.stock_codes.expiry_date)"
        ),
        values,
    )


async def apply_transaction(session: AsyncSession, envelope: Envelope) -> None:
    t, payload = envelope.tenant_id, envelope.payload
    for pack in payload.get("packs", []):
        await _code(
            session,
            {
                "t": t,
                "code": pack["code"],
                "kind": "pack",
                "target": pack["id"],
                "sku": pack["sku_id"],
                "pack": None,
                "unit": None,
                "exp": None,
            },
        )
    for item in payload.get("stock_items", []):
        await _code(
            session,
            {
                "t": t,
                "code": item["code"],
                "kind": item["kind"],
                "target": item["id"],
                "sku": item["sku_id"],
                "pack": item.get("pack_id"),
                "unit": item.get("unit_index"),
                "exp": _date(item.get("expiry_date")),
            },
        )
    for m in payload.get("movements", []):
        # an item seen first in a movement (events out of order) is registered; details follow later
        await _code(
            session,
            {
                "t": t,
                "code": m["code"],
                "kind": m["item_kind"],
                "target": m["stock_item_id"],
                "sku": m["sku_id"],
                "pack": None,
                "unit": None,
                "exp": None,
            },
        )
        for status, sign in ((m["from_status"], -1), (m["to_status"], 1)):
            if status is None:
                continue
            await session.execute(
                text(
                    "INSERT INTO qr.holdings (tenant_id, stock_item_id, facility_id, store_id, qc_status, "
                    "quantity) VALUES (:t, :i, :f, :s, :q, :d) ON CONFLICT (tenant_id, stock_item_id, "
                    "facility_id, store_id, qc_status) DO UPDATE SET quantity = qr.holdings.quantity + :d"
                ),
                {
                    "t": t,
                    "i": m["stock_item_id"],
                    "f": m["facility_id"],
                    "s": m["store_id"],
                    "q": status,
                    "d": sign * Decimal(m["quantity"]),
                },
            )
    for r in payload.get("reservations", []):
        await session.execute(
            text(
                "INSERT INTO qr.reservations (tenant_id, id, stock_item_id, facility_id, store_id, "
                "document_type, document_id, open_quantity, status) "
                "VALUES (:t, :id, :i, :f, :s, :dt, :di, :o, :st) "
                "ON CONFLICT (tenant_id, id) DO UPDATE SET "
                "open_quantity = least(qr.reservations.open_quantity, EXCLUDED.open_quantity), "
                "status = CASE WHEN qr.reservations.status = 'active' THEN EXCLUDED.status "
                "ELSE qr.reservations.status END"
            ),
            {
                "t": t,
                "id": r["id"],
                "i": r["stock_item_id"],
                "f": r["facility_id"],
                "s": r["store_id"],
                "dt": r["document_type"],
                "di": r["document_id"],
                "o": Decimal(r["open_quantity"]),
                "st": r["status"],
            },
        )
    for c in payload.get("supplier_codes", []):
        # a supplier code names a pack, or the lot a delivery went into
        await session.execute(
            text(
                "INSERT INTO qr.supplier_codes (tenant_id, id, supplier_id, code, raw, target_id, "
                "received_at) VALUES (:t, :id, :s, :c, :raw, :target, :at) "
                "ON CONFLICT (tenant_id, id) DO NOTHING"
            ),
            {
                "t": t,
                "id": c["id"],
                "s": c["supplier_id"],
                "c": c["code"],
                "raw": c.get("raw"),
                "target": c["pack_id"] or c["stock_item_id"],
                "at": datetime.fromisoformat(c["received_at"]),
            },
        )
    for tr in payload.get("transit", []):
        if payload.get("document_id") is None:
            continue
        await session.execute(
            text(
                "INSERT INTO qr.transit (tenant_id, id, stock_item_id, document_id, from_facility_id, "
                "to_facility_id, to_store_id, quantity, status) "
                "VALUES (:t, :id, :i, :d, :ff, :tf, :ts, :q, :st) "
                "ON CONFLICT (tenant_id, id) DO UPDATE SET status = CASE WHEN qr.transit.status = 'received' "
                "THEN 'received' ELSE EXCLUDED.status END"
            ),
            {
                "t": t,
                "id": tr["id"],
                "i": tr["stock_item_id"],
                "d": payload["document_id"],
                "ff": tr["from_facility_id"],
                "tf": tr["to_facility_id"],
                "ts": tr["to_store_id"],
                "q": Decimal(tr["quantity"]),
                "st": tr["status"],
            },
        )


async def apply_document_status(session: AsyncSession, envelope: Envelope) -> None:
    p = envelope.payload
    await session.execute(
        text(
            "INSERT INTO qr.documents (tenant_id, id, document_type, number, status, changed_at) "
            "VALUES (:t, :id, :dt, :n, :st, :at) ON CONFLICT (tenant_id, id) DO UPDATE SET "
            "status = EXCLUDED.status, changed_at = EXCLUDED.changed_at "
            "WHERE qr.documents.changed_at <= EXCLUDED.changed_at"
        ),
        {
            "t": envelope.tenant_id,
            "id": p["id"],
            "dt": p["document_type"],
            "n": p["number"],
            "st": p["status"],
            "at": datetime.fromisoformat(envelope.occurred_at),
        },
    )


def inventory_handlers() -> dict[str, Handler]:
    return dict.fromkeys(STOCK_EVENTS, apply_transaction)


def workflow_handlers() -> dict[str, Handler]:
    return {"workflow.document_status_changed": apply_document_status}
