"""Shared building blocks: roles, field types, money rounding, facility scoping, local master data."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any, Generic, TypeVar
from uuid import UUID

from fastapi import Depends, Query
from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints
from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import get_session, require_roles
from wms_common.errors import Conflict, ProblemError

# --- roles -----------------------------------------------------------------------------------------
# purchasing raises purchase orders, sales takes customer orders, accounts handles bills, invoices and
# payments. Admins and supervisors can do all of it and are the approvers; viewers read.

ADMIN_ROLES = ("platform_admin", "tenant_admin")
APPROVE_ROLES = (*ADMIN_ROLES, "supervisor")
PURCHASE_ROLES = (*APPROVE_ROLES, "purchasing")
SALES_ROLES = (*APPROVE_ROLES, "sales")
ACCOUNTS_ROLES = (*APPROVE_ROLES, "accounts")
BILL_ROLES = (*APPROVE_ROLES, "purchasing", "accounts")
READ_ROLES = (*APPROVE_ROLES, "purchasing", "sales", "accounts", "viewer")


def display_name(principal: Principal) -> str | None:
    name = str(principal.claims.get("name") or principal.username or "").strip()[:200]
    return name or None


async def remember(session: AsyncSession, principal: Principal) -> None:
    """Keep the acting user's current name (documents store only the id); a no-op without one."""
    name = display_name(principal)
    if name is None:
        return
    await session.execute(
        text(
            "INSERT INTO commerce.people (tenant_id, user_id, name) VALUES (:t, :u, :n) "
            "ON CONFLICT (tenant_id, user_id) DO UPDATE SET name = EXCLUDED.name, updated_at = now() "
            "WHERE commerce.people.name IS DISTINCT FROM EXCLUDED.name"
        ),
        {"t": principal.tenant_id, "u": principal.user_id, "n": name},
    )


def _acting(*roles: str) -> Callable[..., Awaitable[Principal]]:
    # defaults, not annotations: with postponed annotations FastAPI cannot see the local `allowed`
    async def dependency(
        principal: Principal = Depends(require_roles(*roles)),  # noqa: B008
        session: AsyncSession = Depends(get_session, scope="function"),  # noqa: B008
    ) -> Principal:
        await remember(session, principal)
        return principal

    return dependency


Reader = Annotated[Principal, Depends(require_roles(*READ_ROLES))]
Purchaser = Annotated[Principal, Depends(_acting(*PURCHASE_ROLES))]
Seller = Annotated[Principal, Depends(_acting(*SALES_ROLES))]
Accountant = Annotated[Principal, Depends(_acting(*ACCOUNTS_ROLES))]
BillClerk = Annotated[Principal, Depends(_acting(*BILL_ROLES))]
Approver = Annotated[Principal, Depends(_acting(*APPROVE_ROLES))]
Admin = Annotated[Principal, Depends(_acting(*ADMIN_ROLES))]

# --- fields ----------------------------------------------------------------------------------------

Quantity = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=6)]
NonNegative = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=6)]
Price = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=4)]
Amount = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2)]
ExchangeRate = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=6)]
Percent = Annotated[Decimal, Field(ge=0, le=100, max_digits=7, decimal_places=4)]
CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]

_SIX = Decimal("0.000001")
_TWO = Decimal("0.01")
_FOUR = Decimal("0.0001")
# Values leave the API as strings with their storage precision, whatever produced them.
Qty = Annotated[Decimal, PlainSerializer(lambda d: str(Decimal(d).quantize(_SIX)), return_type=str)]
Money = Annotated[Decimal, PlainSerializer(lambda d: str(Decimal(d).quantize(_TWO)), return_type=str)]
UnitPrice = Annotated[Decimal, PlainSerializer(lambda d: str(Decimal(d).quantize(_FOUR)), return_type=str)]
Rate = Annotated[Decimal, PlainSerializer(lambda d: f"{Decimal(d).normalize():f}", return_type=str)]

LimitQuery = Annotated[int, Query(ge=1, le=200)]
OffsetQuery = Annotated[int, Query(ge=0)]


def money(value: Decimal) -> Decimal:
    """Amounts are kept to the cent; halves round away from zero (the usual invoice convention)."""
    return Decimal(value).quantize(_TWO, rounding=ROUND_HALF_UP)


