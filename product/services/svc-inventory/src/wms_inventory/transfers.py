"""Two-step transfers (decision Q25): ``transfer_out`` ships stock into transit, ``transfer_in`` receives it.

The workflow service decides whether a transfer is allowed (tenant transfer routes, approvals); inventory
only checks that the stock is there. A transfer never creates or destroys stock: QC state, expiry and unit
identity travel with it, except that the route may ask for re-QC on arrival.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import text
from wms_common.errors import Conflict

from .common import require_active
from .kinds import transit_row
from .models import QcStatus, TransferInTransaction, TransferOutLine, TransferOutTransaction, TransitOut
from .posting import Item, Posting, insufficient

_FEFO = "i.expiry_date ASC NULLS LAST, i.received_at, p.code, i.unit_index, i.code, h.id"


async def post_transfer_out(posting: Posting, body: TransferOutTransaction) -> None:
    for line in body.lines:
        facility, store = await posting.position(line.facility_id, line.store_id)
        to_facility, to_store = await posting.position(line.to_facility_id, line.to_store_id)
        sku_id = line.sku_id or (await posting.item(line.stock_item_id)).sku_id  # type: ignore[arg-type]
        # Stock of a discontinued SKU may still be moved (for example into an archive store).
        require_active("facility", to_facility.status, "FACILITY_INACTIVE")
        require_active("store", to_store.status, "STORE_INACTIVE")
        posting.check_quantity(await posting.catalog.sku(sku_id), line.quantity)
        for item, quantity in await _picks(posting, line):
            await posting.move(item, facility.id, store.id, line.qc_status, None, quantity, "transfer_out")
            await _ship(posting, line, item, quantity)


async def _picks(posting: Posting, line: TransferOutLine) -> list[tuple[Item, Decimal]]:
    if line.stock_item_id is not None:
        return [(await posting.item(line.stock_item_id), line.quantity)]
    rows = (
        await posting.session.execute(
            text(
                "SELECT h.stock_item_id, h.quantity - h.reserved AS free FROM inventory.holdings h "  # noqa: S608
                "JOIN inventory.stock_items i ON i.tenant_id = h.tenant_id AND i.id = h.stock_item_id "
                "LEFT JOIN inventory.packs p ON p.tenant_id = i.tenant_id AND p.id = i.pack_id "
                "WHERE h.tenant_id = :t AND h.sku_id = :sku AND h.facility_id = :f AND h.store_id = :s "
                f"AND h.qc_status = :q AND h.quantity > h.reserved ORDER BY {_FEFO} FOR UPDATE OF h"
            ),
            {
                "t": posting.tenant,
                "sku": line.sku_id,
                "f": line.facility_id,
                "s": line.store_id,
                "q": line.qc_status,
            },
        )
    ).all()
    picks: list[tuple[Item, Decimal]] = []
    remaining = line.quantity
    for item_id, free in rows:
        take = min(Decimal(free), remaining)
        picks.append((await posting.item(item_id), take))
        remaining -= take
        if remaining == 0:
            return picks
    raise insufficient(line.quantity - remaining, line.quantity)


async def _ship(posting: Posting, line: TransferOutLine, item: Item, quantity: Decimal) -> None:
    transit_id = uuid4()
    await posting.session.execute(
        text(
            "INSERT INTO inventory.transit (tenant_id, id, stock_item_id, sku_id, qc_status, quantity, "
            "from_facility_id, from_store_id, to_facility_id, to_store_id, document_type, document_id, "
            "status, shipped_transaction_id, shipped_at) VALUES (:t, :id, :i, :sku, :q, :qty, :ff, :fs, "
            ":tf, :ts, :dt, :di, 'in_transit', :tx, :at)"
        ),
        {
            "t": posting.tenant,
            "id": transit_id,
            "i": item.id,
            "sku": item.sku_id,
            "q": line.qc_status,
            "qty": quantity,
            "ff": line.facility_id,
            "fs": line.store_id,
            "tf": line.to_facility_id,
            "ts": line.to_store_id,
            "dt": posting.document_type,
            "di": posting.document_id,
            "tx": posting.transaction_id,
            "at": posting.occurred_at,
        },
    )
    posting.transit.append(
        TransitOut(
            id=transit_id,
            stock_item_id=item.id,
            code=item.code,
            sku_id=item.sku_id,
            qc_status=line.qc_status,
            quantity=quantity,
            from_facility_id=line.facility_id,
            from_store_id=line.store_id,
            to_facility_id=line.to_facility_id,
            to_store_id=line.to_store_id,
            status="in_transit",
            expiry_date=item.expiry_date,
        )
    )


async def post_transfer_in(posting: Posting, body: TransferInTransaction) -> None:
    for line in body.lines:
        row = await transit_row(posting, line.transit_id)
        if row["status"] != "in_transit":
            raise Conflict("This stock was already received", code="TRANSIT_CLOSED", extras=_ref(row))
        if row["document_id"] != body.document_id or row["document_type"] != body.document_type:
            raise Conflict(
                "This stock was shipped by another document", code="TRANSIT_MISMATCH", extras=_ref(row)
            )
        facility, store = await posting.position(row["to_facility_id"], row["to_store_id"])
        item = await posting.item(row["stock_item_id"])
        sku = await posting.catalog.sku(item.sku_id)
        shipped: QcStatus = row["qc_status"]
        arrives: QcStatus = (
            "pending" if line.re_qc and sku.re_qc_on_transfer and shipped == "passed" else shipped
        )
        quantity = Decimal(row["quantity"])
        await posting.move(item, facility.id, store.id, None, arrives, quantity, "transfer_in")
        await posting.session.execute(
            text(
                "UPDATE inventory.transit SET status = 'received', received_transaction_id = :tx, "
                "received_at = :at WHERE tenant_id = :t AND id = :i"
            ),
            {"tx": posting.transaction_id, "at": posting.occurred_at, "t": posting.tenant, "i": row["id"]},
        )
        posting.transit.append(
            TransitOut(
                id=row["id"],
                stock_item_id=item.id,
                code=item.code,
                sku_id=item.sku_id,
                qc_status=shipped,
                quantity=quantity,
                from_facility_id=row["from_facility_id"],
                from_store_id=row["from_store_id"],
                to_facility_id=facility.id,
                to_store_id=store.id,
                status="received",
                expiry_date=item.expiry_date,
            )
        )


def _ref(row: Any) -> dict[str, str]:
    return {"id": str(row["id"])}
