"""Purchase orders: what we order from a supplier, at what price and tax, delivered where and when.

draft → submitted → approved → sent → partially_received → received → closed (once fully billed).
Approval is needed only when the total in the base currency is above the tenant's threshold (submitting a
smaller order approves it at once); the approver may not be the author unless the tenant allows it.
Withdrawing or rejecting returns a submitted order to draft. An order is cancelled before anything arrived
(draft, approved or sent), or short-closed when the rest will not come.

Workflow keeps a copy of every order (``commerce.purchase_order_changed``) so receipts can name order
lines; it answers with each line's received, accepted and rejected quantities
(``workflow.po_line_progress``), which move the order to partially_received and received.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.consumer import Envelope, Handler
from wms_common.context import Session
from wms_common.errors import ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.outbox import enqueue_event
from wms_common.patching import IfMatch, check_version, set_etag

from . import documents as docs
from .common import (
    Approver,
    Body,
    Catalog,
    CurrencyCode,
    ExchangeRate,
    FacilityQuery,
    LimitQuery,
    LongText,
    Money,
    OffsetQuery,
    Page,
    Price,
    Purchaser,
    Qty,
    Quantity,
    Rate,
    Reader,
    Row,
    ShortText,
    UnitPrice,
    as_json,
    check_precision,
    facilities_sql,
    like_pattern,
    require_active,
    require_facility,
    scope_sql,
)
from .numbering import next_number
from .pricing import Priced, currency_and_rate, price, totals
from .tax import load_regime, place_of_supply, require_place
from .tenant_settings import load as load_settings
from .tenant_settings import profile as load_profile
from .tenant_settings import require_not_own

router = APIRouter(tags=["purchase orders"])
DOC = "purchase_order"
CHANGED = "commerce.purchase_order_changed"
PROGRESS = "workflow.po_line_progress"

Status = Literal[
    "draft",
    "submitted",
    "approved",
    "sent",
    "partially_received",
    "received",
    "closed",
    "short_closed",
    "cancelled",
]
# statuses in which workflow may receive against the order
RECEIVABLE = ("approved", "sent", "partially_received")
CategoryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_.-]{0,19}$")]
Terms = Annotated[int, Field(ge=0, le=365)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]

# --- models ------------------------------------------------------------------------------------------


class LineIn(Body):
    sku_id: UUID
    quantity: Quantity
    unit_price: Price | None = Field(default=None, description="Defaults to the SKU's purchase price")
    tax_category: CategoryCode | None = Field(default=None, description="Defaults to the SKU's category")
    description: LongText | None = None
    expected_date: date | None = Field(default=None, description="Defaults to the order's expected date")
    facility_id: UUID | None = Field(default=None, description="Delivery facility; defaults to the order's")


class OrderIn(Body):
    supplier_id: UUID
    facility_id: UUID = Field(description="Where goods are delivered and who buys (its address and GSTIN)")
    currency: CurrencyCode | None = None
    exchange_rate: ExchangeRate | None = None
    order_date: date | None = None
    expected_date: date | None = None
    payment_terms_days: Terms | None = None
    supplier_ref: ShortText | None = None
    notes: LongText | None = None
    lines: list[LineIn] = Field(default_factory=list, max_length=200)


class LineOut(BaseModel):
    id: UUID
    line_no: int
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom_code: str
    description: str | None
    quantity: Qty
    unit_price: UnitPrice
    tax_category: str | None
    hsn_code: str | None
    net_amount: Money
    tax_rate: Rate
    tax_amount: Money
    taxes: list[dict[str, str]]
    expected_date: date | None
    facility_id: UUID
    received_qty: Qty
    accepted_qty: Qty
    rejected_qty: Qty
    billed_qty: Qty
    open_qty: Qty
    billable_qty: Qty = Field(description="Accepted and not yet on an approved bill")


class OrderSummary(BaseModel):
    id: UUID
    number: str
    status: Status
    supplier_id: UUID
    supplier_code: str
    supplier_name: str
    facility_id: UUID
    facility_code: str
    currency: str
    total: Money
    order_date: date
    expected_date: date | None
    approval_required: bool
    line_count: int
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime


class OrderOut(OrderSummary):
    supplier: dict[str, Any]
    facility: dict[str, Any]
    exchange_rate: Rate
    payment_terms_days: int
    supplier_ref: str | None
    notes: str | None
    place: Literal["intra", "inter"] | None
    subtotal: Money
    tax_total: Money
    taxes: list[dict[str, str]]
    over_receipt_tolerance_pct: Rate
    submitted_by: str | None
    submitted_at: datetime | None
    approved_by: str | None
    approved_at: datetime | None
    sent_at: datetime | None
    closed_at: datetime | None
    review_note: str | None
    lines: list[LineOut]
    history: list[docs.HistoryOut]


class Note(Body):
    note: LongText | None = None


class ReasonIn(Body):
    reason: Reason


# --- reading -----------------------------------------------------------------------------------------


async def _lines(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT * FROM commerce.purchase_order_lines WHERE tenant_id = :t AND purchase_order_id = :p "
            "ORDER BY line_no"
        ),
        {"t": row["tenant_id"], "p": row["id"]},
    )
    return list(result.mappings().all())


def _line_out(line: Row) -> LineOut:
    open_qty = max(Decimal(line["quantity"]) - Decimal(line["received_qty"]), Decimal(0))
    billable = max(Decimal(line["accepted_qty"]) - Decimal(line["billed_qty"]), Decimal(0))
    return LineOut.model_validate(
        {**dict(line), "taxes": as_json(line["taxes"]), "open_qty": open_qty, "billable_qty": billable}
    )


def _summary_fields(row: Row, line_count: int) -> dict[str, Any]:
    supplier = as_json(row["supplier"])
    facility = as_json(row["facility"])
    return {
        "id": row["id"],
        "number": row["number"],
        "status": row["status"],
        "supplier_id": row["supplier_id"],
        "supplier_code": supplier["code"],
        "supplier_name": supplier["name"],
        "facility_id": row["facility_id"],
        "facility_code": facility["code"],
        "currency": row["currency"],
        "total": row["total"],
        "order_date": row["order_date"],
        "expected_date": row["expected_date"],
        "approval_required": row["approval_required"],
        "line_count": line_count,
        "version": row["version"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def out(session: AsyncSession, row: Row) -> OrderOut:
    lines = await _lines(session, row)
    return OrderOut(
        **_summary_fields(row, len(lines)),
        supplier=as_json(row["supplier"]),
        facility=as_json(row["facility"]),
        exchange_rate=row["exchange_rate"],
        payment_terms_days=row["payment_terms_days"],
        supplier_ref=row["supplier_ref"],
        notes=row["notes"],
        place=row["place"],
        subtotal=row["subtotal"],
        tax_total=row["tax_total"],
        taxes=as_json(row["taxes"]),
        over_receipt_tolerance_pct=row["over_receipt_tolerance_pct"],
        submitted_by=row["submitted_by"],
        submitted_at=row["submitted_at"],
        approved_by=row["approved_by"],
        approved_at=row["approved_at"],
        sent_at=row["sent_at"],
        closed_at=row["closed_at"],
        review_note=row["review_note"],
        lines=[_line_out(line) for line in lines],
        history=await docs.history(session, DOC, row),
    )


async def visible(session: AsyncSession, principal: Principal, order_id: UUID, *, lock: bool = False) -> Row:
    row = await docs.load(session, DOC, principal.tenant_id, order_id, lock=lock)
    facility = await Catalog(session, principal.tenant_id).facility(row["facility_id"])
    require_facility(principal, facility)
    return row


def _respond(response: Response, result: OrderOut) -> OrderOut:
    set_etag(response, result.version)
    return result


# --- writing -----------------------------------------------------------------------------------------


async def _compute(
    session: AsyncSession, principal: Principal, body: OrderIn
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Header and line columns for a draft, priced and taxed as of the order date."""
    tenant_id = principal.tenant_id
    catalog = Catalog(session, tenant_id)
    supplier = await catalog.supplier(body.supplier_id)
    require_active("supplier", supplier.status, "SUPPLIER_INACTIVE")
    facility = await catalog.facility(body.facility_id)
    require_facility(principal, facility)
    require_active("facility", facility.status, "FACILITY_INACTIVE")
    tenant = await load_profile(session, tenant_id)
    settings = await load_settings(session, tenant_id)
    currency, rate = currency_and_rate(tenant, body.currency, body.exchange_rate, supplier.currency)
    regime = await load_regime(session, tenant_id)
    place = place_of_supply(supplier.address, facility.address, tenant.country)
    on = body.order_date or datetime.now(UTC).date()
    lines: list[dict[str, Any]] = []
    priced: list[Priced] = []
    for n, line in enumerate(body.lines, start=1):
        sku = await catalog.sku(line.sku_id)
        require_active("SKU", sku.status, "SKU_INACTIVE")
        check_precision(sku, line.quantity, f"lines[{n}].quantity")
        unit_price = line.unit_price if line.unit_price is not None else sku.purchase_price
        if unit_price is None:
            raise ProblemError(
                f"lines[{n}] needs a unit price (the SKU has no purchase price)",
                status=422,
                code="PRICE_REQUIRED",
                extras={"line": n},
            )
        delivery = facility
        if line.facility_id is not None and line.facility_id != facility.id:
            delivery = await catalog.facility(line.facility_id)
            require_facility(principal, delivery)
        category = line.tax_category or sku.tax_category
        amounts = price(regime, place, on, line.quantity, unit_price, category)
        priced.append(amounts)
        lines.append(
            {
                "line_no": n,
                "sku_id": sku.id,
                "sku_code": sku.sku_code,
                "sku_name": sku.name,
                "uom_code": sku.base_uom_code,
                "description": line.description,
                "quantity": line.quantity,
                "unit_price": unit_price,
                "tax_category": category,
                "hsn_code": sku.hsn_code,
                "expected_date": line.expected_date or body.expected_date,
                "facility_id": delivery.id,
                **amounts.columns(),
            }
        )
    header = {
        "supplier_id": supplier.id,
        "supplier": {**supplier.snapshot(), "currency": supplier.currency},
        "facility_id": facility.id,
        "facility": facility.snapshot(),
        "currency": currency,
        "exchange_rate": rate,
        "order_date": on,
        "expected_date": body.expected_date,
        "payment_terms_days": body.payment_terms_days
        if body.payment_terms_days is not None
        else supplier.payment_terms_days
        if supplier.payment_terms_days is not None
        else settings.default_payment_terms_days,
        "supplier_ref": body.supplier_ref,
        "notes": body.notes,
        "place": place,
        **totals(priced).columns(),
    }
    return header, lines


