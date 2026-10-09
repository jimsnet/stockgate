"""Sales invoices: tax invoices for what posted dispatches sent out.

An invoice bills one or more dispatches of one customer from one facility (each facility is a GST
registration with its own series). A draft takes what its dispatches still have to invoice, priced at the
order lines' prices and taxed as of the invoice date, with the place of supply from the facility's region
and the customer's shipping region. Drafts claim their quantities, so two drafts never bill the same goods.

draft → issued → partially_paid → paid. Issuing numbers the invoice (``numbering.next_invoice_number``),
freezes it and counts its quantities as invoiced on the dispatches and order lines; an order whose goods
are all dispatched and invoiced becomes ``invoiced``, and ``closed`` once its invoices are paid. A draft is
cancelled at any time; an issued invoice only while it has no payments and no registered IRN.
"""

from __future__ import annotations

from collections import defaultdict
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
from wms_common.errors import Conflict, ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.patching import IfMatch, check_version, set_etag

from . import customer_orders as co
from . import documents as docs
from .bills import allocations
from .common import (
    Accountant,
    Body,
    Catalog,
    FacilityQuery,
    LimitQuery,
    LongText,
    Money,
    OffsetQuery,
    Page,
    Qty,
    Rate,
    Reader,
    Row,
    UnitPrice,
    as_json,
    facilities_sql,
    like_pattern,
    require_facility,
    round_to,
    scope_sql,
)
from .einvoice_state import registration, request_irn
from .numbering import next_invoice_number
from .pricing import Priced, price, totals
from .tax import load_regime, place_of_supply, require_place
from .tenant_settings import profile as load_profile

router = APIRouter(tags=["sales invoices"])
DOC = "sales_invoice"

Status = Literal["draft", "issued", "partially_paid", "paid", "cancelled"]
EInvoiceStatus = Literal["not_applicable", "not_configured", "pending", "registered", "failed", "cancelled"]
PAYABLE = ("issued", "partially_paid")
FINAL = ("issued", "partially_paid", "paid")
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
MAX_DISPATCHES = 50

# --- models ------------------------------------------------------------------------------------------


class InvoiceIn(Body):
    dispatch_ids: list[UUID] = Field(min_length=1, max_length=MAX_DISPATCHES)
    invoice_date: date | None = Field(default=None, description="Today when left out")
    due_date: date | None = Field(default=None, description="Invoice date plus the order's payment terms")
    notes: LongText | None = None


class ReasonIn(Body):
    reason: Reason


class LineOut(BaseModel):
    id: UUID
    line_no: int
    dispatch_id: UUID
    dispatch_number: str
    customer_order_id: UUID
    customer_order_number: str
    order_line_id: UUID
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


class InvoiceSummary(BaseModel):
    id: UUID
    number: str | None
    status: Status
    customer_id: UUID
    customer_code: str
    customer_name: str
    facility_id: UUID
    facility_code: str
    invoice_date: date
    due_date: date
    currency: str
    total: Money
    paid_amount: Money
    outstanding: Money
    einvoice_status: EInvoiceStatus
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime


class InvoiceOut(InvoiceSummary):
    customer: dict[str, Any]
    facility: dict[str, Any]
    orders: list[dict[str, Any]]
    dispatches: list[dict[str, Any]]
    payment_terms_days: int
    exchange_rate: Rate
    place: Literal["intra", "inter"] | None
    supply_region: str | None
    subtotal: Money
    tax_total: Money
    round_off: Money
    taxes: list[dict[str, str]]
    notes: str | None
    review_note: str | None
    issued_by: str | None
    issued_at: datetime | None
    cancelled_at: datetime | None
    irn: str | None
    ack_no: str | None
    ack_date: datetime | None
    signed_qr: str | None
    einvoice_error: dict[str, Any] | None
    lines: list[LineOut]
    payments: list[dict[str, Any]]
    history: list[docs.HistoryOut]


class OpenLine(BaseModel):
    order_line_id: UUID
    line_no: int
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom_code: str
    dispatched: Qty
    claimed: Qty  # on issued invoices and drafts
    remaining: Qty
    unit_price: UnitPrice


