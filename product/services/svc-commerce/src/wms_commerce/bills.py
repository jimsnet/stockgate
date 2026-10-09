"""Supplier bills: the supplier's invoice, entered against one purchase order and matched three ways.

draft → matched (every line agrees with the order and with what was accepted) or exception (an approver
overrides it with a reason) → approved → partially_paid → paid. A draft, matched or exception bill can be
reopened for editing; a bill is cancelled only before any payment.

Matching a line compares:
- its unit price with the order line's, allowing the tenant's price tolerance;
- its quantity with what QC accepted on the order line, less what other live bills already claim;
- its tax category with the order line's.

Approved bills count as billed on the order; a received order whose accepted goods are all billed closes.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import Conflict, Forbidden, ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.patching import IfMatch, check_version, set_etag

from . import documents as docs
from . import purchase_orders as po
from .common import (
    APPROVE_ROLES,
    Accountant,
    BillClerk,
    Body,
    Catalog,
    ExchangeRate,
    FacilityQuery,
    LimitQuery,
    LongText,
    Money,
    OffsetQuery,
    Page,
    Price,
    Qty,
    Quantity,
    Rate,
    Reader,
    Row,
    UnitPrice,
    as_json,
    check_precision,
    facilities_sql,
    like_pattern,
    require_facility,
    scope_sql,
)
from .numbering import next_number
from .pricing import Priced, price, totals
from .tax import load_regime, require_place
from .tenant_settings import load as load_settings
from .tenant_settings import require_not_own

router = APIRouter(tags=["supplier bills"])
DOC = "supplier_bill"

Status = Literal["draft", "matched", "exception", "approved", "partially_paid", "paid", "cancelled"]
# bills whose quantities are claimed against the order lines while matching others
LIVE = ("matched", "exception", "approved", "partially_paid", "paid")
PAYABLE = ("approved", "partially_paid")
# orders that can be billed: something may have been accepted
BILLABLE_ORDERS = ("approved", "sent", "partially_received", "received", "closed", "short_closed")
CategoryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_.-]{0,19}$")]
InvoiceNo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Issue = Literal["price_above_order", "quantity_not_accepted", "tax_category_differs"]

# --- models ------------------------------------------------------------------------------------------


class LineIn(Body):
    po_line_id: UUID
    quantity: Quantity
    unit_price: Price | None = Field(default=None, description="Defaults to the order line's price")
    tax_category: CategoryCode | None = Field(default=None, description="Defaults to the order line's")


class BillIn(Body):
    purchase_order_id: UUID
    supplier_invoice_no: InvoiceNo
    supplier_invoice_date: date
    bill_date: date | None = Field(default=None, description="Today when left out")
    due_date: date | None = Field(default=None, description="Invoice date plus the order's payment terms")
    exchange_rate: ExchangeRate | None = Field(default=None, description="Defaults to the order's")
    notes: LongText | None = None
    lines: list[LineIn] = Field(min_length=1, max_length=200)


class LineOut(BaseModel):
    id: UUID
    line_no: int
    po_line_id: UUID
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom_code: str
    quantity: Qty
    unit_price: UnitPrice
    tax_category: str | None
    hsn_code: str | None
    net_amount: Money
    tax_rate: Rate
    tax_amount: Money
    taxes: list[dict[str, str]]
    match_status: Literal["ok", "exception"] | None
    issues: list[Issue]
    ordered_qty: Qty | None
    order_price: UnitPrice | None
    accepted_qty: Qty | None
    billed_elsewhere_qty: Qty | None


class BillSummary(BaseModel):
    id: UUID
    number: str
    status: Status
    purchase_order_id: UUID
    purchase_order_number: str
    supplier_id: UUID
    supplier_code: str
    supplier_name: str
    facility_id: UUID
    facility_code: str
    supplier_invoice_no: str
    supplier_invoice_date: date
    bill_date: date
    due_date: date
    currency: str
    total: Money
    paid_amount: Money
    outstanding: Money
    exception_count: int
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime


class BillOut(BillSummary):
    supplier: dict[str, Any]
    facility: dict[str, Any]
    exchange_rate: Rate
    place: Literal["intra", "inter"] | None
    subtotal: Money
    tax_total: Money
    taxes: list[dict[str, str]]
    price_tolerance_pct: Rate
    notes: str | None
    review_note: str | None
    matched_by: str | None
    matched_at: datetime | None
    approved_by: str | None
    approved_at: datetime | None
    override_reason: str | None
    lines: list[LineOut]
    payments: list[dict[str, Any]]
    history: list[docs.HistoryOut]


class ApproveIn(Body):
    reason: Reason | None = Field(default=None, description="Required to override an exception")


class ReasonIn(Body):
    reason: Reason


# --- reading -----------------------------------------------------------------------------------------


async def _lines(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT * FROM commerce.supplier_bill_lines WHERE tenant_id = :t AND bill_id = :b "
            "ORDER BY line_no"
        ),
        {"t": row["tenant_id"], "b": row["id"]},
    )
    return list(result.mappings().all())


def _summary_fields(row: Row) -> dict[str, Any]:
    supplier = as_json(row["supplier"])
    facility = as_json(row["facility"])
    return {
        "id": row["id"],
        "number": row["number"],
        "status": row["status"],
        "purchase_order_id": row["purchase_order_id"],
        "purchase_order_number": row["purchase_order_number"],
        "supplier_id": row["supplier_id"],
        "supplier_code": supplier["code"],
        "supplier_name": supplier["name"],
        "facility_id": row["facility_id"],
        "facility_code": facility["code"],
        "supplier_invoice_no": row["supplier_invoice_no"],
        "supplier_invoice_date": row["supplier_invoice_date"],
        "bill_date": row["bill_date"],
        "due_date": row["due_date"],
        "currency": row["currency"],
        "total": row["total"],
        "paid_amount": row["paid_amount"],
        "outstanding": Decimal(row["total"]) - Decimal(row["paid_amount"]),
        "exception_count": row["exception_count"],
        "version": row["version"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def allocations(session: AsyncSession, document_type: str, row: Row) -> list[dict[str, Any]]:
    """Payments allocated to a document (not cancelled ones)."""
    result = await session.execute(
        text(
            "SELECT p.id, p.number, p.payment_date, p.method, p.reference, a.amount "
            "FROM commerce.payment_allocations a JOIN commerce.payments p "
            "ON p.tenant_id = a.tenant_id AND p.id = a.payment_id "
            "WHERE a.tenant_id = :t AND a.document_type = :dt AND a.document_id = :d AND p.status = 'posted' "
            "ORDER BY p.payment_date, p.number"
        ),
        {"t": row["tenant_id"], "dt": document_type, "d": row["id"]},
    )
    return [
        {
            "id": str(r["id"]),
            "number": r["number"],
            "payment_date": r["payment_date"].isoformat(),
            "method": r["method"],
            "reference": r["reference"],
            "amount": str(r["amount"]),
        }
        for r in result.mappings()
    ]


async def out(session: AsyncSession, row: Row) -> BillOut:
    lines = await _lines(session, row)
    return BillOut(
        **_summary_fields(row),
        supplier=as_json(row["supplier"]),
        facility=as_json(row["facility"]),
        exchange_rate=row["exchange_rate"],
        place=row["place"],
        subtotal=row["subtotal"],
        tax_total=row["tax_total"],
        taxes=as_json(row["taxes"]),
        price_tolerance_pct=row["price_tolerance_pct"],
        notes=row["notes"],
        review_note=row["review_note"],
        matched_by=row["matched_by"],
        matched_at=row["matched_at"],
        approved_by=row["approved_by"],
        approved_at=row["approved_at"],
        override_reason=row["override_reason"],
        lines=[
            LineOut.model_validate(
                {**dict(line), "taxes": as_json(line["taxes"]), "issues": as_json(line["issues"])}
            )
            for line in lines
        ],
        payments=await allocations(session, DOC, row),
        history=await docs.history(session, DOC, row),
    )


async def visible(session: AsyncSession, principal: Principal, bill_id: UUID, *, lock: bool = False) -> Row:
    row = await docs.load(session, DOC, principal.tenant_id, bill_id, lock=lock)
    facility = await Catalog(session, principal.tenant_id).facility(row["facility_id"])
    require_facility(principal, facility)
    return row


def _respond(response: Response, result: BillOut) -> BillOut:
    set_etag(response, result.version)
    return result


# --- writing -----------------------------------------------------------------------------------------


async def _order(session: AsyncSession, principal: Principal, order_id: UUID) -> Row:
    order = await po.visible(session, principal, order_id)
    if order["status"] not in BILLABLE_ORDERS:
        raise Conflict(
            f"Purchase order {order['number']} is {order['status']}: nothing can be billed against it",
            code="PURCHASE_ORDER_NOT_BILLABLE",
            extras={"status": order["status"]},
        )
    return order


async def _order_lines(session: AsyncSession, order: Row) -> dict[UUID, Row]:
    result = await session.execute(
        text("SELECT * FROM commerce.purchase_order_lines WHERE tenant_id = :t AND purchase_order_id = :p"),
        {"t": order["tenant_id"], "p": order["id"]},
    )
    return {line["id"]: line for line in result.mappings()}


async def _compute(
    session: AsyncSession, principal: Principal, body: BillIn
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Header and line columns, priced and taxed as of the supplier's invoice date."""
    order = await _order(session, principal, body.purchase_order_id)
    order_lines = await _order_lines(session, order)
    catalog = Catalog(session, principal.tenant_id)
    regime = await load_regime(session, principal.tenant_id)
    place = order["place"]
    lines: list[dict[str, Any]] = []
    priced: list[Priced] = []
    seen: set[UUID] = set()
    for n, line in enumerate(body.lines, start=1):
        order_line = order_lines.get(line.po_line_id)
        if order_line is None:
            raise ProblemError(
                f"lines[{n}] is not a line of {order['number']}",
                status=422,
                code="PO_LINE_NOT_FOUND",
                extras={"line": n},
            )
        if line.po_line_id in seen:
            raise ProblemError(
                f"lines[{n}] bills an order line twice",
                status=422,
                code="PO_LINE_REPEATED",
                extras={"line": n},
            )
        seen.add(line.po_line_id)
        sku = await catalog.sku(order_line["sku_id"])
        check_precision(sku, line.quantity, f"lines[{n}].quantity")
        unit_price = line.unit_price if line.unit_price is not None else order_line["unit_price"]
        category = line.tax_category or order_line["tax_category"]
        amounts = price(regime, place, body.supplier_invoice_date, line.quantity, unit_price, category)
        priced.append(amounts)
        lines.append(
            {
                "line_no": n,
                "po_line_id": order_line["id"],
                "sku_id": order_line["sku_id"],
                "sku_code": order_line["sku_code"],
                "sku_name": order_line["sku_name"],
                "uom_code": order_line["uom_code"],
                "quantity": line.quantity,
                "unit_price": unit_price,
                "tax_category": category,
                "hsn_code": order_line["hsn_code"],
                **amounts.columns(),
            }
        )
    due = body.due_date or body.supplier_invoice_date + timedelta(days=order["payment_terms_days"])
    header = {
        "purchase_order_id": order["id"],
        "purchase_order_number": order["number"],
        "supplier_id": order["supplier_id"],
        "supplier": as_json(order["supplier"]),
        "facility_id": order["facility_id"],
        "facility": as_json(order["facility"]),
        "supplier_invoice_no": body.supplier_invoice_no,
        "supplier_invoice_date": body.supplier_invoice_date,
        "bill_date": body.bill_date or datetime.now(UTC).date(),
        "due_date": due,
        "currency": order["currency"],
        "exchange_rate": body.exchange_rate or order["exchange_rate"],
        "place": place,
        "notes": body.notes,
        **totals(priced).columns(),
    }
    return header, lines