async def _write_lines(
    session: AsyncSession, tenant_id: UUID, order_id: UUID, lines: list[dict[str, Any]]
) -> None:
    await session.execute(
        text("DELETE FROM commerce.purchase_order_lines WHERE tenant_id = :t AND purchase_order_id = :p"),
        {"t": tenant_id, "p": order_id},
    )
    for line in lines:
        await session.execute(
            text(
                "INSERT INTO commerce.purchase_order_lines (tenant_id, purchase_order_id, id, line_no, "
                "sku_id, sku_code, sku_name, uom_code, description, quantity, unit_price, tax_category, "
                "hsn_code, net_amount, tax_rate, tax_amount, taxes, expected_date, facility_id) "
                "VALUES (:t, :p, :id, :line_no, :sku_id, :sku_code, :sku_name, :uom_code, :description, "
                ":quantity, :unit_price, "
                ":tax_category, :hsn_code, :net_amount, :tax_rate, :tax_amount, CAST(:taxes AS jsonb), "
                ":expected_date, :facility_id)"
            ),
            {**line, "taxes": docs.jsonable(line["taxes"]), "t": tenant_id, "p": order_id, "id": uuid4()},
        )


async def publish(session: AsyncSession, row: Row, actor: str) -> None:
    """Workflow's copy of the order: what may be received against which line, until when."""
    lines = await _lines(session, row)
    await enqueue_event(
        session,
        domain="commerce",
        tenant_id=row["tenant_id"],
        event_type=CHANGED,
        aggregate_type=DOC,
        aggregate_id=str(row["id"]),
        payload={
            "id": str(row["id"]),
            "number": row["number"],
            "status": row["status"],
            "supplier_id": str(row["supplier_id"]),
            "facility_id": str(row["facility_id"]),
            "over_receipt_tolerance_pct": str(row["over_receipt_tolerance_pct"]),
            "version": row["version"],
            "lines": [
                {
                    "id": str(line["id"]),
                    "line_no": line["line_no"],
                    "sku_id": str(line["sku_id"]),
                    "quantity": str(line["quantity"]),
                    "facility_id": str(line["facility_id"]),
                    "expected_date": line["expected_date"].isoformat() if line["expected_date"] else None,
                }
                for line in lines
            ],
        },
        actor=actor,
    )