class OpenDispatch(BaseModel):
    id: UUID
    number: str
    dispatched_at: datetime
    customer_order_id: UUID
    customer_order_number: str
    customer_ref: str | None
    customer_id: UUID
    customer_code: str
    customer_name: str
    facility_id: UUID
    facility_code: str
    currency: str
    lines: list[OpenLine]


# --- reading -----------------------------------------------------------------------------------------


async def lines_of(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT * FROM commerce.sales_invoice_lines WHERE tenant_id = :t AND invoice_id = :i "
            "ORDER BY line_no"
        ),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    return list(result.mappings().all())


def _summary_fields(row: Row) -> dict[str, Any]:
    customer = as_json(row["customer"])
    facility = as_json(row["facility"])
    return {
        "id": row["id"],
        "number": row["number"],
        "status": row["status"],
        "customer_id": row["customer_id"],
        "customer_code": customer["code"],
        "customer_name": customer["name"],
        "facility_id": row["facility_id"],
        "facility_code": facility["code"],
        "invoice_date": row["invoice_date"],
        "due_date": row["due_date"],
        "currency": row["currency"],
        "total": row["total"],
        "paid_amount": row["paid_amount"],
        "outstanding": Decimal(row["total"]) - Decimal(row["paid_amount"]),
        "einvoice_status": row["einvoice_status"],
        "version": row["version"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def out(session: AsyncSession, row: Row) -> InvoiceOut:
    return InvoiceOut(
        **_summary_fields(row),
        customer=as_json(row["customer"]),
        facility=as_json(row["facility"]),
        orders=as_json(row["orders"]),
        dispatches=as_json(row["dispatches"]),
        payment_terms_days=row["payment_terms_days"],
        exchange_rate=row["exchange_rate"],
        place=row["place"],
        supply_region=row["supply_region"],
        subtotal=row["subtotal"],
        tax_total=row["tax_total"],
        round_off=row["round_off"],
        taxes=as_json(row["taxes"]),
        notes=row["notes"],
        review_note=row["review_note"],
        issued_by=row["issued_by"],
        issued_at=row["issued_at"],
        cancelled_at=row["cancelled_at"],
        irn=row["irn"],
        ack_no=row["ack_no"],
        ack_date=row["ack_date"],
        signed_qr=row["signed_qr"],
        einvoice_error=as_json(row["einvoice_error"]),
        lines=[
            LineOut.model_validate({**dict(line), "taxes": as_json(line["taxes"])})
            for line in await lines_of(session, row)
        ],
        payments=await allocations(session, DOC, row),
        history=await docs.history(session, DOC, row),
    )


async def visible(
    session: AsyncSession, principal: Principal, invoice_id: UUID, *, lock: bool = False
) -> Row:
    row = await docs.load(session, DOC, principal.tenant_id, invoice_id, lock=lock)
    facility = await Catalog(session, principal.tenant_id).facility(row["facility_id"])
    require_facility(principal, facility)
    return row


def _respond(response: Response, result: InvoiceOut) -> InvoiceOut:
    set_etag(response, result.version)
    return result


# --- what is left to invoice ---------------------------------------------------------------------------

# quantity of a dispatch line on live invoices (drafts included) other than :besides
_CLAIMED = (
    "SELECT coalesce(sum(il.quantity), 0) FROM commerce.sales_invoice_lines il "
    "JOIN commerce.sales_invoices i ON i.tenant_id = il.tenant_id AND i.id = il.invoice_id "
    "WHERE il.tenant_id = dl.tenant_id AND il.dispatch_id = dl.dispatch_id "
    "AND il.order_line_id = dl.order_line_id AND i.status <> 'cancelled' "
    "AND i.id IS DISTINCT FROM CAST(:besides AS uuid)"
)


async def _open_lines(
    session: AsyncSession, tenant_id: UUID, dispatch_ids: list[UUID], besides: UUID | None, *, lock: bool
) -> list[Row]:
    """Dispatch lines with their order line, what other invoices claim and what is left."""
    if lock:
        await session.execute(
            text(
                "SELECT 1 FROM commerce.dispatch_lines WHERE tenant_id = :t "
                "AND dispatch_id = ANY(CAST(:d AS uuid[])) ORDER BY dispatch_id, order_line_id FOR UPDATE"
            ),
            {"t": tenant_id, "d": dispatch_ids},
        )
    result = await session.execute(
        text(
            f"SELECT dl.dispatch_id, dl.order_line_id, dl.quantity AS dispatched, ({_CLAIMED}) AS claimed, "  # noqa: S608
            "ol.line_no, ol.sku_id, ol.sku_code, ol.sku_name, ol.uom_code, ol.description, ol.unit_price, "
            "ol.tax_category, ol.hsn_code FROM commerce.dispatch_lines dl "
            "JOIN commerce.dispatches d ON d.tenant_id = dl.tenant_id AND d.id = dl.dispatch_id "
            "JOIN commerce.customer_order_lines ol ON ol.tenant_id = dl.tenant_id "
            "AND ol.customer_order_id = d.customer_order_id AND ol.id = dl.order_line_id "
            "WHERE dl.tenant_id = :t AND dl.dispatch_id = ANY(CAST(:d AS uuid[])) "
            "ORDER BY d.dispatched_at, d.number, ol.line_no"
        ),
        {"t": tenant_id, "d": dispatch_ids, "besides": besides},
    )
    return list(result.mappings().all())


@router.get("/invoiceable-dispatches", summary="Posted dispatches with goods still to invoice")
async def invoiceable(
    principal: Reader,
    session: Session,
    customer_id: UUID | None = None,
    facility_id: UUID | None = None,
    limit: LimitQuery = 100,
) -> list[OpenDispatch]:
    params: dict[str, Any] = {"t": principal.tenant_id, "_l": limit}
    where = ["d.tenant_id = :t", "d.invoice_status <> 'invoiced'", scope_sql(principal, "f.path", params)]
    if customer_id is not None:
        where.append("d.customer_id = :c")
        params["c"] = customer_id
    if facility_id is not None:
        where.append("d.facility_id = :f")
        params["f"] = facility_id
    rows = (
        (
            await session.execute(
                text(
                    "SELECT d.*, o.number AS order_number, o.customer_ref, o.currency, o.customer AS party, "  # noqa: S608
                    "f.code AS facility_code FROM commerce.dispatches d JOIN commerce.customer_orders o "
                    "ON o.tenant_id = d.tenant_id AND o.id = d.customer_order_id "
                    "JOIN commerce.facilities f ON f.tenant_id = d.tenant_id AND f.id = d.facility_id "
                    f"WHERE {' AND '.join(where)} ORDER BY d.dispatched_at, d.number LIMIT :_l"
                ),
                params,
            )
        )
        .mappings()
        .all()
    )
    lines = await _open_lines(session, principal.tenant_id, [r["id"] for r in rows], None, lock=False)
    by_dispatch: dict[UUID, list[OpenLine]] = defaultdict(list)
    for line in lines:
        remaining = Decimal(line["dispatched"]) - Decimal(line["claimed"])
        if remaining > 0:
            by_dispatch[line["dispatch_id"]].append(OpenLine(**{**dict(line), "remaining": remaining}))
    found: list[OpenDispatch] = []
    for r in rows:
        if not by_dispatch.get(r["id"]):
            continue
        party = as_json(r["party"])
        found.append(
            OpenDispatch(
                id=r["id"],
                number=r["number"],
                dispatched_at=r["dispatched_at"],
                customer_order_id=r["customer_order_id"],
                customer_order_number=r["order_number"],
                customer_ref=r["customer_ref"],
                customer_id=r["customer_id"],
                customer_code=party["code"],
                customer_name=party["name"],
                facility_id=r["facility_id"],
                facility_code=r["facility_code"],
                currency=r["currency"],
                lines=by_dispatch[r["id"]],
            )
        )
    return found


# --- writing -----------------------------------------------------------------------------------------


async def _compute(
    session: AsyncSession, principal: Principal, body: InvoiceIn, besides: UUID | None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Header and line columns of a draft: everything its dispatches have left, priced on the invoice date."""
    tenant_id = principal.tenant_id
    ids = list(dict.fromkeys(body.dispatch_ids))
    dispatches = (
        (
            await session.execute(
                text(
                    "SELECT d.*, o.number AS order_number, o.customer_ref, o.currency, o.exchange_rate, "
                    "o.payment_terms_days FROM commerce.dispatches d JOIN commerce.customer_orders o "
                    "ON o.tenant_id = d.tenant_id AND o.id = d.customer_order_id "
                    "WHERE d.tenant_id = :t AND d.id = ANY(CAST(:d AS uuid[])) "
                    "ORDER BY d.dispatched_at, d.number"
                ),
                {"t": tenant_id, "d": ids},
            )
        )
        .mappings()
        .all()
    )
    if len(dispatches) != len(ids):
        missing = sorted(str(i) for i in set(ids) - {d["id"] for d in dispatches})
        raise ProblemError(
            "Some dispatches were not found (or are not posted yet)",
            status=422,
            code="DISPATCH_NOT_FOUND",
            extras={"dispatch_ids": missing},
        )
    first = dispatches[0]
    for field, code, what in (
        ("customer_id", "INVOICE_MIXED_CUSTOMERS", "customer"),
        ("facility_id", "INVOICE_MIXED_FACILITIES", "facility"),
        ("currency", "INVOICE_MIXED_CURRENCIES", "currency"),
    ):
        if any(d[field] != first[field] for d in dispatches):
            raise ProblemError(f"An invoice covers dispatches of one {what}", status=422, code=code)
    catalog = Catalog(session, tenant_id)
    customer = await catalog.customer(first["customer_id"])
    facility = await catalog.facility(first["facility_id"])
    require_facility(principal, facility)
    tenant = await load_profile(session, tenant_id)
    regime = await load_regime(session, tenant_id)
    place = place_of_supply(facility.address, customer.shipping, tenant.country)
    on = body.invoice_date or datetime.now(UTC).date()
    numbers = {d["id"]: d for d in dispatches}
    lines: list[dict[str, Any]] = []
    priced: list[Priced] = []
    for open_line in await _open_lines(session, tenant_id, ids, besides, lock=False):
        quantity = Decimal(open_line["dispatched"]) - Decimal(open_line["claimed"])
        if quantity <= 0:
            continue
        dispatch = numbers[open_line["dispatch_id"]]
        amounts = price(
            regime, place, on, quantity, Decimal(open_line["unit_price"]), open_line["tax_category"]
        )
        priced.append(amounts)
        lines.append(
            {
                "line_no": len(lines) + 1,
                "dispatch_id": dispatch["id"],
                "dispatch_number": dispatch["number"],
                "customer_order_id": dispatch["customer_order_id"],
                "customer_order_number": dispatch["order_number"],
                "order_line_id": open_line["order_line_id"],
                "sku_id": open_line["sku_id"],
                "sku_code": open_line["sku_code"],
                "sku_name": open_line["sku_name"],
                "uom_code": open_line["uom_code"],
                "description": open_line["description"],
                "quantity": quantity,
                "unit_price": open_line["unit_price"],
                "tax_category": open_line["tax_category"],
                "hsn_code": open_line["hsn_code"],
                **amounts.columns(),
            }
        )
    if not lines:
        raise Conflict("Everything on these dispatches is already invoiced", code="NOTHING_TO_INVOICE")
    summed = totals(priced)
    total = round_to(summed.total, regime.total_rounding)
    orders = list({d["customer_order_id"]: d for d in dispatches}.values())
    header = {
        "customer_id": customer.id,
        "customer": customer.snapshot(),
        "facility_id": facility.id,
        "facility": facility.snapshot(),
        "orders": [
            {
                "id": str(o["customer_order_id"]),
                "number": o["order_number"],
                "customer_ref": o["customer_ref"],
            }
            for o in orders
        ],
        "dispatches": [
            {
                "id": str(d["id"]),
                "number": d["number"],
                "dispatched_at": d["dispatched_at"].isoformat(),
                "transport": as_json(d["transport"]),
            }
            for d in dispatches
        ],
        "invoice_date": on,
        "due_date": body.due_date or on + timedelta(days=first["payment_terms_days"]),
        "payment_terms_days": first["payment_terms_days"],
        "currency": first["currency"],
        "exchange_rate": first["exchange_rate"],
        "place": place,
        "supply_region": customer.shipping.region,
        "notes": body.notes,
        **summed.columns(),
        "round_off": total - summed.total,
        "total": total,
    }
    return header, lines


async def _write_lines(
    session: AsyncSession, tenant_id: UUID, invoice_id: UUID, lines: list[dict[str, Any]]
) -> None:
    await session.execute(
        text("DELETE FROM commerce.sales_invoice_lines WHERE tenant_id = :t AND invoice_id = :i"),
        {"t": tenant_id, "i": invoice_id},
    )
    for line in lines:
        await session.execute(
            text(
                "INSERT INTO commerce.sales_invoice_lines (tenant_id, invoice_id, id, line_no, dispatch_id, "
                "dispatch_number, customer_order_id, customer_order_number, order_line_id, sku_id, sku_code, "
                "sku_name, uom_code, description, quantity, unit_price, tax_category, hsn_code, net_amount, "
                "tax_rate, tax_amount, taxes) VALUES (:t, :i, :id, :line_no, :dispatch_id, :dispatch_number, "
                ":customer_order_id, :customer_order_number, :order_line_id, :sku_id, :sku_code, :sku_name, "
                ":uom_code, :description, :quantity, :unit_price, :tax_category, :hsn_code, :net_amount, "
                ":tax_rate, :tax_amount, CAST(:taxes AS jsonb))"
            ),
            {**line, "taxes": docs.jsonable(line["taxes"]), "t": tenant_id, "i": invoice_id, "id": uuid4()},
        )


async def _count_invoiced(session: AsyncSession, row: Row, sign: int, actor: str) -> None:
    """Add (issue) or take back (cancel) the invoice's quantities on its dispatches and order lines."""
    tenant_id = row["tenant_id"]
    for line in await lines_of(session, row):
        params = {
            "t": tenant_id,
            "d": line["dispatch_id"],
            "o": line["customer_order_id"],
            "l": line["order_line_id"],
            "q": Decimal(line["quantity"]) * sign,
        }
        await session.execute(
            text(
                "UPDATE commerce.dispatch_lines SET invoiced_qty = invoiced_qty + :q "
                "WHERE tenant_id = :t AND dispatch_id = :d AND order_line_id = :l"
            ),
            params,
        )
        await session.execute(
            text(
                "UPDATE commerce.customer_order_lines SET invoiced_qty = invoiced_qty + :q "
                "WHERE tenant_id = :t AND customer_order_id = :o AND id = :l"
            ),
            params,
        )
    await session.execute(
        text(
            "UPDATE commerce.dispatches d SET invoice_status = CASE "
            "WHEN NOT EXISTS (SELECT 1 FROM commerce.dispatch_lines l WHERE l.tenant_id = d.tenant_id "
            "AND l.dispatch_id = d.id AND l.invoiced_qty < l.quantity) THEN 'invoiced' "
            "WHEN EXISTS (SELECT 1 FROM commerce.dispatch_lines l WHERE l.tenant_id = d.tenant_id "
            "AND l.dispatch_id = d.id AND l.invoiced_qty > 0) THEN 'partially_invoiced' ELSE 'open' END "
            "WHERE d.tenant_id = :t AND d.id = ANY(CAST(:d AS uuid[]))"
        ),
        {"t": tenant_id, "d": [UUID(d["id"]) for d in as_json(row["dispatches"])]},
    )
    await settle_orders(session, row, actor)


async def settle_orders(session: AsyncSession, invoice: Row, actor: str) -> None:
    """Move the invoice's orders between dispatched, invoiced (all billed) and closed (all paid)."""
    tenant_id = invoice["tenant_id"]
    for ref in as_json(invoice["orders"]):
        order = await docs.load(session, co.DOC, tenant_id, UUID(ref["id"]), lock=True)
        if order["status"] not in ("dispatched", "invoiced", "closed"):
            continue
        lines = await co.lines_of(session, order)
        billed = all(Decimal(line["invoiced_qty"]) >= Decimal(line["quantity"]) for line in lines)
        unpaid = (
            await session.execute(
                text(
                    "SELECT count(*) FROM commerce.sales_invoices i WHERE i.tenant_id = :t "
                    "AND i.status IN ('issued', 'partially_paid') AND EXISTS (SELECT 1 FROM "
                    "commerce.sales_invoice_lines l WHERE l.tenant_id = i.tenant_id AND l.invoice_id = i.id "
                    "AND l.customer_order_id = :o)"
                ),
                {"t": tenant_id, "o": order["id"]},
            )
        ).scalar_one()
        status = ("closed" if unpaid == 0 else "invoiced") if billed else "dispatched"
        if status != order["status"]:
            values: dict[str, Any] = {
                "status": status,
                "closed_at": datetime.now(UTC) if status == "closed" else None,
            }
            new = await docs.update(session, co.DOC, order, actor, values, action=status)
            await co.publish(session, new, actor)


# --- endpoints ---------------------------------------------------------------------------------------


@router.post("/sales-invoices", status_code=201, summary="Draft an invoice for one or more dispatches")
async def create_invoice(
    body: InvoiceIn, principal: Accountant, session: Session, request: Request, response: Response
) -> InvoiceOut:
    header, lines = await _compute(session, principal, body, None)
    invoice_id = uuid4()
    row = await docs.insert(session, DOC, principal, {**header, "id": invoice_id, "status": "draft"})
    await _write_lines(session, principal.tenant_id, invoice_id, lines)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{invoice_id}"
    return _respond(response, await out(session, row))


_COLUMNS = {
    "number": Col("i.number"),
    "status": Col("i.status", "exact"),
    "customer": Col("concat_ws(' ', i.customer ->> 'code', i.customer ->> 'name')"),
    "facility": Col("i.facility ->> 'code'"),
    "total": Col("i.total", "number"),
    "outstanding": Col("(i.total - i.paid_amount)", "number"),
    "invoice_date": Col("i.invoice_date", "date"),
    "due": Col("i.due_date", "date"),
    "einvoice": Col("i.einvoice_status", "exact"),
    "created": Col("i.created_at", "date"),
}


@router.get("/sales-invoices", summary="Sales invoices, newest first")
async def list_invoices(
    principal: Reader,
    session: Session,
    status: Annotated[list[Status] | None, Query()] = None,
    customer_id: UUID | None = None,
    customer_order_id: UUID | None = None,
    overdue: Annotated[bool, Query(description="Only unpaid invoices past their due date")] = False,
    facility_id: FacilityQuery = None,
    q: Annotated[str | None, Query(max_length=100, description="Number, customer or order")] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[InvoiceSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["i.tenant_id = :t", scope_sql(principal, "f.path", params)]
    where += filters_sql(_COLUMNS, filters, params)
    if status:
        where.append("i.status = ANY(:status)")
        params["status"] = list(status)
    if customer_id is not None:
        where.append("i.customer_id = :customer")
        params["customer"] = customer_id
    if customer_order_id is not None:
        where.append(
            "EXISTS (SELECT 1 FROM commerce.sales_invoice_lines l WHERE l.tenant_id = i.tenant_id "
            "AND l.invoice_id = i.id AND l.customer_order_id = :order)"
        )
        params["order"] = customer_order_id
    if overdue:
        where.append("i.status = ANY(:payable) AND i.due_date < CURRENT_DATE")
        params["payable"] = list(PAYABLE)
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if q:
        where.append(
            "(i.number ILIKE :q ESCAPE '\\' OR i.customer ->> 'code' ILIKE :q ESCAPE '\\' "
            "OR i.customer ->> 'name' ILIKE :q ESCAPE '\\' OR i.orders::text ILIKE :q ESCAPE '\\')"
        )
        params["q"] = like_pattern(q)
    body = (
        "FROM commerce.sales_invoices i "
        "JOIN commerce.facilities f ON f.tenant_id = i.tenant_id AND f.id = i.facility_id "
        f"WHERE {' AND '.join(where)}"
    )
    total = (await session.execute(text(f"SELECT count(*) {body}"), params)).scalar_one()  # noqa: S608
    rows = (
        await session.execute(
            text(
                f"SELECT i.* {body} "  # noqa: S608
                f"ORDER BY {order_sql(_COLUMNS, sort, 'i.created_at DESC, i.number DESC NULLS FIRST')} "
                "LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [InvoiceSummary(**_summary_fields(r)) for r in rows]
    return Page[InvoiceSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/sales-invoices/{invoice_id}", summary="An invoice with its lines, payments and history")
async def get_invoice(
    invoice_id: UUID, principal: Reader, session: Session, response: Response
) -> InvoiceOut:
    return _respond(response, await out(session, await visible(session, principal, invoice_id)))


@router.put("/sales-invoices/{invoice_id}", summary="Redo a draft invoice (dispatches, dates, notes)")
async def replace_invoice(
    invoice_id: UUID,
    body: InvoiceIn,
    principal: Accountant,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> InvoiceOut:
    row = await visible(session, principal, invoice_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    header, lines = await _compute(session, principal, body, invoice_id)
    await _write_lines(session, principal.tenant_id, invoice_id, lines)
    row = await docs.update(session, DOC, row, principal.user_id, header)
    return _respond(response, await out(session, row))


async def einvoice_status_on_issue(session: AsyncSession, row: Row) -> str:
    """B2C invoices need no IRN; B2B ones go to the portal when their GSTIN's integration is on, and
    otherwise wait for a manual IRN (or the IRP JSON is uploaded by hand)."""
    if not as_json(row["customer"]).get("tax_id"):
        return "not_applicable"
    reg = await registration(session, row["tenant_id"], as_json(row["facility"]).get("tax_id"))
    return "pending" if reg is not None and reg.enabled else "not_configured"


@router.post("/sales-invoices/{invoice_id}/issue", summary="Number and freeze a draft invoice")
async def issue_invoice(
    invoice_id: UUID, principal: Accountant, session: Session, response: Response, if_match: IfMatch = None
) -> InvoiceOut:
    row = await visible(session, principal, invoice_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    regime = await load_regime(session, principal.tenant_id)
    require_place(regime, row["place"], "customer (shipping address) and the facility")
    dispatch_ids = [UUID(d["id"]) for d in as_json(row["dispatches"])]
    left = {
        (r["dispatch_id"], r["order_line_id"]): Decimal(r["dispatched"]) - Decimal(r["claimed"])
        for r in await _open_lines(session, principal.tenant_id, dispatch_ids, invoice_id, lock=True)
    }
    for line in await lines_of(session, row):
        if Decimal(line["quantity"]) > left.get((line["dispatch_id"], line["order_line_id"]), Decimal(0)):
            raise Conflict(
                f"Line {line['line_no']} bills more than {line['dispatch_number']} has left to invoice: "
                "redo the draft",
                code="INVOICE_OVER_DISPATCH",
                extras={"line": line["line_no"]},
            )
    number = await next_invoice_number(session, principal.tenant_id, row["facility_id"], row["invoice_date"])
    values = {
        "status": "issued",
        "number": number,
        "issued_by": principal.user_id,
        "issued_at": datetime.now(UTC),
        "einvoice_status": await einvoice_status_on_issue(session, row),
    }
    row = await docs.update(session, DOC, row, principal.user_id, values, action="issue", note=number)
    await _count_invoiced(session, row, 1, principal.user_id)
    if row["einvoice_status"] == "pending":
        await request_irn(session, principal.tenant_id, invoice_id, principal.user_id)
    return _respond(response, await out(session, row))


@router.post(
    "/sales-invoices/{invoice_id}/cancel",
    summary="Cancel a draft, or an issued invoice without payments or a registered IRN",
)
async def cancel_invoice(
    invoice_id: UUID,
    body: ReasonIn,
    principal: Accountant,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> InvoiceOut:
    row = await visible(session, principal, invoice_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft", "issued")
    if Decimal(row["paid_amount"]) > 0:
        raise Conflict("Payments are allocated to this invoice", code="INVOICE_HAS_PAYMENTS")
    if row["einvoice_status"] in ("pending", "registered"):
        raise Conflict(
            "The invoice is registered for e-invoicing: cancel its IRN on the portal first",
            code="EINVOICE_REGISTERED",
        )
    was_issued = row["status"] == "issued"
    values: dict[str, Any] = {
        "status": "cancelled",
        "review_note": body.reason,
        "cancelled_at": datetime.now(UTC),
    }
    row = await docs.update(session, DOC, row, principal.user_id, values, action="cancel", note=body.reason)
    if was_issued:
        await _count_invoiced(session, row, -1, principal.user_id)
    return _respond(response, await out(session, row))