async def _check_duplicate(
    session: AsyncSession, tenant_id: UUID, supplier_id: UUID, invoice_no: str, bill_id: UUID | None
) -> None:
    other = (
        await session.execute(
            text(
                "SELECT number FROM commerce.supplier_bills WHERE tenant_id = :t AND supplier_id = :s "
                "AND lower(supplier_invoice_no) = lower(:n) AND status <> 'cancelled' "
                "AND id IS DISTINCT FROM :b"
            ),
            {"t": tenant_id, "s": supplier_id, "n": invoice_no, "b": bill_id},
        )
    ).scalar_one_or_none()
    if other is not None:
        raise Conflict(
            f"This supplier's invoice {invoice_no} is already entered as {other}",
            code="DUPLICATE_SUPPLIER_INVOICE",
            extras={"bill": other},
        )


async def _write_lines(
    session: AsyncSession, tenant_id: UUID, bill_id: UUID, lines: list[dict[str, Any]]
) -> None:
    await session.execute(
        text("DELETE FROM commerce.supplier_bill_lines WHERE tenant_id = :t AND bill_id = :b"),
        {"t": tenant_id, "b": bill_id},
    )
    for line in lines:
        await session.execute(
            text(
                "INSERT INTO commerce.supplier_bill_lines (tenant_id, bill_id, id, line_no, po_line_id, "
                "sku_id, sku_code, sku_name, uom_code, quantity, unit_price, tax_category, hsn_code, "
                "net_amount, tax_rate, tax_amount, taxes) VALUES (:t, :b, :id, :line_no, :po_line_id, "
                ":sku_id, :sku_code, :sku_name, :uom_code, :quantity, :unit_price, :tax_category, :hsn_code, "
                ":net_amount, :tax_rate, :tax_amount, CAST(:taxes AS jsonb))"
            ),
            {**line, "taxes": docs.jsonable(line["taxes"]), "t": tenant_id, "b": bill_id, "id": uuid4()},
        )