def round_to(value: Decimal, step: Decimal) -> Decimal:
    """Round to a multiple of ``step`` (e.g. 1.00 for whole-rupee invoice totals)."""
    if step <= 0:
        return money(value)
    return money((value / step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step)


class Body(BaseModel):
    """Request bodies reject unknown fields (a typo must not be silently dropped)."""

    model_config = ConfigDict(extra="forbid")


T = TypeVar("T", bound=BaseModel)


# Classic Generic on purpose: the Nuitka-compiled image (ADR-017) breaks on PEP 695 class type parameters.
class Page(BaseModel, Generic[T]):  # noqa: UP046
    items: list[T]
    total: int
    limit: int
    offset: int


Row = RowMapping


def like_pattern(term: str) -> str:
    """Contains-match pattern with LIKE wildcards neutralised (use ``ESCAPE '\\'``)."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def as_json(value: Any) -> Any:
    """jsonb arrives as Python objects; a JSON string (text replica columns) is parsed."""
    if isinstance(value, str):
        return json.loads(value)
    return value


# --- facility scopes ---------------------------------------------------------------------------------


def scope_sql(principal: Principal, column: str, params: dict[str, Any], prefix: str = "_scope") -> str:
    """SQL condition limiting ``column`` (a facility path) to the caller's scopes. Adds bind values."""
    if principal.scopes.unrestricted:
        return "TRUE"
    parts: list[str] = []
    for n, pattern in enumerate(principal.scopes.patterns):
        name = f"{prefix}{n}"
        if pattern.endswith(".*"):
            params[name] = pattern[:-2]
            params[f"{name}_prefix"] = pattern[:-2] + "."
            parts.append(f"({column} = :{name} OR left({column}, length(:{name}_prefix)) = :{name}_prefix)")
        else:
            params[name] = pattern
            parts.append(f"{column} = :{name}")
    return "(" + " OR ".join(parts) + ")" if parts else "FALSE"


FacilityQuery = Annotated[
    list[UUID] | None,
    Query(max_length=50, description="These facilities and everything below them (repeat the parameter)"),
]


def facilities_sql(column: str, params: dict[str, Any], ids: list[UUID], name: str = "_fids") -> str:
    """Condition: ``column`` is the path of one of the facilities ``ids`` or below one. Needs ``:t`` bound."""
    params[name] = list(ids)
    return (
        "EXISTS (SELECT 1 FROM commerce.facilities sel WHERE sel.tenant_id = :t "  # noqa: S608
        f"AND sel.id = ANY(CAST(:{name} AS uuid[])) "
        f"AND ({column} = sel.path OR left({column}, length(sel.path) + 1) = sel.path || '.'))"
    )


# --- the local master-data copy ----------------------------------------------------------------------


@dataclass(frozen=True)
class Address:
    line1: str | None = None
    line2: str | None = None
    city: str | None = None
    region: str | None = None
    postal_code: str | None = None
    country: str | None = None

    @classmethod
    def of(cls, value: Any) -> Address:
        data = as_json(value) or {}
        return cls(**{k: data.get(k) for k in ("line1", "line2", "city", "region", "postal_code", "country")})

    def dump(self) -> dict[str, str | None]:
        return {
            "line1": self.line1,
            "line2": self.line2,
            "city": self.city,
            "region": self.region,
            "postal_code": self.postal_code,
            "country": self.country,
        }


@dataclass(frozen=True)
class Sku:
    id: UUID
    sku_code: str
    name: str
    item_type: str
    base_uom_code: str
    tax_category: str | None
    hsn_code: str | None
    purchase_price: Decimal | None
    sale_price: Decimal | None
    status: str
    decimal_places: int
    tracking_mode: str

    @property
    def places(self) -> int:
        return 0 if self.tracking_mode == "serialized_item" else self.decimal_places


@dataclass(frozen=True)
class Party:
    """A supplier or customer as the documents need it."""

    id: UUID
    kind: str  # supplier | customer
    code: str
    name: str
    tax_id: str | None
    address: Address
    shipping: Address
    currency: str | None
    payment_terms_days: int | None
    credit_limit: Decimal | None
    status: str

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "code": self.code,
            "name": self.name,
            "tax_id": self.tax_id,
            "address": self.address.dump(),
            "shipping_address": self.shipping.dump(),
        }


@dataclass(frozen=True)
class Facility:
    id: UUID
    code: str
    name: str
    path: str
    tax_id: str | None
    address: Address
    status: str

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "code": self.code,
            "name": self.name,
            "tax_id": self.tax_id,
            "address": self.address.dump(),
        }


