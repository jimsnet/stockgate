"""Shared building blocks: roles, field types, facility scoping, lookups in the local catalog copy."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, Generic, TypeVar
from uuid import UUID

from fastapi import Depends, Query
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints
from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import require_roles
from wms_common.errors import Conflict, ProblemError

# --- roles -----------------------------------------------------------------------------------------
# Reads: every tenant role. Posting is done by the workflow service (service account) on behalf of the
# documents it owns; stock corrections (adjustments) are also open to supervisors and administrators.

ADMIN_ROLES = ("platform_admin", "tenant_admin")
SERVICE_ROLES = ("service_worker",)
# purchasing, sales and accounts see stock (availability for orders) but never change it
COMMERCE_ROLES = ("purchasing", "sales", "accounts")
READ_ROLES = (
    *ADMIN_ROLES, "supervisor", "quality_inspector", "operator", "viewer", *SERVICE_ROLES, *COMMERCE_ROLES
)  # fmt: skip
ADJUST_ROLES = (*ADMIN_ROLES, "supervisor", *SERVICE_ROLES)
POST_ROLES = (*ADJUST_ROLES,)

Reader = Annotated[Principal, Depends(require_roles(*READ_ROLES))]
Poster = Annotated[Principal, Depends(require_roles(*POST_ROLES))]
Admin = Annotated[Principal, Depends(require_roles(*ADMIN_ROLES))]

# --- fields ----------------------------------------------------------------------------------------


def _upper(value: str) -> str:
    return value.strip().upper()


LotCode = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9._/-]{0,63}$")]
IdempotencyKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:-]{8,128}$")]
DocumentType = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
DocumentNumber = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,39}$")]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=6)]
_SIX = Decimal("0.000001")
# Every quantity leaves the API as a string with the storage precision (6 decimals), whatever produced it.
Qty = Annotated[Decimal, PlainSerializer(lambda d: str(d.quantize(_SIX)), return_type=str)]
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

# --- facility scopes ---------------------------------------------------------------------------------


def scope_sql(principal: Principal, column: str, params: dict[str, Any]) -> str:
    """SQL condition limiting ``column`` (a facility path) to the caller's scopes. Adds bind values."""
    if principal.scopes.unrestricted:
        return "TRUE"
    parts: list[str] = []
    for n, pattern in enumerate(principal.scopes.patterns):
        if pattern.endswith(".*"):
            params[f"_scope{n}"] = pattern[:-2]
            params[f"_scope{n}_prefix"] = pattern[:-2] + "."
            parts.append(
                f"({column} = :_scope{n} OR left({column}, length(:_scope{n}_prefix)) = :_scope{n}_prefix)"
            )
        else:
            params[f"_scope{n}"] = pattern
            parts.append(f"{column} = :_scope{n}")
    return "(" + " OR ".join(parts) + ")" if parts else "FALSE"


def subtree_sql(column: str, params: dict[str, Any], path: str) -> str:
    """Condition: ``column`` is ``path`` or below it."""
    params["_tree"] = path
    params["_tree_prefix"] = path + "."
    return f"({column} = :_tree OR left({column}, length(:_tree_prefix)) = :_tree_prefix)"


def subtrees_sql(column: str, params: dict[str, Any], ids: Sequence[UUID], facilities: str) -> str:
    """Condition: ``column`` is the path of one of the facilities ``ids`` or below one. Needs ``:t`` bound."""
    params["_fids"] = list(ids)
    return (
        f"EXISTS (SELECT 1 FROM {facilities} sel WHERE sel.tenant_id = :t "  # noqa: S608
        "AND sel.id = ANY(CAST(:_fids AS uuid[])) "
        f"AND ({column} = sel.path OR left({column}, length(sel.path) + 1) = sel.path || '.'))"
    )


# --- the local catalog copy --------------------------------------------------------------------------


@dataclass(frozen=True)
class Sku:
    id: UUID
    sku_code: str
    name: str
    tracking_mode: str
    serialize_on: str | None
    shelf_life_days: int | None
    default_block_size: int | None
    requires_qc: bool
    re_qc_on_transfer: bool
    status: str
    decimal_places: int

    @property
    def discrete(self) -> bool:
        """Serialized SKUs count units, so their quantities are whole numbers."""
        return self.tracking_mode == "serialized_item"

    @property
    def units_at_receipt(self) -> bool:
        return self.tracking_mode == "serialized_item" and self.serialize_on == "receive"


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
    allocatable: bool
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
                            "FROM inventory.skus s LEFT JOIN inventory.uoms u "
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
                name=row["name"],
                tracking_mode=row["tracking_mode"],
                serialize_on=row["serialize_on"],
                shelf_life_days=row["shelf_life_days"],
                default_block_size=row["default_block_size"],
                requires_qc=row["requires_qc"],
                re_qc_on_transfer=row["re_qc_on_transfer"],
                status=row["status"],
                decimal_places=row["decimal_places"],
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
            self._stores[store_id] = Store(row["id"], row["code"], row["allocatable"], row["status"])
        return self._stores[store_id]

    async def default_store(self) -> Store:
        row = (
            (
                await self._session.execute(
                    text(
                        "SELECT * FROM inventory.stores WHERE tenant_id = :t AND is_default "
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
        store = Store(row["id"], row["code"], row["allocatable"], row["status"])
        self._stores[store.id] = store
        return store

    async def _one(self, table: str, row_id: UUID) -> Row | None:
        result = await self._session.execute(
            text(f"SELECT * FROM inventory.{table} WHERE tenant_id = :t AND id = :i"),  # noqa: S608
            {"t": self._tenant, "i": row_id},
        )
        return result.mappings().one_or_none()


def _unknown(what: str, code: str, row_id: UUID) -> ProblemError:
    # The local copy follows the catalog within moments; a record created a second ago may not be here yet.
    return ProblemError(
        f"{what} is not known to inventory (yet)", status=422, code=code, extras={"id": str(row_id)}
    )


def check_precision(sku: Sku, quantity: Decimal, field: str = "quantity") -> None:
    places = 0 if sku.discrete else sku.decimal_places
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
