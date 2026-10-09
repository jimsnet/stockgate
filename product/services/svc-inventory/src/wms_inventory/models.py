"""API models of the transactions command and its result."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, model_validator

from .common import Body, DocumentNumber, DocumentType, IdempotencyKey, LotCode, Qty, Quantity, Reason

QcStatus = Literal["pending", "passed", "failed"]
Strategy = Literal["fefo", "fifo"]
ItemKind = Literal["lot", "expiry_group", "serial_item"]
ReasonCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
UnitCount = Annotated[int, Field(ge=1, le=10000)]
SupplierCode = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ScanText = Annotated[str, StringConstraints(min_length=1, max_length=512)]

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
    * ``manufacture_date``: when the supplier made the goods (not in the future, not after the expiry).
    * ``expiry_date`` defaults to the manufacture date (else the receipt date) plus the SKU's shelf life.
    * ``supplier_code``: the code on the supplier's label (``supplier_raw`` is the scan it came from). It
      identifies one pack, so the line must make exactly one pack or go into one lot. A code already
      received from this supplier is refused unless ``override_reason`` / ``override_by`` say who allowed it
      (the workflow service checks that this person is a supervisor).
    """

    sku_id: UUID
    facility_id: UUID
    store_id: UUID | None = None  # None = the tenant's default store
    quantity: Quantity
    lot_code: LotCode | None = None
    manufacture_date: date | None = None
    expiry_date: date | None = None
    block_size: UnitCount | None = None
    groups: list[GroupIn] | None = Field(default=None, min_length=1, max_length=100)
    unit_expiry: list[date | None] | None = Field(default=None, min_length=1, max_length=MAX_UNITS_PER_LINE)
    supplier_id: UUID | None = None  # None only for what production made (posted for a stock issue)
    supplier_code: SupplierCode | None = None
    supplier_raw: ScanText | None = None
    override_reason: Reason | None = None
    override_by: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None

    @model_validator(mode="after")
    def _supplier_code(self) -> Self:
        if self.supplier_code is None and (self.supplier_raw or self.override_reason):
            raise ValueError("supplier_raw and override_reason need a supplier_code")
        if self.supplier_code is not None and self.supplier_id is None:
            raise ValueError("supplier_code needs a supplier_id")
        if (self.override_reason is None) != (self.override_by is None):
            raise ValueError("override_reason and override_by go together")
        return self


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
    # The quantity the position held when the correction was counted; refused if it has changed since.
    expected: Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=6)] | None = None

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


class TransferOutLine(Body):
    """Ship stock from one position towards another: a chosen stock item, or by SKU in FEFO order.

    ``facility_id`` / ``store_id`` are the source position. By SKU, only free (unreserved) stock in the
    given QC state at exactly that position is taken, earliest expiry first; expired stock is moved too.
    """

    stock_item_id: UUID | None = None
    sku_id: UUID | None = None
    facility_id: UUID
    store_id: UUID
    to_facility_id: UUID
    to_store_id: UUID
    qc_status: QcStatus = "passed"
    quantity: Quantity

    @model_validator(mode="after")
    def _form(self) -> Self:
        if (self.stock_item_id is None) == (self.sku_id is None):
            raise ValueError("give exactly one of stock_item_id or sku_id")
        if self.facility_id == self.to_facility_id and self.store_id == self.to_store_id:
            raise ValueError("a transfer must change the facility, the store, or both")
        return self


class TransferInLine(Body):
    """Put in-transit stock into its destination. ``re_qc`` (from the transfer route) sends QC-passed stock
    of SKUs marked ``re_qc_on_transfer`` back to ``pending``; other stock keeps its QC state."""

    transit_id: UUID
    re_qc: bool = False


# --- transactions ----------------------------------------------------------------------------------


class _Transaction(Body):
    idempotency_key: IdempotencyKey
    document_type: DocumentType | None = None
    document_id: UUID | None = None
    document_number: DocumentNumber | None = None  # as people know the document (RC-000001)
    reason: Reason | None = None

    @model_validator(mode="after")
    def _document(self) -> Self:
        if (self.document_type is None) != (self.document_id is None):
            raise ValueError("document_type and document_id go together")
        if self.document_number is not None and self.document_id is None:
            raise ValueError("document_number needs document_type and document_id")
        return self


# A QC decision or a transfer covers every unit of a document one by one, so allow as many lines as units.
Lines = Field(min_length=1, max_length=MAX_UNITS_PER_LINE)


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


class _DocumentTransaction(_Transaction):
    @model_validator(mode="after")
    def _owner(self) -> Self:
        if self.document_id is None:
            raise ValueError("a transfer belongs to a document (document_type, document_id)")
        return self


class DispatchTransaction(_DocumentTransaction):
    """QC-passed stock leaving to a customer (a dispatch note). Lines may draw on reservations, as consumption
    does; each line is recorded against the customer and the customer order for tracing."""

    kind: Literal["dispatch"]
    customer_id: UUID
    customer_code: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    customer_name: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    customer_order_id: UUID | None = None
    customer_order_number: DocumentNumber | None = None
    lines: list[ConsumptionLine] = Lines


class TransferOutTransaction(_DocumentTransaction):
    kind: Literal["transfer_out"]
    lines: list[TransferOutLine] = Lines


class TransferInTransaction(_DocumentTransaction):
    kind: Literal["transfer_in"]
    lines: list[TransferInLine] = Lines


TransactionIn = Annotated[
    ReceiptTransaction
    | QcTransaction
    | ConsumptionTransaction
    | AdjustmentTransaction
    | SerializeTransaction
    | ReserveTransaction
    | ReleaseTransaction
    | DispatchTransaction
    | TransferOutTransaction
    | TransferInTransaction,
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
    manufacture_date: date | None = None


class CreatedPack(BaseModel):
    id: UUID
    code: str
    sku_id: UUID
    received_quantity: Qty
    supplier_id: UUID | None = None


class SupplierCodeOut(BaseModel):
    """A supplier's code as received: the pack (or lot) it names and, if it was a repeat, who allowed it."""

    id: UUID
    supplier_id: UUID
    code: str
    raw: str | None
    sku_id: UUID
    pack_id: UUID | None
    pack_code: str | None
    stock_item_id: UUID
    stock_item_code: str
    transaction_id: UUID
    received_at: datetime
    override_reason: str | None
    override_by: str | None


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


class TransitOut(BaseModel):
    """Stock between two positions: shipped by ``transfer_out``, not yet received by ``transfer_in``."""

    id: UUID
    stock_item_id: UUID
    code: str
    sku_id: UUID
    qc_status: QcStatus  # as shipped; may become pending on receipt (re-QC)
    quantity: Qty
    from_facility_id: UUID
    from_store_id: UUID
    to_facility_id: UUID
    to_store_id: UUID
    status: Literal["in_transit", "received"]
    expiry_date: date | None


class TransactionOut(BaseModel):
    id: UUID
    kind: str
    idempotency_key: str
    document_type: str | None
    document_id: UUID | None
    document_number: str | None = None
    reason: str | None
    occurred_at: datetime
    movements: list[Movement]
    packs: list[CreatedPack]
    stock_items: list[CreatedItem]
    reservations: list[ReservationOut]
    transit: list[TransitOut] = []
    supplier_codes: list[SupplierCodeOut] = []
