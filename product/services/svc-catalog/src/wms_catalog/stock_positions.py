"""Which positions hold stock, copied from inventory, so a facility or store holding stock stays active.

Inventory announces each position it changes (``inventory.position_changed``) with the number of stock
items held there and the transit lines on their way to it; an older announcement never overwrites a newer
one. The copy lags inventory by the time an event takes, so a position emptied a moment ago may still block.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.consumer import Envelope, Handler
from wms_common.errors import Conflict

INVENTORY_TOPIC = "wms.inventory.events"
INVENTORY_GROUP = "wms.catalog.inventory-events"
POSITION_CHANGED = "inventory.position_changed"


async def on_position_changed(session: AsyncSession, envelope: Envelope) -> None:
    p = envelope.payload
    await session.execute(
        text(
            "INSERT INTO catalog.stock_positions (tenant_id, facility_id, store_id, stock_items, in_transit, "
            "as_of) VALUES (:t, :f, :s, :items, :transit, :at) "
            "ON CONFLICT (tenant_id, facility_id, store_id) DO UPDATE SET "
            "stock_items = EXCLUDED.stock_items, in_transit = EXCLUDED.in_transit, as_of = EXCLUDED.as_of "
            "WHERE catalog.stock_positions.as_of <= EXCLUDED.as_of"
        ),
        {
            "t": envelope.tenant_id,
            "f": UUID(p["facility_id"]),
            "s": UUID(p["store_id"]),
            "items": int(p["stock_items"]),
            "transit": int(p["in_transit"]),
            "at": datetime.fromisoformat(p["as_of"]),
        },
    )


def inventory_handlers() -> dict[str, Handler]:
    return {POSITION_CHANGED: on_position_changed}


async def _held(session: AsyncSession, where: str, params: dict[str, Any]) -> tuple[int, int]:
    row = (
        await session.execute(
            text(
                "SELECT COALESCE(sum(p.stock_items), 0), COALESCE(sum(p.in_transit), 0) "  # noqa: S608
                f"FROM catalog.stock_positions p WHERE p.tenant_id = :t AND {where}"
            ),
            params,
        )
    ).one()
    return int(row[0]), int(row[1])


def _refuse(what: str, code: str, stock_items: int, in_transit: int) -> Conflict:
    return Conflict(
        f"This {what} still holds stock; move or use it up first",
        code=code,
        extras={"stock_items": stock_items, "in_transit": in_transit},
    )


async def require_facility_empty(session: AsyncSession, tenant_id: UUID, path: str) -> None:
    """The facility and everything inside it hold nothing and expect nothing in transit."""
    items, transit = await _held(
        session,
        "p.facility_id IN (SELECT id FROM catalog.facilities WHERE tenant_id = :t "
        "AND (path = :path OR path LIKE :below))",
        {"t": tenant_id, "path": path, "below": path.replace("_", r"\_").replace("%", r"\%") + ".%"},
    )
    if items or transit:
        raise _refuse("facility", "FACILITY_HOLDS_STOCK", items, transit)


async def require_store_empty(session: AsyncSession, tenant_id: UUID, store_id: UUID) -> None:
    items, transit = await _held(session, "p.store_id = :s", {"t": tenant_id, "s": store_id})
    if items or transit:
        raise _refuse("store", "STORE_HOLDS_STOCK", items, transit)
