"""API models (requests and responses) of the catalog resources."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, model_validator

from .fields import (
    Address,
    Body,
    Code,
    Currency,
    Gtin,
    HsnCode,
    KindCode,
    Money,
    Name,
    PaymentTerms,
    Price,
    ShortName,
    SkuCode,
    Status,
    TaxCategory,
    TaxId,
    UomCode,
)
from .qr_profile import MAX_SCAN, OpaqueProfile, Parsed, QrProfile

FacilityType = Literal["site", "warehouse", "zone", "rack", "bin"]
TrackingMode = Literal["lot_quantity", "serialized_item", "expiry_group"]
ItemType = Literal["raw_material", "semi_finished", "finished"]
SerializeOn = Literal["receive", "demand"]
Timezone = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class Audited(BaseModel):
    version: int
    created_at: datetime
    updated_at: datetime


# --- facilities ------------------------------------------------------------------------------------


class FacilityOut(Audited):
    id: UUID
    code: str
    name: str
    type: FacilityType
    parent_id: UUID | None
    path: str
    timezone: str | None
    # the tax registration (GSTIN) and address printed on invoices raised from this facility
    tax_id: str | None = None
    address: Address | None = None
    status: Status


class FacilityNode(FacilityOut):
    children: list[FacilityNode] = Field(default_factory=list)


class FacilityCreate(Body):
    code: Code
    name: Name
    type: FacilityType
    parent_id: UUID | None = None
    timezone: Timezone | None = None
    tax_id: TaxId | None = None
    address: Address | None = None


class FacilityPatch(Body):
    """``code`` is immutable (it is part of every descendant's path and of access scopes)."""

    name: Name | None = None
    type: FacilityType | None = None
    parent_id: UUID | None = None  # sending null makes the facility a root
    timezone: Timezone | None = None
    tax_id: TaxId | None = None
    address: Address | None = None
    status: Status | None = None


# --- departments -----------------------------------------------------------------------------------


class DepartmentOut(Audited):
    id: UUID
    code: str
    name: str
    status: Status


class DepartmentCreate(Body):
    code: Code
    name: Name


class DepartmentPatch(Body):
    name: Name | None = None
    status: Status | None = None


# --- stores ----------------------------------------------------------------------------------------


class StoreKindOut(Audited):
    id: UUID
    code: str
    name: str
    default_allocatable: bool
    status: Status


class StoreKindCreate(Body):
    code: KindCode
    name: Name
    default_allocatable: bool = True


class StoreKindPatch(Body):
    name: Name | None = None
    default_allocatable: bool | None = None
    status: Status | None = None


class StoreOut(Audited):
    id: UUID
    code: str
    name: str
    kind_code: str
    department_id: UUID | None
    allocatable: bool
    is_default: bool
    status: Status


class StoreCreate(Body):
    code: Code
    name: Name
    kind_code: KindCode
    department_id: UUID | None = None
    allocatable: bool | None = None  # None = the kind's default


class StorePatch(Body):
    name: Name | None = None
    kind_code: KindCode | None = None
    department_id: UUID | None = None  # sending null unlinks the department
    allocatable: bool | None = None
    is_default: Literal[True] | None = None  # a default is replaced by making another store the default
    status: Status | None = None


# --- units of measure ------------------------------------------------------------------------------


class UomOut(Audited):
    id: UUID
    code: str
    name: str
    decimal_places: int
    status: Status


class UomCreate(Body):
    code: UomCode
    name: ShortName
    decimal_places: int = Field(default=0, ge=0, le=6)


class UomPatch(Body):
    """``code`` and ``decimal_places`` are immutable: stock quantities are interpreted with them."""

    name: ShortName | None = None
    status: Status | None = None


# --- SKUs ------------------------------------------------------------------------------------------


class SkuOut(Audited):
    id: UUID
    sku_code: str
    name: str
    description: str | None
    category: str | None
    gtin: str | None
    item_type: ItemType
    tracking_mode: TrackingMode
    serialize_on: SerializeOn | None
    base_uom_id: UUID
    base_uom_code: str
    shelf_life_days: int | None
    default_block_size: int | None
    requires_qc: bool
    re_qc_on_transfer: bool
    # commercial defaults: the tax category and HSN printed on orders and invoices, and default prices
    tax_category: str | None = None
    hsn_code: str | None = None
    purchase_price: Decimal | None = None
    sale_price: Decimal | None = None
    status: Status


Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Category = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ShelfLife = Annotated[int, Field(ge=1, le=36500)]
BlockSize = Annotated[int, Field(ge=2, le=100000)]


class SkuCreate(Body):
    sku_code: SkuCode
    name: Name
    description: Description | None = None
    category: Category | None = None
    gtin: Gtin | None = None
    item_type: ItemType = "raw_material"
    tracking_mode: TrackingMode
    serialize_on: SerializeOn | None = None  # serialized_item only; defaults to "receive"
    base_uom_code: UomCode
    shelf_life_days: ShelfLife | None = None
    default_block_size: BlockSize | None = None
    requires_qc: bool = True
    re_qc_on_transfer: bool = False
    tax_category: TaxCategory | None = None
    hsn_code: HsnCode | None = None
    purchase_price: Price | None = None
    sale_price: Price | None = None

    @model_validator(mode="after")
    def _policy(self) -> Self:
        if self.tracking_mode == "serialized_item":
            if self.serialize_on is None:
                self.serialize_on = "receive"
        elif self.serialize_on is not None:
            raise ValueError("serialize_on applies to serialized_item SKUs only")
        if self.tracking_mode == "lot_quantity" and self.default_block_size is not None:
            raise ValueError("default_block_size does not apply to lot_quantity SKUs")
        return self


class SkuPatch(Body):
    """``sku_code``, ``tracking_mode`` and ``base_uom_code`` are immutable once the SKU exists."""

    name: Name | None = None
    description: Description | None = None
    category: Category | None = None
    gtin: Gtin | None = None
    item_type: ItemType | None = None
    serialize_on: SerializeOn | None = None
    shelf_life_days: ShelfLife | None = None
    default_block_size: BlockSize | None = None
    requires_qc: bool | None = None
    re_qc_on_transfer: bool | None = None
    tax_category: TaxCategory | None = None
    hsn_code: HsnCode | None = None
    purchase_price: Price | None = None
    sale_price: Price | None = None
    status: Status | None = None


# --- suppliers -------------------------------------------------------------------------------------

ContactName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]
Email = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^([^@\s]+@[^@\s]+\.[^@\s]+)?$")
]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, max_length=40, pattern=r"^[0-9+()./ -]*$")]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
ScanText = Annotated[str, StringConstraints(min_length=1, max_length=MAX_SCAN)]