async def _match(session: AsyncSession, row: Row, tolerance: Decimal) -> int:
    """Three-way match of every line, stored on the line; returns the number of lines with issues."""
    order = await docs.load(session, po.DOC, row["tenant_id"], row["purchase_order_id"])
    order_lines = await _order_lines(session, order)
    exceptions = 0
    for line in await _lines(session, row):
        order_line = order_lines[line["po_line_id"]]
        elsewhere = (
            await session.execute(
                text(
                    "SELECT coalesce(sum(bl.quantity), 0) FROM commerce.supplier_bill_lines bl "
                    "JOIN commerce.supplier_bills b ON b.tenant_id = bl.tenant_id AND b.id = bl.bill_id "
                    "WHERE bl.tenant_id = :t AND bl.po_line_id = :l AND b.id <> :b AND b.status = ANY(:live)"
                ),
                {"t": row["tenant_id"], "l": line["po_line_id"], "b": row["id"], "live": list(LIVE)},
            )
        ).scalar_one()
        issues: list[str] = []
        ceiling = Decimal(order_line["unit_price"]) * (1 + tolerance / 100)
        if Decimal(line["unit_price"]) > ceiling:
            issues.append("price_above_order")
        if Decimal(line["quantity"]) > Decimal(order_line["accepted_qty"]) - Decimal(elsewhere):
            issues.append("quantity_not_accepted")
        if (line["tax_category"] or None) != (order_line["tax_category"] or None):
            issues.append("tax_category_differs")
        exceptions += bool(issues)
        await session.execute(
            text(
                "UPDATE commerce.supplier_bill_lines SET match_status = :m, issues = CAST(:i AS jsonb), "
                "ordered_qty = :o, order_price = :p, accepted_qty = :a, billed_elsewhere_qty = :e "
                "WHERE tenant_id = :t AND bill_id = :b AND id = :id"
            ),
            {
                "m": "exception" if issues else "ok",
                "i": docs.jsonable(issues),
                "o": order_line["quantity"],
                "p": order_line["unit_price"],
                "a": order_line["accepted_qty"],
                "e": elsewhere,
                "t": row["tenant_id"],
                "b": row["id"],
                "id": line["id"],
            },
        )
    return exceptions