async def _transition(
    session: AsyncSession,
    row: Row,
    actor: str,
    values: dict[str, Any],
    *,
    action: str,
    note: str | None = None,
) -> Row:
    new = await docs.update(session, DOC, row, actor, values, action=action, note=note)
    await publish(session, new, actor)
    return new


# --- endpoints ---------------------------------------------------------------------------------------


@router.post("/purchase-orders", status_code=201, summary="Create a draft purchase order")
async def create_order(
    body: OrderIn, principal: Purchaser, session: Session, request: Request, response: Response
) -> OrderOut:
    header, lines = await _compute(session, principal, body)
    order_id = uuid4()
    number = await next_number(session, principal.tenant_id, "purchase_order")
    columns = {**header, "id": order_id, "number": number, "status": "draft"}
    row = await docs.insert(session, DOC, principal, columns)
    await _write_lines(session, principal.tenant_id, order_id, lines)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{order_id}"
    return _respond(response, await out(session, row))


_LINE_COUNT = (
    "(SELECT count(*) FROM commerce.purchase_order_lines l "
    "WHERE l.tenant_id = o.tenant_id AND l.purchase_order_id = o.id)"
)
_COLUMNS = {
    "number": Col("o.number"),
    "status": Col("o.status", "exact"),
    "supplier": Col("concat_ws(' ', o.supplier ->> 'code', o.supplier ->> 'name')"),
    "facility": Col("o.facility ->> 'code'"),
    "total": Col("o.total", "number"),
    "order_date": Col("o.order_date", "date"),
    "expected": Col("o.expected_date", "date"),
    "created": Col("o.created_at", "date"),
}