@dataclass
class Catalog:
    """Per-request cache of master data from the local copy."""

    session: AsyncSession
    tenant_id: UUID
    _skus: dict[UUID, Sku] = field(default_factory=dict)
    _facilities: dict[UUID, Facility] = field(default_factory=dict)

    async def sku(self, sku_id: UUID) -> Sku:
        if sku_id not in self._skus:
            row = (
                (
                    await self.session.execute(
                        text(
                            "SELECT s.*, coalesce(u.decimal_places, 0) AS decimal_places "
                            "FROM commerce.skus s LEFT JOIN commerce.uoms u "
                            "ON u.tenant_id = s.tenant_id AND u.code = s.base_uom_code "
                            "WHERE s.tenant_id = :t AND s.id = :i"
                        ),
                        {"t": self.tenant_id, "i": sku_id},
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise unknown("SKU", "SKU_NOT_FOUND", sku_id)
            self._skus[sku_id] = Sku(
                id=row["id"],
                sku_code=row["sku_code"],
                name=row["name"],
                item_type=row["item_type"],
                base_uom_code=row["base_uom_code"],
                tax_category=row["tax_category"],
                hsn_code=row["hsn_code"],
                purchase_price=row["purchase_price"],
                sale_price=row["sale_price"],
                status=row["status"],
                decimal_places=row["decimal_places"],
                tracking_mode=row["tracking_mode"],
            )
        return self._skus[sku_id]

    async def facility(self, facility_id: UUID) -> Facility:
        if facility_id not in self._facilities:
            row = await self._one("facilities", facility_id)
            if row is None:
                raise unknown("Facility", "FACILITY_NOT_FOUND", facility_id)
            self._facilities[facility_id] = Facility(
                id=row["id"],
                code=row["code"],
                name=row["name"],
                path=row["path"],
                tax_id=row["tax_id"],
                address=Address.of(row["address"]),
                status=row["status"],
            )
        return self._facilities[facility_id]

    async def supplier(self, supplier_id: UUID) -> Party:
        row = await self._one("suppliers", supplier_id)
        if row is None:
            raise unknown("Supplier", "SUPPLIER_NOT_FOUND", supplier_id)
        address = Address.of(row["address"])
        return Party(
            id=row["id"],
            kind="supplier",
            code=row["code"],
            name=row["name"],
            tax_id=row["tax_id"],
            address=address,
            shipping=address,
            currency=row["currency"],
            payment_terms_days=row["payment_terms_days"],
            credit_limit=None,
            status=row["status"],
        )

    async def customer(self, customer_id: UUID) -> Party:
        row = await self._one("customers", customer_id)
        if row is None:
            raise unknown("Customer", "CUSTOMER_NOT_FOUND", customer_id)
        billing = Address.of(row["billing_address"])
        shipping = Address.of(row["shipping_address"])
        return Party(
            id=row["id"],
            kind="customer",
            code=row["code"],
            name=row["name"],
            tax_id=row["tax_id"],
            address=billing,
            shipping=shipping if shipping.line1 or shipping.region else billing,
            currency=row["currency"],
            payment_terms_days=row["payment_terms_days"],
            credit_limit=row["credit_limit"],
            status=row["status"],
        )

    async def _one(self, table: str, row_id: UUID) -> Row | None:
        result = await self.session.execute(
            text(f"SELECT * FROM commerce.{table} WHERE tenant_id = :t AND id = :i"),  # noqa: S608
            {"t": self.tenant_id, "i": row_id},
        )
        return result.mappings().one_or_none()


def unknown(what: str, code: str, row_id: UUID) -> ProblemError:
    # The local copy follows the catalog within moments; a record created a second ago may not be here yet.
    return ProblemError(
        f"{what} is not known to commerce (yet)", status=422, code=code, extras={"id": str(row_id)}
    )


def check_precision(sku: Sku, quantity: Decimal, name: str = "quantity") -> None:
    exponent = quantity.normalize().as_tuple().exponent
    if isinstance(exponent, int) and -exponent > sku.places:
        raise ProblemError(
            f"{name} has more decimals than the unit allows",
            status=422,
            code="QUANTITY_PRECISION",
            extras={"sku_id": str(sku.id), "decimal_places": sku.places},
        )


def require_active(kind: str, status: str, code: str) -> None:
    if status != "active":
        raise Conflict(f"This {kind} is inactive", code=code)


def require_facility(principal: Principal, facility: Facility) -> None:
    principal.require_facility(facility.path)
