"""What documents need to know about e-invoicing: is a GSTIN switched on; asking for an IRN or e-way bill.

Kept apart from ``einvoice`` (settings API, consumer) so invoices and dispatches can use it without a cycle.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.outbox import enqueue_event

from .einvoice_portal import Registration
from .settings import COMMANDS_TOPIC

IRN_REQUESTED = "commerce.einvoice_requested"
EWAY_REQUESTED = "commerce.ewaybill_requested"
DEFAULT_EWAY_THRESHOLD = Decimal(50000)


async def registration(session: AsyncSession, tenant_id: UUID, gstin: str | None) -> Registration | None:
    if not gstin:
        return None
    row = (
        (
            await session.execute(
                text("SELECT * FROM commerce.einvoice_settings WHERE tenant_id = :t AND gstin = :g"),
                {"t": tenant_id, "g": gstin},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return None
    return Registration(
        gstin=row["gstin"],
        provider=row["provider"],
        gsp_name=row["gsp_name"],
        mode=row["mode"],
        enabled=row["enabled"],
        eway_enabled=row["eway_enabled"],
        eway_threshold=Decimal(row["eway_threshold"]),
        api_base_url=row["api_base_url"],
    )


def eway_threshold(reg: Registration | None) -> Decimal:
    return reg.eway_threshold if reg is not None else DEFAULT_EWAY_THRESHOLD


async def request_irn(session: AsyncSession, tenant_id: UUID, invoice_id: UUID, actor: str) -> None:
    await enqueue_event(
        session,
        domain="commerce",
        tenant_id=tenant_id,
        event_type=IRN_REQUESTED,
        aggregate_type="sales_invoice",
        aggregate_id=str(invoice_id),
        payload={"invoice_id": str(invoice_id)},
        actor=actor,
        topic=COMMANDS_TOPIC,
    )


async def request_eway(
    session: AsyncSession, tenant_id: UUID, dispatch_id: UUID, invoice_id: UUID, actor: str
) -> None:
    await enqueue_event(
        session,
        domain="commerce",
        tenant_id=tenant_id,
        event_type=EWAY_REQUESTED,
        aggregate_type="dispatch",
        aggregate_id=str(dispatch_id),
        payload={"dispatch_id": str(dispatch_id), "invoice_id": str(invoice_id)},
        actor=actor,
        topic=COMMANDS_TOPIC,
    )
