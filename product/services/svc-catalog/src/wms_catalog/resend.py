"""Resend the catalog: every record of the tenant announced again, for copies in other services to catch up.

Copies apply an event of the same or a newer version, so a resend repairs a copy that lost records or
kept fewer fields, and never rolls anything back. Records go out parents first (units before SKUs,
facilities by path) so a consumer that checks references finds them.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from wms_common.context import Session

from .common import Admin
from .events import emit
from .models import (
    CustomerOut,
    DepartmentOut,
    FacilityOut,
    SkuOut,
    StoreKindOut,
    StoreOut,
    SupplierOut,
    UomOut,
)

router = APIRouter(prefix="/admin", tags=["admin"])

# (aggregate, query, model): the snapshot each event carries is what the API returns for the record
_AGGREGATES: tuple[tuple[str, str, type[BaseModel]], ...] = (
    ("uom", "SELECT * FROM catalog.uoms WHERE tenant_id = :t ORDER BY code", UomOut),
    ("store_kind", "SELECT * FROM catalog.store_kinds WHERE tenant_id = :t ORDER BY code", StoreKindOut),
    ("department", "SELECT * FROM catalog.departments WHERE tenant_id = :t ORDER BY code", DepartmentOut),
    ("facility", "SELECT * FROM catalog.facilities WHERE tenant_id = :t ORDER BY path", FacilityOut),
    ("store", "SELECT * FROM catalog.stores WHERE tenant_id = :t ORDER BY code", StoreOut),
    (
        "sku",
        "SELECT s.*, u.code AS base_uom_code FROM catalog.skus s "
        "JOIN catalog.uoms u ON u.tenant_id = s.tenant_id AND u.id = s.base_uom_id "
        "WHERE s.tenant_id = :t ORDER BY s.sku_code",
        SkuOut,
    ),
    ("supplier", "SELECT * FROM catalog.suppliers WHERE tenant_id = :t ORDER BY code", SupplierOut),
    ("customer", "SELECT * FROM catalog.customers WHERE tenant_id = :t ORDER BY code", CustomerOut),
)


class ResendOut(BaseModel):
    """How many records of each kind were announced again."""

    counts: dict[str, int]
    total: int


@router.post(
    "/resend",
    status_code=202,
    summary="Announce every catalog record again, so copies in other services catch up",
)
async def resend_catalog(principal: Admin, session: Session) -> ResendOut:
    counts: dict[str, int] = {}
    for aggregate, query, model in _AGGREGATES:
        rows = (await session.execute(text(query), {"t": principal.tenant_id})).mappings().all()
        for row in rows:
            await emit(
                session,
                tenant_id=principal.tenant_id,
                actor=principal.user_id,
                aggregate=aggregate,
                verb="updated",
                snapshot=model.model_validate(dict(row)),
            )
        counts[aggregate] = len(rows)
    return ResendOut(counts=counts, total=sum(counts.values()))
