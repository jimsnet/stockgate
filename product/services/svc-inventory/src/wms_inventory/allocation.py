"""FEFO/FIFO allocation over QC-cleared, unexpired, unreserved stock in allocatable stores.

Picks are stock items (lot, expiry group or serial unit), never a pack as a whole: units in one pack can
expire on different days (ADR-012). The pack is returned for operator guidance only.

| Strategy | Order                                                    |
|----------|----------------------------------------------------------|
| FEFO     | expiry date (no expiry last), received, code, holding id |
| FIFO     | received, code, holding id                               |
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal

from .common import Body, Catalog, Qty, Quantity, check_precision, scope_sql, subtree_sql
from .models import ItemKind, Strategy

_ORDER = {
    "fefo": "i.expiry_date ASC NULLS LAST, i.received_at, p.code, i.unit_index, i.code, h.id",
    "fifo": "i.received_at, p.code, i.unit_index, i.code, h.id",
}


class PreviewIn(Body):
    sku_id: UUID
    quantity: Quantity
    strategy: Strategy = "fefo"
    facility_id: UUID | None = None  # this facility and everything below it
    store_id: UUID | None = None


class Pick(BaseModel):
    kind: ItemKind
    stock_item_id: UUID
    code: str
    pack_id: UUID | None
    pack_code: str | None
    facility_id: UUID
    facility_code: str
    store_id: UUID
    store_code: str
    expiry_date: date | None
    quantity: Qty


class PreviewOut(BaseModel):
    sku_id: UUID
    strategy: Strategy
    requested: Qty
    allocatable: Qty
    shortage: Qty
    picks: list[Pick]


async def allocate(
    session: AsyncSession,
    principal: Principal,
    catalog: Catalog,
    request: PreviewIn,
) -> PreviewOut:
    sku = await catalog.sku(request.sku_id)
    check_precision(sku, request.quantity)
    params: dict[str, Any] = {"t": principal.tenant_id, "sku": request.sku_id}
    where = [
        "h.tenant_id = :t",
        "h.sku_id = :sku",
        "h.qc_status = 'passed'",
        "h.quantity > h.reserved",
        "st.allocatable",
        "st.status = 'active'",
        "(i.expiry_date IS NULL OR i.expiry_date >= current_date)",
        scope_sql(principal, "f.path", params),
    ]
    if request.facility_id is not None:
        facility = await catalog.facility(request.facility_id)
        principal.require_facility(facility.path)
        where.append(subtree_sql("f.path", params, facility.path))
    if request.store_id is not None:
        where.append("h.store_id = :store")
        params["store"] = request.store_id
    # Conditions and order come from this module; values are bound.
    statement = (
        "SELECT h.stock_item_id, h.facility_id, h.store_id, h.quantity - h.reserved AS free, "  # noqa: S608
        "i.kind, i.code, i.pack_id, p.code AS pack_code, i.expiry_date, "
        "f.code AS facility_code, st.code AS store_code "
        "FROM inventory.holdings h "
        "JOIN inventory.stock_items i ON i.tenant_id = h.tenant_id AND i.id = h.stock_item_id "
        "JOIN inventory.facilities f ON f.tenant_id = h.tenant_id AND f.id = h.facility_id "
        "JOIN inventory.stores st ON st.tenant_id = h.tenant_id AND st.id = h.store_id "
        "LEFT JOIN inventory.packs p ON p.tenant_id = i.tenant_id AND p.id = i.pack_id "
        f"WHERE {' AND '.join(where)} ORDER BY {_ORDER[request.strategy]}"
    )
    picks: list[Pick] = []
    remaining = request.quantity
    result = await session.stream(text(statement), params)
    async for row in result.mappings():
        take = min(Decimal(row["free"]), remaining)
        picks.append(
            Pick(
                kind=row["kind"],
                stock_item_id=row["stock_item_id"],
                code=row["code"],
                pack_id=row["pack_id"],
                pack_code=row["pack_code"],
                facility_id=row["facility_id"],
                facility_code=row["facility_code"],
                store_id=row["store_id"],
                store_code=row["store_code"],
                expiry_date=row["expiry_date"],
                quantity=take,
            )
        )
        remaining -= take
        if remaining <= 0:
            break
    await result.close()
    allocatable = request.quantity - remaining
    return PreviewOut(
        sku_id=request.sku_id,
        strategy=request.strategy,
        requested=request.quantity,
        allocatable=allocatable,
        shortage=remaining,
        picks=picks,
    )
