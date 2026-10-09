"""Document numbers.

Most documents are ``<prefix>-<6-digit sequence>`` with one sequence per kind (prefixes in the settings).
Sales invoices follow the GST rule of a gapless series per registration and financial year:
``<prefix>/<FY>/<5-digit sequence>`` (e.g. ``INV/2627/00001``, at most 16 characters), numbered per facility
and only when the invoice is issued, so cancelled drafts leave no holes.
"""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from . import tenant_settings

Kind = Literal["purchase_order", "bill", "customer_order", "payment_out", "payment_in"]


async def _bump(session: AsyncSession, tenant_id: UUID, name: str) -> int:
    value = (
        await session.execute(
            text(
                "INSERT INTO commerce.code_counters (tenant_id, name, value) VALUES (:t, :n, 1) "
                "ON CONFLICT (tenant_id, name) DO UPDATE SET value = commerce.code_counters.value + 1 "
                "RETURNING value"
            ),
            {"t": tenant_id, "n": name},
        )
    ).scalar_one()
    return int(value)


async def next_number(session: AsyncSession, tenant_id: UUID, kind: Kind) -> str:
    settings = await tenant_settings.load(session, tenant_id)
    prefix = getattr(settings.prefixes, kind)
    return f"{prefix}-{await _bump(session, tenant_id, kind):06d}"


def fiscal_year(on: date, start_month: int) -> str:
    """``2627`` for April 2026 - March 2027 when the year starts in April; ``2026`` for calendar years."""
    if start_month == 1:
        return f"{on.year}"
    first = on.year if on.month >= start_month else on.year - 1
    return f"{first % 100:02d}{(first + 1) % 100:02d}"


async def next_invoice_number(session: AsyncSession, tenant_id: UUID, facility_id: UUID, on: date) -> str:
    settings = await tenant_settings.load(session, tenant_id)
    prefix = settings.invoice_prefixes.get(facility_id, settings.invoice_prefix)
    year = fiscal_year(on, settings.fiscal_year_start_month)
    value = await _bump(session, tenant_id, f"invoice:{facility_id}:{year}")
    return f"{prefix}/{year}/{value:05d}"