class SupplierOut(Audited):
    id: UUID
    code: str
    name: str
    contact_name: str | None
    email: str | None
    phone: str | None
    notes: str | None
    qr_profile: QrProfile
    tax_id: str | None = None
    address: Address | None = None
    currency: str | None = None
    payment_terms_days: int | None = None
    status: Status


class SupplierCreate(Body):
    code: Code
    name: Name
    contact_name: ContactName | None = None
    email: Email | None = None
    phone: Phone | None = None
    notes: Notes | None = None
    qr_profile: QrProfile = Field(default_factory=lambda: OpaqueProfile(parser="opaque"))
    tax_id: TaxId | None = None
    address: Address | None = None
    currency: Currency | None = None
    payment_terms_days: PaymentTerms | None = None


class SupplierPatch(Body):
    """``code`` is immutable: received packs refer to the supplier by it in labels and reports."""

    name: Name | None = None
    contact_name: ContactName | None = None
    email: Email | None = None
    phone: Phone | None = None
    notes: Notes | None = None
    qr_profile: QrProfile | None = None
    tax_id: TaxId | None = None
    address: Address | None = None
    currency: Currency | None = None
    payment_terms_days: PaymentTerms | None = None
    status: Status | None = None


# --- customers -------------------------------------------------------------------------------------


class CustomerOut(Audited):
    id: UUID
    code: str
    name: str
    contact_name: str | None
    email: str | None
    phone: str | None
    notes: str | None
    tax_id: str | None
    billing_address: Address | None
    # where goods go (decides the place of supply); the billing address when not given
    shipping_address: Address | None
    currency: str | None
    payment_terms_days: int | None
    credit_limit: Decimal | None
    status: Status


class CustomerCreate(Body):
    code: Code
    name: Name
    contact_name: ContactName | None = None
    email: Email | None = None
    phone: Phone | None = None
    notes: Notes | None = None
    tax_id: TaxId | None = None
    billing_address: Address | None = None
    shipping_address: Address | None = None
    currency: Currency | None = None
    payment_terms_days: PaymentTerms | None = None
    credit_limit: Money | None = None


class CustomerPatch(Body):
    """``code`` is immutable: orders and invoices refer to the customer by it."""

    name: Name | None = None
    contact_name: ContactName | None = None
    email: Email | None = None
    phone: Phone | None = None
    notes: Notes | None = None
    tax_id: TaxId | None = None
    billing_address: Address | None = None
    shipping_address: Address | None = None
    currency: Currency | None = None
    payment_terms_days: PaymentTerms | None = None
    credit_limit: Money | None = None
    status: Status | None = None


class ParseIn(Body):
    value: ScanText


class ProfileTestIn(Body):
    qr_profile: QrProfile
    value: ScanText


class SupplierMatch(BaseModel):
    """An active supplier whose QR profile reads the scan, and what it reads."""

    id: UUID
    code: str
    name: str
    parser: str
    parsed: Parsed


class SupplierMatches(BaseModel):
    items: list[SupplierMatch]
