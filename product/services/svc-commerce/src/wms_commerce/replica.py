"""Local copies of the master data commerce needs, fed by ``wms.catalog.events`` and ``wms.platform.events``.

Addresses are kept as JSON text (the shared upsert binds plain values); ``common.Address.of`` reads them.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.consumer import Envelope, Handler, Unprocessable
from wms_common.replica import CATALOG_TOPIC, ReplicaRecord
from wms_common.replica import catalog_handlers as _catalog_handlers

__all__ = ["CATALOG_TOPIC", "PLATFORM_TOPIC", "catalog_handlers", "platform_handlers"]

PLATFORM_TOPIC = "wms.platform.events"


def _json_text(value: Any) -> Any:
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


class UomRecord(ReplicaRecord):
    code: str
    decimal_places: int
    status: str


class SkuRecord(ReplicaRecord):
    sku_code: str
    name: str
    item_type: str = "raw_material"
    tracking_mode: str = "lot_quantity"
    base_uom_code: str
    # absent from events published before the commercial fields existed
    tax_category: str | None = None
    hsn_code: str | None = None
    purchase_price: Decimal | None = None
    sale_price: Decimal | None = None
    status: str


class SupplierRecord(ReplicaRecord):
    code: str
    name: str
    tax_id: str | None = None
    address: str | None = None
    currency: str | None = None
    payment_terms_days: int | None = None
    status: str

    _address = field_validator("address", mode="before")(_json_text)


class CustomerRecord(ReplicaRecord):
    code: str
    name: str
    tax_id: str | None = None
    billing_address: str | None = None
    shipping_address: str | None = None
    email: str | None = None
    phone: str | None = None
    currency: str | None = None
    payment_terms_days: int | None = None
    credit_limit: Decimal | None = None
    status: str

    _addresses = field_validator("billing_address", "shipping_address", mode="before")(_json_text)


class FacilityRecord(ReplicaRecord):
    code: str
    name: str
    path: str
    tax_id: str | None = None
    address: str | None = None
    status: str

    _address = field_validator("address", mode="before")(_json_text)


def catalog_handlers() -> dict[str, Handler]:
    return _catalog_handlers(
        "commerce",
        (
            ("uom", "uoms", UomRecord),
            ("sku", "skus", SkuRecord),
            ("supplier", "suppliers", SupplierRecord),
            ("customer", "customers", CustomerRecord),
            ("facility", "facilities", FacilityRecord),
        ),
    )


# --- tenant profile ----------------------------------------------------------------------------------


class _Profile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    company_name: str
    country: str
    base_currency: str
    default_timezone: str = "UTC"


class _Branding(BaseModel):
    model_config = ConfigDict(extra="ignore")

    version: int
    profile: _Profile | None = None  # absent from events published before the profile was added


async def _branding_updated(session: AsyncSession, envelope: Envelope) -> None:
    try:
        event = _Branding.model_validate(envelope.payload)
    except ValidationError as exc:
        raise Unprocessable(f"invalid branding payload: {exc.error_count()} problem(s)") from exc
    if event.profile is None:
        return
    await session.execute(
        text(
            "INSERT INTO commerce.tenant_profile "
            "(tenant_id, company_name, country, base_currency, timezone, version) "
            "VALUES (:t, :name, :country, :currency, :tz, :v) ON CONFLICT (tenant_id) DO UPDATE SET "
            "company_name = EXCLUDED.company_name, country = EXCLUDED.country, "
            "base_currency = EXCLUDED.base_currency, timezone = EXCLUDED.timezone, "
            "version = EXCLUDED.version "
            "WHERE commerce.tenant_profile.version < EXCLUDED.version"
        ),
        {
            "t": envelope.tenant_id,
            "name": event.profile.company_name,
            "country": event.profile.country,
            "currency": event.profile.base_currency,
            "tz": event.profile.default_timezone,
            "v": event.version,
        },
    )


def platform_handlers() -> dict[str, Handler]:
    return {"platform.branding_updated": _branding_updated}
