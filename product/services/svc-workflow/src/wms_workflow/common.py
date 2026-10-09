"""Shared building blocks: roles, field types, facility scoping, lookups in the local catalog copy."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, Generic, TypeVar
from uuid import UUID

from fastapi import Depends, Query
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints
from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import get_session, require_roles
from wms_common.errors import Conflict, ProblemError

from . import people

# --- roles -----------------------------------------------------------------------------------------
# The service account (scan stations, automation) may do what an operator does; approvals stay human.

ADMIN_ROLES = ("platform_admin", "tenant_admin")
SERVICE_ROLES = ("service_worker",)
# purchasing, sales and accounts follow receipts, production and dispatches of their orders
COMMERCE_ROLES = ("purchasing", "sales", "accounts")
READ_ROLES = (
    *ADMIN_ROLES, "supervisor", "quality_inspector", "operator", "viewer", *SERVICE_ROLES, *COMMERCE_ROLES
)  # fmt: skip
OPERATE_ROLES = (*ADMIN_ROLES, "supervisor", "operator", *SERVICE_ROLES)
QC_ROLES = (*ADMIN_ROLES, "supervisor", "quality_inspector", *SERVICE_ROLES)
APPROVE_ROLES = (*ADMIN_ROLES, "supervisor")


def _acting(*roles: str) -> Callable[..., Awaitable[Principal]]:
    """The caller, whose name is kept for the documents that record only their id."""

    # defaults, not annotations: with postponed annotations FastAPI cannot see the local `roles`
    async def dependency(
        principal: Principal = Depends(require_roles(*roles)),  # noqa: B008
        session: AsyncSession = Depends(get_session, scope="function"),  # noqa: B008
    ) -> Principal:
        await people.remember(session, principal)
        return principal

    return dependency


Reader = Annotated[Principal, Depends(require_roles(*READ_ROLES))]
Operator = Annotated[Principal, Depends(_acting(*OPERATE_ROLES))]
Inspector = Annotated[Principal, Depends(_acting(*QC_ROLES))]
Approver = Annotated[Principal, Depends(_acting(*APPROVE_ROLES))]
Admin = Annotated[Principal, Depends(_acting(*ADMIN_ROLES))]

# --- fields ----------------------------------------------------------------------------------------


def _upper(value: str) -> str:
    return value.strip().upper()


LotCode = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9._/-]{0,63}$")]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=6)]
NonNegative = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=6)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
ReasonCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
# A stock, pack or lot code as printed on a label (also what a scanner sends).
StockCode = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
]
_SIX = Decimal("0.000001")
# Every quantity leaves the API as a string with the storage precision (6 decimals), whatever produced it.
Qty = Annotated[Decimal, PlainSerializer(lambda d: str(Decimal(d).quantize(_SIX)), return_type=str)]
LimitQuery = Annotated[int, Query(ge=1, le=200)]
OffsetQuery = Annotated[int, Query(ge=0)]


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
        "EXISTS (SELECT 1 FROM workflow.facilities sel WHERE sel.tenant_id = :t "  # noqa: S608
        f"AND sel.id = ANY(CAST(:{name} AS uuid[])) "
        f"AND ({column} = sel.path OR left({column}, length(sel.path) + 1) = sel.path || '.'))"
    )


def under(path: str, ancestor: str) -> bool:
    return path == ancestor or path.startswith(ancestor + ".")


# --- the local catalog copy --------------------------------------------------------------------------


@dataclass(frozen=True)
class Sku:
    id: UUID
    sku_code: str
    tracking_mode: str
    serialize_on: str | None
    requires_qc: bool
    re_qc_on_transfer: bool
    status: str
    decimal_places: int
    item_type: str = "raw_material"

    @property
    def places(self) -> int:
        return 0 if self.discrete else self.decimal_places

    @property
    def discrete(self) -> bool:
        return self.tracking_mode == "serialized_item"


@dataclass(frozen=True)
class Facility:
    id: UUID
    code: str
    path: str
    status: str


@dataclass(frozen=True)
class Store:
    id: UUID
    code: str
    kind_code: str
    allocatable: bool
    is_default: bool
    status: str


@dataclass(frozen=True)
class Supplier:
    id: UUID
    code: str
    name: str
    status: str


class Catalog:
    """Per-request cache of master data from the local copy."""

    def __init__(self, session: AsyncSession, tenant_id: UUID) -> None:
        self._session = session
        self._tenant = tenant_id
        self._skus: dict[UUID, Sku] = {}
        self._facilities: dict[UUID, Facility] = {}
        self._stores: dict[UUID, Store] = {}

    async def sku(self, sku_id: UUID) -> Sku:
        if sku_id not in self._skus:
            row = (
                (
                    await self._session.execute(
                        text(
                            "SELECT s.*, coalesce(u.decimal_places, 0) AS decimal_places "
                            "FROM workflow.skus s LEFT JOIN workflow.uoms u "
                            "ON u.tenant_id = s.tenant_id AND u.code = s.base_uom_code "
                            "WHERE s.tenant_id = :t AND s.id = :i"
                        ),
                        {"t": self._tenant, "i": sku_id},
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise _unknown("SKU", "SKU_NOT_FOUND", sku_id)
            self._skus[sku_id] = Sku(
                id=row["id"],
                sku_code=row["sku_code"],
                tracking_mode=row["tracking_mode"],
                serialize_on=row["serialize_on"],
                requires_qc=row["requires_qc"],
                re_qc_on_transfer=row["re_qc_on_transfer"],
                status=row["status"],
                decimal_places=row["decimal_places"],
                item_type=row["item_type"],
            )
        return self._skus[sku_id]

    async def facility(self, facility_id: UUID) -> Facility:
        if facility_id not in self._facilities:
            row = await self._one("facilities", facility_id)
            if row is None:
                raise _unknown("Facility", "FACILITY_NOT_FOUND", facility_id)
            self._facilities[facility_id] = Facility(row["id"], row["code"], row["path"], row["status"])
        return self._facilities[facility_id]

    async def store(self, store_id: UUID) -> Store:
        if store_id not in self._stores:
            row = await self._one("stores", store_id)
            if row is None:
                raise _unknown("Store", "STORE_NOT_FOUND", store_id)
            self._stores[store_id] = _store(row)
        return self._stores[store_id]

    async def supplier(self, supplier_id: UUID) -> Supplier:
        row = await self._one("suppliers", supplier_id)
        if row is None:
            raise _unknown("Supplier", "SUPPLIER_NOT_FOUND", supplier_id)
        return Supplier(row["id"], row["code"], row["name"], row["status"])

    async def default_store(self) -> Store:
        row = (
            (
                await self._session.execute(
                    text(
                        "SELECT * FROM workflow.stores WHERE tenant_id = :t AND is_default "
                        "AND status = 'active' ORDER BY version DESC LIMIT 1"
                    ),
                    {"t": self._tenant},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise Conflict("No default store is known yet", code="DEFAULT_STORE_UNKNOWN")
        store = _store(row)
        self._stores[store.id] = store
        return store

    async def _one(self, table: str, row_id: UUID) -> Row | None:
        result = await self._session.execute(
            text(f"SELECT * FROM workflow.{table} WHERE tenant_id = :t AND id = :i"),  # noqa: S608
            {"t": self._tenant, "i": row_id},
        )
        return result.mappings().one_or_none()


def _store(row: Row) -> Store:
    return Store(
        row["id"], row["code"], row["kind_code"], row["allocatable"], row["is_default"], row["status"]
    )


def _unknown(what: str, code: str, row_id: UUID) -> ProblemError:
    # The local copy follows the catalog within moments; a record created a second ago may not be here yet.
    return ProblemError(
        f"{what} is not known to workflow (yet)", status=422, code=code, extras={"id": str(row_id)}
    )


def check_precision(sku: Sku, quantity: Decimal, field: str = "quantity") -> None:
    places = sku.places
    exponent = quantity.normalize().as_tuple().exponent
    if isinstance(exponent, int) and -exponent > places:
        raise ProblemError(
            f"{field} has more decimals than the unit allows",
            status=422,
            code="QUANTITY_PRECISION",
            extras={"sku_id": str(sku.id), "decimal_places": places},
        )


def require_active(kind: str, status: str, code: str) -> None:
    if status != "active":
        raise Conflict(f"This {kind} is inactive", code=code)
