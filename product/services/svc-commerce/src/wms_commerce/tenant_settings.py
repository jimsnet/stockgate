"""Per-tenant commerce controls (tenant admins edit them; everyone with commerce access may read them).

Defaults are the safe choice: every purchase order is approved, nothing is received or billed beyond what
was ordered, and nobody approves their own document. The tenant profile (legal name, country, base currency)
comes from platform; ``legal_name`` overrides the company name printed on documents.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import Forbidden, ProblemError
from wms_common.patching import IfMatch, check_version, set_etag

from .common import Admin, Body, Reader

router = APIRouter(tags=["settings"])

Prefix = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]{0,5}$", description="1-6 capital letters or digits")]
DEFAULT_PREFIXES: dict[str, str] = {
    "purchase_order": "PO",
    "bill": "BILL",
    "customer_order": "SO",
    "payment_out": "PAY",
    "payment_in": "RCPT",
}
DEFAULT_INVOICE_PREFIX = "INV"


class Prefixes(Body):
    purchase_order: Prefix = DEFAULT_PREFIXES["purchase_order"]
    bill: Prefix = DEFAULT_PREFIXES["bill"]
    customer_order: Prefix = DEFAULT_PREFIXES["customer_order"]
    payment_out: Prefix = DEFAULT_PREFIXES["payment_out"]
    payment_in: Prefix = DEFAULT_PREFIXES["payment_in"]


class SettingsIn(Body):
    po_approval_threshold: Decimal = Field(
        default=Decimal(0), ge=0, max_digits=18, decimal_places=2,
        description="Purchase orders above this total (base currency) need an approver; 0 = all of them",
    )  # fmt: skip
    over_receipt_tolerance_pct: Decimal = Field(default=Decimal(0), ge=0, le=100, decimal_places=2)
    price_tolerance_pct: Decimal = Field(
        default=Decimal(0), ge=0, le=100, decimal_places=2,
        description="How far a bill's unit price may be above the order's before the bill is an exception",
    )  # fmt: skip
    order_approval_required: bool = Field(
        default=False, description="Customer orders need an approver before they are confirmed"
    )
    allow_self_approval: bool = False
    default_payment_terms_days: int = Field(default=30, ge=0, le=365)
    fiscal_year_start_month: int = Field(default=4, ge=1, le=12, description="4 = April (India)")
    legal_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    prefixes: Prefixes = Field(default_factory=Prefixes)
    invoice_prefix: Prefix = DEFAULT_INVOICE_PREFIX
    # facility id -> invoice prefix; each facility (GST registration) numbers its own invoices
    invoice_prefixes: dict[UUID, Prefix] = Field(default_factory=dict)


class SettingsOut(SettingsIn):
    version: int
    updated_by: str | None
    updated_at: datetime | None


@dataclass(frozen=True)
class Profile:
    company_name: str | None
    country: str
    base_currency: str
    timezone: str


class ProfileOut(BaseModel):
    company_name: str | None
    legal_name: str | None
    country: str
    base_currency: str
    timezone: str


async def load(session: AsyncSession, tenant_id: UUID) -> SettingsOut:
    row = (
        (
            await session.execute(
                text("SELECT * FROM commerce.settings WHERE tenant_id = :t"), {"t": tenant_id}
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return SettingsOut(version=0, updated_by=None, updated_at=None)
    return SettingsOut.model_validate(
        {
            **row["values"],
            "version": row["version"],
            "updated_by": row["updated_by"],
            "updated_at": row["updated_at"],
        }  # fmt: skip
    )


async def profile(session: AsyncSession, tenant_id: UUID) -> Profile:
    """Until platform has published the tenant profile, India and rupees are assumed."""
    row = (
        (
            await session.execute(
                text("SELECT * FROM commerce.tenant_profile WHERE tenant_id = :t"), {"t": tenant_id}
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return Profile(company_name=None, country="IN", base_currency="INR", timezone="Asia/Kolkata")
    return Profile(row["company_name"], row["country"], row["base_currency"], row["timezone"])


async def require_not_own(session: AsyncSession, principal: Principal, row: object, what: str) -> None:
    """Refuse an approval of one's own document unless the tenant allows it."""
    created_by = row["created_by"]  # type: ignore[index]
    if created_by == principal.user_id and not (await load(session, principal.tenant_id)).allow_self_approval:
        raise Forbidden(f"You cannot approve your own {what}", code="SELF_APPROVAL")


@router.get("/settings", summary="The tenant's commerce controls (defaults until an admin saves them)")
async def get_settings(principal: Reader, session: Session, response: Response) -> SettingsOut:
    current = await load(session, principal.tenant_id)
    set_etag(response, current.version)
    return current


@router.put("/settings", summary="Change the tenant's commerce controls")
async def put_settings(
    body: SettingsIn, principal: Admin, session: Session, response: Response, if_match: IfMatch = None
) -> SettingsOut:
    seen: dict[str, str] = {}
    for kind, prefix in body.prefixes.model_dump().items():
        if prefix in seen:
            raise ProblemError(
                f"{kind} and {seen[prefix]} cannot share the prefix {prefix}",
                status=422,
                code="PREFIX_DUPLICATE",
                extras={"prefix": prefix, "fields": [seen[prefix], kind]},
            )
        seen[prefix] = kind
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('commerce.settings:' || CAST(:t AS text)))"),
        {"t": principal.tenant_id},
    )
    check_version(if_match, (await load(session, principal.tenant_id)).version)
    await session.execute(
        text(
            "INSERT INTO commerce.settings (tenant_id, values, updated_by) "
            "VALUES (:t, CAST(:v AS jsonb), :a) ON CONFLICT (tenant_id) DO UPDATE SET "
            "values = EXCLUDED.values, updated_by = EXCLUDED.updated_by, "
            "version = commerce.settings.version + 1, updated_at = now()"
        ),
        {"t": principal.tenant_id, "v": json.dumps(body.model_dump(mode="json")), "a": principal.user_id},
    )
    current = await load(session, principal.tenant_id)
    set_etag(response, current.version)
    return current


@router.get("/profile", summary="Legal name, country (tax regime) and base currency used on documents")
async def get_profile(principal: Reader, session: Session) -> ProfileOut:
    current = await profile(session, principal.tenant_id)
    values = await load(session, principal.tenant_id)
    return ProfileOut(
        company_name=current.company_name,
        legal_name=values.legal_name or current.company_name,
        country=current.country,
        base_currency=current.base_currency,
        timezone=current.timezone,
    )
