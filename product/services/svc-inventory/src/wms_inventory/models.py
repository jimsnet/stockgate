"""API models of the transactions command and its result."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, model_validator

from .common import Body, DocumentType, IdempotencyKey, LotCode, Qty, Quantity, Reason

QcStatus = Literal["pending", "passed", "failed"]
Strategy = Literal["fefo", "fifo"]
ItemKind = Literal["lot", "expiry_group", "serial_item"]
ReasonCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
UnitCount = Annotated[int, Field(ge=1, le=10000)]

# A serialized line mints one stock item per unit; keep a single transaction reasonably small.
MAX_UNITS_PER_LINE = 10000


class Position(Body):
    stock_item_id: UUID
    facility_id: UUID
    store_id: UUID


# --- lines -----------------------------------------------------------------------------------------


class GroupIn(Body):
    quantity: Quantity
    expiry_date: date | None = None


class ReceiptLine(Body):
    """One received quantity of a SKU.

    * ``lot_quantity``: goes into lot ``lot_code`` (generated when omitted; an existing lot is topped up).
    * ``expiry_group`` and serialized SKUs: one pack, or several of ``block_size`` units for serialized
      SKUs. ``groups`` splits a single pack by expiry; ``unit_expiry`` sets serialized units one by one.
    * ``expiry_date`` defaults to the receipt date plus the SKU's shelf life.
    """

    sku_id: UUID
    facility_id: UUID
    store_id: UUID | None = None  # None = the tenant's default store
    quantity: Quantity
    lot_code: LotCode | None = None
    expiry_date: date | None = None
    block_size: UnitCount | None = None
    groups: list[GroupIn] | None = Field(default=None, min_length=1, max_length=100)
    unit_expiry: list[date | None] | None = Field(default=None, min_length=1, max_length=MAX_UNITS_PER_LINE)


class QcLine(Body):
    """Decide on pending stock: one stock item (optionally part of it) or everything pending in a pack."""

    stock_item_id: UUID | None = None
    pack_id: UUID | None = None
    facility_id: UUID
    store_id: UUID
    quantity: Quantity | None = None  # None = all pending
    decision: Literal["pass", "fail"]
    reason_code: ReasonCode | None = None

    @model_validator(mode="after")
    def _target(self) -> Self:
        if (self.stock_item_id is None) == (self.pack_id is None):
            raise ValueError("give exactly one of stock_item_id or pack_id")
        if self.pack_id is not None and self.quantity is not None:
            raise ValueError("a pack decision covers everything pending in it; quantity is not allowed")
        return self


class ConsumptionLine(Position):
    quantity: Quantity
    reservation_id: UUID | None = None


class AdjustmentLine(Position):
    qc_status: QcStatus
    delta: Annotated[Decimal, Field(max_digits=18, decimal_places=6)]

    @model_validator(mode="after")
    def _non_zero(self) -> Self:
        if self.delta == 0:
            raise ValueError("delta must not be zero")
        return self


class SerializeLine(Position):
    """Give ``quantity`` units of a serialize-on-demand group their own codes and QR (``{pack}-{n}``)."""

    qc_status: QcStatus = "passed"
    quantity: UnitCount


class ReserveLine(Body):
    """Reserve a pick from a preview (``stock_item_id`` + position) or let FEFO/FIFO choose (``sku_id``)."""

    stock_item_id: UUID | None = None
    facility_id: UUID | None = None
    store_id: UUID | None = None
    sku_id: UUID | None = None
    strategy: Strategy = "fefo"
    quantity: Quantity

    @model_validator(mode="after")
    def _form(self) -> Self:
        if self.stock_item_id is not None:
            if self.sku_id is not None or self.facility_id is None or self.store_id is None:
                raise ValueError("an explicit pick needs stock_item_id, facility_id and store_id (no sku_id)")
        elif self.sku_id is None:
            raise ValueError("give stock_item_id (explicit pick) or sku_id (automatic)")
        return self


class ReleaseLine(Body):
    reservation_id: UUID
    quantity: Quantity | None = None  # None = everything still open


# --- transactions ----------------------------------------------------------------------------------


class _Transaction(Body):
    idempotency_key: IdempotencyKey
    document_type: DocumentType | None = None
    document_id: UUID | None = None
    reason: Reason | None = None

    @model_validator(mode="after")
    def _document(self) -> Self:
        if (self.document_type is None) != (self.document_id is None):
            raise ValueError("document_type and document_id go together")
        return self


Lines = Field(min_length=1, max_length=500)


class ReceiptTransaction(_Transaction):
    kind: Literal["receipt"]
    lines: list[ReceiptLine] = Lines


class QcTransaction(_Transaction):
    kind: Literal["qc"]
    lines: list[QcLine] = Lines


class ConsumptionTransaction(_Transaction):
    kind: Literal["consumption"]
    lines: list[ConsumptionLine] = Lines


class AdjustmentTransaction(_Transaction):
    kind: Literal["adjustment"]
    lines: list[AdjustmentLine] = Lines

    @model_validator(mode="after")
    def _reason(self) -> Self:
        if self.reason is None:
            raise ValueError("an adjustment needs a reason")
        return self


class SerializeTransaction(_Transaction):
    kind: Literal["serialize"]
    lines: list[SerializeLine] = Lines


class ReserveTransaction(_Transaction):
    kind: Literal["reserve"]
    lines: list[ReserveLine] = Lines

    @model_validator(mode="after")
    def _owner(self) -> Self:
        if self.document_id is None:
            raise ValueError("a reservation belongs to a document (document_type, document_id)")
        return self


class ReleaseTransaction(_Transaction):
    kind: Literal["release"]
    lines: list[ReleaseLine] = Lines


TransactionIn = Annotated[
    ReceiptTransaction
    | QcTransaction
    | ConsumptionTransaction
    | AdjustmentTransaction
    | SerializeTransaction
    | ReserveTransaction
    | ReleaseTransaction,
    Field(discriminator="kind"),
]


# --- result ----------------------------------------------------------------------------------------


class Movement(BaseModel):
    """Quantity that left ``from_status`` and/or entered ``to_status`` (None = outside stock)."""

    stock_item_id: UUID
    code: str
    item_kind: ItemKind
    sku_id: UUID
    facility_id: UUID
    store_id: UUID
    from_status: QcStatus | None
    to_status: QcStatus | None
    quantity: Qty
    ledger_kind: str


class CreatedItem(BaseModel):
    id: UUID
    kind: ItemKind
    code: str
    sku_id: UUID
    pack_id: UUID | None
    unit_index: int | None
    expiry_date: date | None


class CreatedPack(BaseModel):
    id: UUID
    code: str
    sku_id: UUID
    received_quantity: Qty


class ReservationOut(BaseModel):
    id: UUID
    stock_item_id: UUID
    code: str
    sku_id: UUID
    facility_id: UUID
    store_id: UUID
    quantity: Qty
    open_quantity: Qty
    status: Literal["active", "released", "consumed"]
    document_type: str
    document_id: UUID
    expiry_date: date | None


class TransactionOut(BaseModel):
    id: UUID
    kind: str
    idempotency_key: str
    document_type: str | None
    document_id: UUID | None
    reason: str | None
    occurred_at: datetime
    movements: list[Movement]
    packs: list[CreatedPack]
    stock_items: list[CreatedItem]
    reservations: list[ReservationOut]
