"""Which stock positions (facility, store) hold stock, published so catalog can refuse to deactivate them.

After every posting, each position it touched is announced as ``inventory.position_changed`` with the number
of stock items held there (any QC status, quantity above zero) and the number of transit lines on their way
to it. The event key is the position, so a consumer sees each position's announcements in order.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.outbox import enqueue_event

POSITION_CHANGED = "inventory.position_changed"

_COUNTS = text(
    "SELECT "
    "(SELECT count(*) FROM inventory.holdings WHERE tenant_id = :t AND facility_id = :f "
    "AND store_id = :s AND quantity > 0) AS stock_items, "
    "(SELECT count(*) FROM inventory.transit WHERE tenant_id = :t AND status = 'in_transit' "
    "AND to_facility_id = :f AND to_store_id = :s) AS in_transit"
)


async def publish(
    session: AsyncSession,
    tenant_id: UUID,
    positions: Iterable[tuple[UUID, UUID]],
    *,
    actor: str | None,
    as_of: datetime,
) -> None:
    for facility_id, store_id in sorted(set(positions), key=str):
        counts = (
            (await session.execute(_COUNTS, {"t": tenant_id, "f": facility_id, "s": store_id}))
            .mappings()
            .one()
        )
        await enqueue_event(
            session,
            domain="inventory",
            tenant_id=tenant_id,
            event_type=POSITION_CHANGED,
            aggregate_type="position",
            aggregate_id=f"{facility_id}:{store_id}",
            payload={
                "facility_id": str(facility_id),
                "store_id": str(store_id),
                "stock_items": counts["stock_items"],
                "in_transit": counts["in_transit"],
                "as_of": as_of.isoformat(),
            },
            actor=actor,
        )