async def _clear_match(session: AsyncSession, row: Row) -> None:
    await session.execute(
        text(
            "UPDATE commerce.supplier_bill_lines SET match_status = NULL, issues = '[]', ordered_qty = NULL, "
            "order_price = NULL, accepted_qty = NULL, billed_elsewhere_qty = NULL "
            "WHERE tenant_id = :t AND bill_id = :b"
        ),
        {"t": row["tenant_id"], "b": row["id"]},
    )


# --- endpoints ---------------------------------------------------------------------------------------


@router.post(
    "/supplier-bills", status_code=201, summary="Enter a supplier's invoice against a purchase order"
)
async def create_bill(
    body: BillIn, principal: BillClerk, session: Session, request: Request, response: Response
) -> BillOut:
    header, lines = await _compute(session, principal, body)
    await _check_duplicate(
        session, principal.tenant_id, header["supplier_id"], body.supplier_invoice_no, None
    )
    bill_id = uuid4()
    number = await next_number(session, principal.tenant_id, "bill")
    row = await docs.insert(
        session, DOC, principal, {**header, "id": bill_id, "number": number, "status": "draft"}
    )
    await _write_lines(session, principal.tenant_id, bill_id, lines)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{bill_id}"
    return _respond(response, await out(session, row))


_COLUMNS = {
    "number": Col("b.number"),
    "status": Col("b.status", "exact"),
    "supplier": Col("concat_ws(' ', b.supplier ->> 'code', b.supplier ->> 'name')"),
    "order": Col("b.purchase_order_number"),
    "invoice": Col("b.supplier_invoice_no"),
    "total": Col("b.total", "number"),
    "outstanding": Col("(b.total - b.paid_amount)", "number"),
    "invoice_date": Col("b.supplier_invoice_date", "date"),
    "due": Col("b.due_date", "date"),
    "created": Col("b.created_at", "date"),
}