@router.get("/purchase-orders", summary="Purchase orders, newest first")
async def list_orders(
    principal: Reader,
    session: Session,
    status: Annotated[list[Status] | None, Query()] = None,
    supplier_id: UUID | None = None,
    facility_id: FacilityQuery = None,
    q: Annotated[str | None, Query(max_length=100, description="Number, supplier or reference")] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[OrderSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["o.tenant_id = :t", scope_sql(principal, "f.path", params)]
    where += filters_sql(_COLUMNS, filters, params)
    if status:
        where.append("o.status = ANY(:status)")
        params["status"] = list(status)
    if supplier_id is not None:
        where.append("o.supplier_id = :supplier")
        params["supplier"] = supplier_id
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if q:
        where.append(
            "(o.number ILIKE :q ESCAPE '\\' OR o.supplier_ref ILIKE :q ESCAPE '\\' "
            "OR o.supplier ->> 'code' ILIKE :q ESCAPE '\\' OR o.supplier ->> 'name' ILIKE :q ESCAPE '\\')"
        )
        params["q"] = like_pattern(q)
    body = (
        "FROM commerce.purchase_orders o "
        "JOIN commerce.facilities f ON f.tenant_id = o.tenant_id AND f.id = o.facility_id "
        f"WHERE {' AND '.join(where)}"
    )
    total = (await session.execute(text(f"SELECT count(*) {body}"), params)).scalar_one()  # noqa: S608
    rows = (
        await session.execute(
            text(
                f"SELECT o.*, {_LINE_COUNT} AS line_count {body} "  # noqa: S608
                f"ORDER BY {order_sql(_COLUMNS, sort, 'o.created_at DESC, o.number DESC')} "
                "LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [OrderSummary(**_summary_fields(r, r["line_count"])) for r in rows]
    return Page[OrderSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/purchase-orders/{order_id}", summary="A purchase order with its lines and history")
async def get_order(order_id: UUID, principal: Reader, session: Session, response: Response) -> OrderOut:
    return _respond(response, await out(session, await visible(session, principal, order_id)))


@router.put("/purchase-orders/{order_id}", summary="Replace a draft purchase order (header and lines)")
async def replace_order(
    order_id: UUID,
    body: OrderIn,
    principal: Purchaser,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    header, lines = await _compute(session, principal, body)
    await _write_lines(session, principal.tenant_id, order_id, lines)
    row = await docs.update(session, DOC, row, principal.user_id, header)
    return _respond(response, await out(session, row))


@router.post(
    "/purchase-orders/{order_id}/submit",
    summary="Submit for approval (or approve at once below the threshold)",
)
async def submit_order(
    order_id: UUID, principal: Purchaser, session: Session, response: Response, if_match: IfMatch = None
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    lines = await _lines(session, row)
    if not lines:
        raise ProblemError("An order needs at least one line", status=422, code="NO_LINES")
    catalog = Catalog(session, principal.tenant_id)
    require_active("supplier", (await catalog.supplier(row["supplier_id"])).status, "SUPPLIER_INACTIVE")
    regime = await load_regime(session, principal.tenant_id)
    require_place(regime, row["place"], "supplier and the delivery facility")
    settings = await load_settings(session, principal.tenant_id)
    base_total = Decimal(row["total"]) * Decimal(row["exchange_rate"])
    required = base_total > settings.po_approval_threshold
    now = datetime.now(UTC)
    values: dict[str, Any] = {
        "submitted_by": principal.user_id,
        "submitted_at": now,
        "approval_required": required,
        "review_note": None,
    }
    if required:
        row = await _transition(
            session, row, principal.user_id, {**values, "status": "submitted"}, action="submit"
        )
    else:
        values |= {
            "status": "approved",
            "approved_by": "system:threshold",
            "approved_at": now,
            "over_receipt_tolerance_pct": settings.over_receipt_tolerance_pct,
        }
        row = await _transition(
            session, row, principal.user_id, values, action="submit", note="below the approval threshold"
        )
    return _respond(response, await out(session, row))


@router.post("/purchase-orders/{order_id}/withdraw", summary="Take a submitted order back to draft")
async def withdraw_order(
    order_id: UUID, principal: Purchaser, session: Session, response: Response, if_match: IfMatch = None
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "submitted")
    row = await _transition(session, row, principal.user_id, {"status": "draft"}, action="withdraw")
    return _respond(response, await out(session, row))


@router.post("/purchase-orders/{order_id}/approve", summary="Approve a submitted order")
async def approve_order(
    order_id: UUID,
    principal: Approver,
    session: Session,
    response: Response,
    body: Note | None = None,
    if_match: IfMatch = None,
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "submitted")
    await require_not_own(session, principal, row, "purchase order")
    settings = await load_settings(session, principal.tenant_id)
    note = body.note if body else None
    values = {
        "status": "approved",
        "approved_by": principal.user_id,
        "approved_at": datetime.now(UTC),
        "review_note": note,
        "over_receipt_tolerance_pct": settings.over_receipt_tolerance_pct,
    }
    row = await _transition(session, row, principal.user_id, values, action="approve", note=note)
    return _respond(response, await out(session, row))


@router.post("/purchase-orders/{order_id}/reject", summary="Send a submitted order back to its author")
async def reject_order(
    order_id: UUID,
    body: ReasonIn,
    principal: Approver,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "submitted")
    values = {"status": "draft", "review_note": body.reason}
    row = await _transition(session, row, principal.user_id, values, action="reject", note=body.reason)
    return _respond(response, await out(session, row))


@router.post("/purchase-orders/{order_id}/send", summary="Mark an approved order as sent to the supplier")
async def send_order(
    order_id: UUID, principal: Purchaser, session: Session, response: Response, if_match: IfMatch = None
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "approved")
    values = {"status": "sent", "sent_at": datetime.now(UTC)}
    row = await _transition(session, row, principal.user_id, values, action="send")
    return _respond(response, await out(session, row))


async def _received_anything(session: AsyncSession, row: Row) -> bool:
    return any(Decimal(line["received_qty"]) > 0 for line in await _lines(session, row))


@router.post("/purchase-orders/{order_id}/cancel", summary="Cancel an order before anything arrived")
async def cancel_order(
    order_id: UUID,
    body: ReasonIn,
    principal: Purchaser,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft", "approved", "sent")
    if await _received_anything(session, row):
        raise ProblemError(
            "Goods have been received against this order: short-close it instead",
            status=409,
            code="ORDER_HAS_RECEIPTS",
        )
    values = {"status": "cancelled", "closed_at": datetime.now(UTC), "review_note": body.reason}
    row = await _transition(session, row, principal.user_id, values, action="cancel", note=body.reason)
    return _respond(response, await out(session, row))


@router.post("/purchase-orders/{order_id}/short-close", summary="Close an order whose rest will not come")
async def short_close_order(
    order_id: UUID,
    body: ReasonIn,
    principal: Purchaser,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, *RECEIVABLE)
    values = {"status": "short_closed", "closed_at": datetime.now(UTC), "review_note": body.reason}
    row = await _transition(session, row, principal.user_id, values, action="short_close", note=body.reason)
    return _respond(response, await out(session, row))


# --- workflow's progress -----------------------------------------------------------------------------


def receiving_status(status: str, lines: list[Row]) -> str:
    """Where receipts put an order that can still receive; other statuses are left alone."""
    if status not in RECEIVABLE and status != "received":
        return status
    if all(Decimal(line["received_qty"]) >= Decimal(line["quantity"]) for line in lines):
        return "received"
    if any(Decimal(line["received_qty"]) > 0 for line in lines):
        return "partially_received"
    return status if status != "received" else "sent"


async def on_progress(session: AsyncSession, envelope: Envelope) -> None:
    """Absolute quantities per order line, as workflow counts them from posted receipts and QC."""
    payload = envelope.payload
    try:
        order_id = UUID(str(payload["purchase_order_id"]))
    except (KeyError, ValueError):
        return
    row = (
        (
            await session.execute(
                text("SELECT * FROM commerce.purchase_orders WHERE tenant_id = :t AND id = :i FOR UPDATE"),
                {"t": envelope.tenant_id, "i": order_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return
    for line in payload.get("lines", []):
        await session.execute(
            text(
                "UPDATE commerce.purchase_order_lines SET received_qty = :r, accepted_qty = :a, "
                "rejected_qty = :x WHERE tenant_id = :t AND purchase_order_id = :p AND id = :i"
            ),
            {
                "t": envelope.tenant_id,
                "p": order_id,
                "i": UUID(str(line["po_line_id"])),
                "r": Decimal(str(line["received"])),
                "a": Decimal(str(line["accepted"])),
                "x": Decimal(str(line["rejected"])),
            },
        )
    actor = envelope.actor or "workflow"
    lines = await _lines(session, row)
    status = receiving_status(row["status"], lines)
    if status == "received" and fully_billed(lines):
        status = "closed"
    if status != row["status"]:
        values: dict[str, Any] = {"status": status}
        if status == "closed":
            values["closed_at"] = datetime.now(UTC)
        await _transition(session, row, actor, values, action="receive")
    else:
        await docs.update(session, DOC, row, actor, {})


def workflow_handlers() -> dict[str, Handler]:
    return {PROGRESS: on_progress}


# --- billing -----------------------------------------------------------------------------------------

# bills whose quantities count as billed on the order
BILLED = ("approved", "partially_paid", "paid")


def fully_billed(lines: list[Row]) -> bool:
    """Everything received has been decided by QC, and everything accepted has been billed."""
    return all(
        Decimal(line["accepted_qty"]) + Decimal(line["rejected_qty"]) >= Decimal(line["received_qty"])
        and Decimal(line["billed_qty"]) >= Decimal(line["accepted_qty"])
        for line in lines
    )


async def refresh_billing(session: AsyncSession, tenant_id: UUID, order_id: UUID, actor: str) -> None:
    """Recount billed quantities from approved bills; a received order closes once fully billed."""
    row = await docs.load(session, DOC, tenant_id, order_id, lock=True)
    await session.execute(
        text(
            "UPDATE commerce.purchase_order_lines l SET billed_qty = coalesce(("
            "SELECT sum(bl.quantity) FROM commerce.supplier_bill_lines bl "
            "JOIN commerce.supplier_bills b ON b.tenant_id = bl.tenant_id AND b.id = bl.bill_id "
            "WHERE bl.tenant_id = l.tenant_id AND bl.po_line_id = l.id AND b.status = ANY(:billed)), 0) "
            "WHERE l.tenant_id = :t AND l.purchase_order_id = :p"
        ),
        {"t": tenant_id, "p": order_id, "billed": list(BILLED)},
    )
    lines = await _lines(session, row)
    status = row["status"]
    if status == "received" and fully_billed(lines):
        await _transition(
            session, row, actor, {"status": "closed", "closed_at": datetime.now(UTC)}, action="bill"
        )
    elif status == "closed" and not fully_billed(lines):
        await _transition(session, row, actor, {"status": "received", "closed_at": None}, action="unbill")