@router.get("/supplier-bills", summary="Supplier bills, newest first")
async def list_bills(
    principal: Reader,
    session: Session,
    status: Annotated[list[Status] | None, Query()] = None,
    supplier_id: UUID | None = None,
    purchase_order_id: UUID | None = None,
    overdue: Annotated[bool, Query(description="Only payable bills past their due date")] = False,
    facility_id: FacilityQuery = None,
    q: Annotated[
        str | None, Query(max_length=100, description="Number, order, supplier or invoice no")
    ] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[BillSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["b.tenant_id = :t", scope_sql(principal, "f.path", params)]
    where += filters_sql(_COLUMNS, filters, params)
    if status:
        where.append("b.status = ANY(:status)")
        params["status"] = list(status)
    if supplier_id is not None:
        where.append("b.supplier_id = :supplier")
        params["supplier"] = supplier_id
    if purchase_order_id is not None:
        where.append("b.purchase_order_id = :order")
        params["order"] = purchase_order_id
    if overdue:
        where.append("b.status = ANY(:payable) AND b.due_date < CURRENT_DATE")
        params["payable"] = list(PAYABLE)
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if q:
        where.append(
            "(b.number ILIKE :q ESCAPE '\\' OR b.purchase_order_number ILIKE :q ESCAPE '\\' "
            "OR b.supplier_invoice_no ILIKE :q ESCAPE '\\' OR b.supplier ->> 'code' ILIKE :q ESCAPE '\\' "
            "OR b.supplier ->> 'name' ILIKE :q ESCAPE '\\')"
        )
        params["q"] = like_pattern(q)
    body = (
        "FROM commerce.supplier_bills b "
        "JOIN commerce.facilities f ON f.tenant_id = b.tenant_id AND f.id = b.facility_id "
        f"WHERE {' AND '.join(where)}"
    )
    total = (await session.execute(text(f"SELECT count(*) {body}"), params)).scalar_one()  # noqa: S608
    rows = (
        await session.execute(
            text(
                f"SELECT b.* {body} "  # noqa: S608
                f"ORDER BY {order_sql(_COLUMNS, sort, 'b.created_at DESC, b.number DESC')} "
                "LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [BillSummary(**_summary_fields(r)) for r in rows]
    return Page[BillSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/supplier-bills/{bill_id}", summary="A bill with its lines, match, payments and history")
async def get_bill(bill_id: UUID, principal: Reader, session: Session, response: Response) -> BillOut:
    return _respond(response, await out(session, await visible(session, principal, bill_id)))


@router.put("/supplier-bills/{bill_id}", summary="Replace a draft bill (header and lines)")
async def replace_bill(
    bill_id: UUID,
    body: BillIn,
    principal: BillClerk,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> BillOut:
    row = await visible(session, principal, bill_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    header, lines = await _compute(session, principal, body)
    await _check_duplicate(
        session, principal.tenant_id, header["supplier_id"], body.supplier_invoice_no, bill_id
    )
    await _write_lines(session, principal.tenant_id, bill_id, lines)
    row = await docs.update(session, DOC, row, principal.user_id, header)
    return _respond(response, await out(session, row))


@router.post("/supplier-bills/{bill_id}/match", summary="Match a draft bill with its order and receipts")
async def match_bill(
    bill_id: UUID, principal: BillClerk, session: Session, response: Response, if_match: IfMatch = None
) -> BillOut:
    row = await visible(session, principal, bill_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    regime = await load_regime(session, principal.tenant_id)
    require_place(regime, row["place"], "supplier and the buying facility")
    await _order(session, principal, row["purchase_order_id"])
    tolerance = (await load_settings(session, principal.tenant_id)).price_tolerance_pct
    exceptions = await _match(session, row, tolerance)
    values = {
        "status": "exception" if exceptions else "matched",
        "exception_count": exceptions,
        "price_tolerance_pct": tolerance,
        "matched_by": principal.user_id,
        "matched_at": datetime.now(UTC),
        "review_note": None,
    }
    row = await docs.update(session, DOC, row, principal.user_id, values, action="match")
    return _respond(response, await out(session, row))


@router.post("/supplier-bills/{bill_id}/reopen", summary="Take a matched or exception bill back to draft")
async def reopen_bill(
    bill_id: UUID, principal: BillClerk, session: Session, response: Response, if_match: IfMatch = None
) -> BillOut:
    row = await visible(session, principal, bill_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "matched", "exception")
    await _clear_match(session, row)
    values = {"status": "draft", "exception_count": 0, "matched_by": None, "matched_at": None}
    row = await docs.update(session, DOC, row, principal.user_id, values, action="reopen")
    return _respond(response, await out(session, row))


@router.post(
    "/supplier-bills/{bill_id}/approve",
    summary="Approve a matched bill for payment (an approver may override an exception with a reason)",
)
async def approve_bill(
    bill_id: UUID,
    principal: Accountant,
    session: Session,
    response: Response,
    body: ApproveIn | None = None,
    if_match: IfMatch = None,
) -> BillOut:
    row = await visible(session, principal, bill_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "matched", "exception")
    await require_not_own(session, principal, row, "bill")
    reason = body.reason if body else None
    if row["status"] == "exception":
        if not principal.has_any_role(*APPROVE_ROLES):
            raise Forbidden("Only an approver can override a bill exception", code="ROLE_NOT_ALLOWED")
        if reason is None:
            raise ProblemError(
                "Give the reason for overriding the exception", status=422, code="REASON_REQUIRED"
            )
    else:
        # another bill may have claimed the same goods since this one was matched
        if await _match(session, row, Decimal(row["price_tolerance_pct"])):
            raise Conflict(
                "The match changed since the bill was matched: reopen and match it again",
                code="BILL_MATCH_CHANGED",
            )
    values = {
        "status": "approved",
        "approved_by": principal.user_id,
        "approved_at": datetime.now(UTC),
        "override_reason": reason if row["status"] == "exception" else None,
    }
    row = await docs.update(session, DOC, row, principal.user_id, values, action="approve", note=reason)
    await po.refresh_billing(session, principal.tenant_id, row["purchase_order_id"], principal.user_id)
    return _respond(response, await out(session, row))


@router.post("/supplier-bills/{bill_id}/cancel", summary="Cancel a bill that has no payments")
async def cancel_bill(
    bill_id: UUID,
    body: ReasonIn,
    principal: BillClerk,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> BillOut:
    row = await visible(session, principal, bill_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft", "matched", "exception", "approved")
    if Decimal(row["paid_amount"]) > 0:
        raise Conflict("Payments are allocated to this bill", code="BILL_HAS_PAYMENTS")
    was_approved = row["status"] == "approved"
    values = {"status": "cancelled", "review_note": body.reason}
    row = await docs.update(session, DOC, row, principal.user_id, values, action="cancel", note=body.reason)
    if was_approved:
        await po.refresh_billing(session, principal.tenant_id, row["purchase_order_id"], principal.user_id)
    return _respond(response, await out(session, row))
