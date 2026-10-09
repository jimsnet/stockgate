"""Customer orders: what a customer orders from us, at what price and tax, from stock or made to order.

draft → confirmed → in_progress → ready → partially_dispatched → dispatched → invoiced → closed.
Confirming prices and taxes the order and checks the customer's credit: when the tenant wants every order
approved, or the customer's exposure (open orders and unpaid invoices) plus this order is above their credit
limit, the order waits in ``submitted`` for an approver (not its author unless the tenant allows it).
Starting an order hands it to workflow (``commerce.customer_order_changed``): ``from_stock`` lines are
reserved, and ``make`` lines raise a production issue from the SKU's active recipe. Workflow reports what is
reserved and made per line (``workflow.customer_order_progress``); the order is ready once every line is
available. An order is cancelled until something is dispatched; workflow then gives its stock back.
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
    Qty,
    Quantity,
    Rate,
    Reader,
    Row,
    Seller,
    ShortText,
    UnitPrice,
    as_json,
    check_precision,
    facilities_sql,
    like_pattern,
    money,
    require_active,
    require_facility,
    scope_sql,
)
from .einvoice_state import eway_threshold, registration
from .numbering import next_number
from .pricing import Priced, currency_and_rate, price, totals
from .tax import load_regime, place_of_supply, require_place
from .tenant_settings import load as load_settings
from .tenant_settings import profile as load_profile
from .tenant_settings import require_not_own

router = APIRouter(tags=["customer orders"])
DOC = "customer_order"
CHANGED = "commerce.customer_order_changed"
PROGRESS = "workflow.customer_order_progress"
DISPATCHED = "workflow.dispatch_posted"

Status = Literal[
    "draft",
    "submitted",
    "confirmed",
    "in_progress",
    "ready",
    "partially_dispatched",
    "dispatched",
    "invoiced",
    "closed",
    "cancelled",
]
Mode = Literal["from_stock", "make"]
# the order's value counts against the customer's credit from confirmation until it is invoiced
COMMITTED = ("confirmed", "in_progress", "ready", "partially_dispatched", "dispatched")
# workflow holds stock or production for the order
HANDED_OVER = ("in_progress", "ready", "partially_dispatched", "dispatched")
CANCELLABLE = ("draft", "submitted", "confirmed", "in_progress", "ready")
CategoryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_.-]{0,19}$")]
Terms = Annotated[int, Field(ge=0, le=365)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]

# --- models ------------------------------------------------------------------------------------------


class LineIn(Body):
    sku_id: UUID
    mode: Mode = "from_stock"
    quantity: Quantity
    unit_price: Price | None = Field(default=None, description="Defaults to the SKU's sale price")
    tax_category: CategoryCode | None = Field(default=None, description="Defaults to the SKU's category")
    description: LongText | None = None
    due_date: date | None = Field(default=None, description="Defaults to the order's due date")


class OrderIn(Body):
    customer_id: UUID
    facility_id: UUID = Field(description="Where the goods are made or taken from and dispatched")
    currency: CurrencyCode | None = None
    exchange_rate: ExchangeRate | None = None
    order_date: date | None = None
    due_date: date | None = None
    payment_terms_days: Terms | None = None
    customer_ref: ShortText | None = Field(default=None, description="The customer's own order number")
    notes: LongText | None = None
    lines: list[LineIn] = Field(default_factory=list, max_length=200)


class ProductionRef(BaseModel):
    id: UUID
    number: str
    status: str
    sku_id: UUID
    quantity: Qty
    made: Qty


class LineOut(BaseModel):
    id: UUID
    line_no: int
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom_code: str
    description: str | None
    mode: Mode
    quantity: Qty
    unit_price: UnitPrice
    tax_category: str | None
    hsn_code: str | None
    net_amount: Money
    tax_rate: Rate
    tax_amount: Money
    taxes: list[dict[str, str]]
    due_date: date | None
    facility_id: UUID
    reserved_qty: Qty
    made_qty: Qty
    dispatched_qty: Qty
    invoiced_qty: Qty
    available_qty: Qty = Field(description="Reserved (from stock) or made (to order), plus dispatched")
    production: list[ProductionRef]
    problem: dict[str, Any] | None


class OrderSummary(BaseModel):
    id: UUID
    number: str
    status: Status
    customer_id: UUID
    customer_code: str
    customer_name: str
    facility_id: UUID
    facility_code: str
    currency: str
    total: Money
    order_date: date
    due_date: date | None
    customer_ref: str | None
    line_count: int
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime


class CreditOut(BaseModel):
    limit: Money | None
    exposure: Money  # open orders and unpaid invoices before this order, in the base currency
    order: Money  # this order in the base currency
    over: bool


class OrderOut(OrderSummary):
    customer: dict[str, Any]
    facility: dict[str, Any]
    exchange_rate: Rate
    payment_terms_days: int
    notes: str | None
    place: Literal["intra", "inter"] | None
    subtotal: Money
    tax_total: Money
    taxes: list[dict[str, str]]
    approval_reasons: list[str]
    credit: CreditOut | None
    workflow_error: dict[str, Any] | None
    submitted_by: str | None
    submitted_at: datetime | None
    approved_by: str | None
    approved_at: datetime | None
    confirmed_at: datetime | None
    started_at: datetime | None
    closed_at: datetime | None
    review_note: str | None
    lines: list[LineOut]
    history: list[docs.HistoryOut]


class Note(Body):
    note: LongText | None = None


class ReasonIn(Body):
    reason: Reason


# --- reading -----------------------------------------------------------------------------------------


async def lines_of(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT * FROM commerce.customer_order_lines WHERE tenant_id = :t AND customer_order_id = :o "
            "ORDER BY line_no"
        ),
        {"t": row["tenant_id"], "o": row["id"]},
    )
    return list(result.mappings().all())


def available(line: Row) -> Decimal:
    """What can go to the customer: stock held for the line, or what production made for it."""
    held = Decimal(line["reserved_qty"] if line["mode"] == "from_stock" else line["made_qty"])
    return min(held + Decimal(line["dispatched_qty"]), Decimal(line["quantity"]))


def _line_out(line: Row) -> LineOut:
    return LineOut.model_validate(
        {
            **dict(line),
            "taxes": as_json(line["taxes"]),
            "production": as_json(line["production"]),
            "problem": as_json(line["problem"]),
            "available_qty": available(line),
        }
    )


def _summary_fields(row: Row, line_count: int) -> dict[str, Any]:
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
        "currency": row["currency"],
        "total": row["total"],
        "order_date": row["order_date"],
        "due_date": row["due_date"],
        "customer_ref": row["customer_ref"],
        "line_count": line_count,
        "version": row["version"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def out(session: AsyncSession, row: Row) -> OrderOut:
    lines = await lines_of(session, row)
    credit = as_json(row["credit"])
    return OrderOut(
        **_summary_fields(row, len(lines)),
        customer=as_json(row["customer"]),
        facility=as_json(row["facility"]),
        exchange_rate=row["exchange_rate"],
        payment_terms_days=row["payment_terms_days"],
        notes=row["notes"],
        place=row["place"],
        subtotal=row["subtotal"],
        tax_total=row["tax_total"],
        taxes=as_json(row["taxes"]),
        approval_reasons=as_json(row["approval_reasons"]),
        credit=CreditOut.model_validate(credit) if credit else None,
        workflow_error=as_json(row["workflow_error"]),
        submitted_by=row["submitted_by"],
        submitted_at=row["submitted_at"],
        approved_by=row["approved_by"],
        approved_at=row["approved_at"],
        confirmed_at=row["confirmed_at"],
        started_at=row["started_at"],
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
    customer = await catalog.customer(body.customer_id)
    require_active("customer", customer.status, "CUSTOMER_INACTIVE")
    facility = await catalog.facility(body.facility_id)
    require_facility(principal, facility)
    require_active("facility", facility.status, "FACILITY_INACTIVE")
    tenant = await load_profile(session, tenant_id)
    settings = await load_settings(session, tenant_id)
    currency, rate = currency_and_rate(tenant, body.currency, body.exchange_rate, customer.currency)
    regime = await load_regime(session, tenant_id)
    place = place_of_supply(facility.address, customer.shipping, tenant.country)
    on = body.order_date or datetime.now(UTC).date()
    lines: list[dict[str, Any]] = []
    priced: list[Priced] = []
    seen: set[UUID] = set()
    for n, line in enumerate(body.lines, start=1):
        if line.sku_id in seen:
            raise ProblemError(
                "Each SKU may appear once per order", status=422, code="DUPLICATE_SKU", extras={"line": n}
            )
        seen.add(line.sku_id)
        sku = await catalog.sku(line.sku_id)
        require_active("SKU", sku.status, "SKU_INACTIVE")
        check_precision(sku, line.quantity, f"lines[{n}].quantity")
        if line.mode == "make" and sku.item_type not in ("semi_finished", "finished"):
            raise ProblemError(
                f"lines[{n}]: only semi-finished and finished products are made to order",
                status=422,
                code="NOT_MADE",
                extras={"line": n},
            )
        unit_price = line.unit_price if line.unit_price is not None else sku.sale_price
        if unit_price is None:
            raise ProblemError(
                f"lines[{n}] needs a unit price (the SKU has no sale price)",
                status=422,
                code="PRICE_REQUIRED",
                extras={"line": n},
            )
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
                "mode": line.mode,
                "quantity": line.quantity,
                "unit_price": unit_price,
                "tax_category": category,
                "hsn_code": sku.hsn_code,
                "due_date": line.due_date or body.due_date,
                "facility_id": facility.id,
                **amounts.columns(),
            }
        )
    header = {
        "customer_id": customer.id,
        "customer": {**customer.snapshot(), "currency": customer.currency},
        "facility_id": facility.id,
        "facility": facility.snapshot(),
        "currency": currency,
        "exchange_rate": rate,
        "order_date": on,
        "due_date": body.due_date,
        "payment_terms_days": body.payment_terms_days
        if body.payment_terms_days is not None
        else customer.payment_terms_days
        if customer.payment_terms_days is not None
        else settings.default_payment_terms_days,
        "customer_ref": body.customer_ref,
        "notes": body.notes,
        "place": place,
        **totals(priced).columns(),
    }
    return header, lines


async def _write_lines(
    session: AsyncSession, tenant_id: UUID, order_id: UUID, lines: list[dict[str, Any]]
) -> None:
    await session.execute(
        text("DELETE FROM commerce.customer_order_lines WHERE tenant_id = :t AND customer_order_id = :o"),
        {"t": tenant_id, "o": order_id},
    )
    for line in lines:
        await session.execute(
            text(
                "INSERT INTO commerce.customer_order_lines (tenant_id, customer_order_id, id, line_no, "
                "sku_id, sku_code, sku_name, uom_code, description, mode, quantity, unit_price, "
                "tax_category, hsn_code, net_amount, tax_rate, tax_amount, taxes, due_date, facility_id) "
                "VALUES (:t, :o, :id, :line_no, :sku_id, :sku_code, :sku_name, :uom_code, :description, "
                ":mode, :quantity, :unit_price, :tax_category, :hsn_code, :net_amount, :tax_rate, "
                ":tax_amount, CAST(:taxes AS jsonb), :due_date, :facility_id)"
            ),
            {**line, "taxes": docs.jsonable(line["taxes"]), "t": tenant_id, "o": order_id, "id": uuid4()},
        )


async def publish(session: AsyncSession, row: Row, actor: str) -> None:
    """Workflow's copy of the order: which lines to reserve or make, where, and whether it is still on."""
    lines = await lines_of(session, row)
    customer = as_json(row["customer"])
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
            "customer_id": str(row["customer_id"]),
            "customer_code": customer["code"],
            "customer_name": customer["name"],
            "facility_id": str(row["facility_id"]),
            "version": row["version"],
            "lines": [
                {
                    "id": str(line["id"]),
                    "line_no": line["line_no"],
                    "sku_id": str(line["sku_id"]),
                    "mode": line["mode"],
                    "quantity": str(line["quantity"]),
                    "facility_id": str(line["facility_id"]),
                    "due_date": line["due_date"].isoformat() if line["due_date"] else None,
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


# --- credit ------------------------------------------------------------------------------------------


async def exposure(session: AsyncSession, tenant_id: UUID, customer_id: UUID, *, besides: UUID) -> Decimal:
    """What the customer owes or has on order, in the base currency: the uninvoiced part of committed
    orders and the unpaid part of issued invoices (``besides`` is the order being checked)."""
    ordered = (
        await session.execute(
            text(
                "SELECT coalesce(sum((l.quantity - least(l.invoiced_qty, l.quantity)) / l.quantity "
                "* (l.net_amount + l.tax_amount) * o.exchange_rate), 0) "
                "FROM commerce.customer_orders o JOIN commerce.customer_order_lines l "
                "ON l.tenant_id = o.tenant_id AND l.customer_order_id = o.id "
                "WHERE o.tenant_id = :t AND o.customer_id = :c AND o.status = ANY(:s) AND o.id <> :o"
            ),
            {"t": tenant_id, "c": customer_id, "s": list(COMMITTED), "o": besides},
        )
    ).scalar_one()
    return money(Decimal(ordered) + await unpaid_invoices(session, tenant_id, customer_id))


async def unpaid_invoices(session: AsyncSession, tenant_id: UUID, customer_id: UUID) -> Decimal:
    exists = (
        await session.execute(text("SELECT to_regclass('commerce.sales_invoices') IS NOT NULL"))
    ).scalar_one()
    if not exists:
        return Decimal(0)
    owed = (
        await session.execute(
            text(
                "SELECT coalesce(sum((total - paid_amount) * exchange_rate), 0) FROM commerce.sales_invoices "
                "WHERE tenant_id = :t AND customer_id = :c AND status IN ('issued', 'partially_paid')"
            ),
            {"t": tenant_id, "c": customer_id},
        )
    ).scalar_one()
    return Decimal(owed)


async def _credit(session: AsyncSession, row: Row) -> CreditOut:
    customer = await Catalog(session, row["tenant_id"]).customer(row["customer_id"])
    before = await exposure(session, row["tenant_id"], row["customer_id"], besides=row["id"])
    order = money(Decimal(row["total"]) * Decimal(row["exchange_rate"]))
    limit = customer.credit_limit
    return CreditOut(
        limit=limit, exposure=before, order=order, over=limit is not None and before + order > limit
    )


# --- endpoints ---------------------------------------------------------------------------------------


@router.post("/customer-orders", status_code=201, summary="Create a draft customer order")
async def create_order(
    body: OrderIn, principal: Seller, session: Session, request: Request, response: Response
) -> OrderOut:
    header, lines = await _compute(session, principal, body)
    order_id = uuid4()
    number = await next_number(session, principal.tenant_id, "customer_order")
    columns = {**header, "id": order_id, "number": number, "status": "draft"}
    row = await docs.insert(session, DOC, principal, columns)
    await _write_lines(session, principal.tenant_id, order_id, lines)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{order_id}"
    return _respond(response, await out(session, row))


_LINE_COUNT = (
    "(SELECT count(*) FROM commerce.customer_order_lines l "
    "WHERE l.tenant_id = o.tenant_id AND l.customer_order_id = o.id)"
)
_COLUMNS = {
    "number": Col("o.number"),
    "status": Col("o.status", "exact"),
    "customer": Col("concat_ws(' ', o.customer ->> 'code', o.customer ->> 'name')"),
    "facility": Col("o.facility ->> 'code'"),
    "reference": Col("o.customer_ref"),
    "total": Col("o.total", "number"),
    "order_date": Col("o.order_date", "date"),
    "due": Col("o.due_date", "date"),
    "created": Col("o.created_at", "date"),
}


@router.get("/customer-orders", summary="Customer orders, newest first")
async def list_orders(
    principal: Reader,
    session: Session,
    status: Annotated[list[Status] | None, Query()] = None,
    customer_id: UUID | None = None,
    facility_id: FacilityQuery = None,
    q: Annotated[str | None, Query(max_length=100, description="Number, customer or reference")] = None,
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
    if customer_id is not None:
        where.append("o.customer_id = :customer")
        params["customer"] = customer_id
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if q:
        where.append(
            "(o.number ILIKE :q ESCAPE '\\' OR o.customer_ref ILIKE :q ESCAPE '\\' "
            "OR o.customer ->> 'code' ILIKE :q ESCAPE '\\' OR o.customer ->> 'name' ILIKE :q ESCAPE '\\')"
        )
        params["q"] = like_pattern(q)
    body = (
        "FROM commerce.customer_orders o "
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


@router.get("/customer-orders/{order_id}", summary="A customer order with its lines and history")
async def get_order(order_id: UUID, principal: Reader, session: Session, response: Response) -> OrderOut:
    return _respond(response, await out(session, await visible(session, principal, order_id)))


@router.put("/customer-orders/{order_id}", summary="Replace a draft customer order (header and lines)")
async def replace_order(
    order_id: UUID,
    body: OrderIn,
    principal: Seller,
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
    "/customer-orders/{order_id}/confirm",
    summary="Confirm: priced, taxed and credit-checked; waits for an approver when needed",
)
async def confirm_order(
    order_id: UUID, principal: Seller, session: Session, response: Response, if_match: IfMatch = None
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    if not await lines_of(session, row):
        raise ProblemError("An order needs at least one line", status=422, code="NO_LINES")
    catalog = Catalog(session, principal.tenant_id)
    require_active("customer", (await catalog.customer(row["customer_id"])).status, "CUSTOMER_INACTIVE")
    regime = await load_regime(session, principal.tenant_id)
    require_place(regime, row["place"], "customer (shipping address) and the facility")
    credit = await _credit(session, row)
    reasons: list[str] = []
    if (await load_settings(session, principal.tenant_id)).order_approval_required:
        reasons.append("approval_required")
    if credit.over:
        reasons.append("credit_limit")
    now = datetime.now(UTC)
    values: dict[str, Any] = {
        "submitted_by": principal.user_id,
        "submitted_at": now,
        "approval_reasons": reasons,
        "credit": credit.model_dump(mode="json"),
        "review_note": None,
    }
    if reasons:
        values["status"] = "submitted"
    else:
        values |= {"status": "confirmed", "confirmed_at": now, "approved_by": None, "approved_at": None}
    row = await _transition(session, row, principal.user_id, values, action="confirm")
    return _respond(response, await out(session, row))


@router.post("/customer-orders/{order_id}/withdraw", summary="Take a submitted order back to draft")
async def withdraw_order(
    order_id: UUID, principal: Seller, session: Session, response: Response, if_match: IfMatch = None
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "submitted")
    row = await _transition(session, row, principal.user_id, {"status": "draft"}, action="withdraw")
    return _respond(response, await out(session, row))


@router.post(
    "/customer-orders/{order_id}/approve",
    summary="Approve a submitted order (also above the customer's credit limit)",
)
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
    await require_not_own(session, principal, row, "customer order")
    note = body.note if body else None
    now = datetime.now(UTC)
    credit = await _credit(session, row)
    values = {
        "status": "confirmed",
        "approved_by": principal.user_id,
        "approved_at": now,
        "confirmed_at": now,
        "credit": credit.model_dump(mode="json"),
        "review_note": note,
    }
    row = await _transition(session, row, principal.user_id, values, action="approve", note=note)
    return _respond(response, await out(session, row))


@router.post("/customer-orders/{order_id}/reject", summary="Send a submitted order back to its author")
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


@router.post(
    "/customer-orders/{order_id}/start",
    summary="Start fulfilment: workflow reserves stock lines and raises production for make lines",
)
async def start_order(
    order_id: UUID, principal: Seller, session: Session, response: Response, if_match: IfMatch = None
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "confirmed")
    values = {"status": "in_progress", "started_at": datetime.now(UTC), "workflow_error": None}
    row = await _transition(session, row, principal.user_id, values, action="start")
    return _respond(response, await out(session, row))


@router.post(
    "/customer-orders/{order_id}/cancel",
    summary="Cancel an order before anything was dispatched; workflow gives its stock back",
)
async def cancel_order(
    order_id: UUID,
    body: ReasonIn,
    principal: Seller,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, *CANCELLABLE)
    if any(Decimal(line["dispatched_qty"]) > 0 for line in await lines_of(session, row)):
        raise ProblemError(
            "Goods have been dispatched for this order", status=409, code="ORDER_HAS_DISPATCHES"
        )
    values = {"status": "cancelled", "closed_at": datetime.now(UTC), "review_note": body.reason}
    row = await _transition(session, row, principal.user_id, values, action="cancel", note=body.reason)
    return _respond(response, await out(session, row))


# --- workflow's progress -----------------------------------------------------------------------------


def progress_status(status: str, lines: list[Row]) -> str:
    """Before anything is dispatched, an order handed to workflow is ready once every line is available."""
    if status not in ("in_progress", "ready"):
        return status
    if all(available(line) >= Decimal(line["quantity"]) for line in lines):
        return "ready"
    return "in_progress"


async def on_progress(session: AsyncSession, envelope: Envelope) -> None:
    """What workflow holds and has made per line: absolute quantities, the issues raised, any problem."""
    payload = envelope.payload
    try:
        order_id = UUID(str(payload["customer_order_id"]))
    except (KeyError, ValueError):
        return
    row = (
        (
            await session.execute(
                text("SELECT * FROM commerce.customer_orders WHERE tenant_id = :t AND id = :i FOR UPDATE"),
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
                "UPDATE commerce.customer_order_lines SET reserved_qty = :r, made_qty = :m, "
                "production = CAST(:p AS jsonb), problem = CAST(:x AS jsonb) "
                "WHERE tenant_id = :t AND customer_order_id = :o AND id = :i"
            ),
            {
                "t": envelope.tenant_id,
                "o": order_id,
                "i": UUID(str(line["line_id"])),
                "r": Decimal(str(line.get("reserved", "0"))),
                "m": Decimal(str(line.get("made", "0"))),
                "p": docs.jsonable(line.get("production", [])),
                "x": docs.jsonable(line["problem"]) if line.get("problem") else None,
            },
        )
    actor = envelope.actor or "workflow"
    status = progress_status(row["status"], await lines_of(session, row))
    values: dict[str, Any] = {"workflow_error": payload.get("error")}
    if status != row["status"]:
        values["status"] = status
    await docs.update(session, DOC, row, actor, values, action="progress")


async def on_dispatched(session: AsyncSession, envelope: Envelope) -> None:
    """A dispatch left: keep it for invoicing and move the order to (partially) dispatched."""
    p = envelope.payload
    try:
        dispatch_id, order_id = UUID(str(p["id"])), UUID(str(p["customer_order_id"]))
    except (KeyError, ValueError):
        return
    tenant = envelope.tenant_id
    row = (
        (
            await session.execute(
                text("SELECT * FROM commerce.customer_orders WHERE tenant_id = :t AND id = :i FOR UPDATE"),
                {"t": tenant, "i": order_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return
    inserted = (
        await session.execute(
            text(
                "INSERT INTO commerce.dispatches (tenant_id, id, number, customer_order_id, customer_id, "
                "facility_id, dispatched_at, transport, items) VALUES (:t, :i, :n, :o, :c, :f, :at, "
                "CAST(:tr AS jsonb), CAST(:items AS jsonb)) "
                "ON CONFLICT (tenant_id, id) DO NOTHING RETURNING id"
            ),
            {
                "t": tenant,
                "i": dispatch_id,
                "n": p["number"],
                "o": order_id,
                "c": row["customer_id"],
                "f": UUID(str(p["facility_id"])),
                "at": datetime.fromisoformat(p["dispatched_at"]),
                "tr": docs.jsonable(p.get("transport")) if p.get("transport") else None,
                "items": docs.jsonable(p.get("items", [])),
            },
        )
    ).scalar_one_or_none()
    if inserted is None:
        return  # delivered again
    for line in p.get("lines", []):
        params = {
            "t": tenant,
            "d": dispatch_id,
            "o": order_id,
            "l": UUID(str(line["order_line_id"])),
            "sku": UUID(str(line["sku_id"])),
            "q": Decimal(str(line["quantity"])),
        }
        await session.execute(
            text(
                "INSERT INTO commerce.dispatch_lines (tenant_id, dispatch_id, order_line_id, sku_id, "
                "quantity) VALUES (:t, :d, :l, :sku, :q)"
            ),
            params,
        )
        await session.execute(
            text(
                "UPDATE commerce.customer_order_lines SET dispatched_qty = dispatched_qty + :q "
                "WHERE tenant_id = :t AND customer_order_id = :o AND id = :l"
            ),
            params,
        )
    await _eway_need(session, row, dispatch_id, p.get("lines", []))
    values: dict[str, Any] = {}
    if row["status"] in HANDED_OVER:
        lines = await lines_of(session, row)
        done = all(Decimal(line["dispatched_qty"]) >= Decimal(line["quantity"]) for line in lines)
        values["status"] = "dispatched" if done else "partially_dispatched"
    await _transition(session, row, envelope.actor or "workflow", values, action="dispatch", note=p["number"])


async def _eway_need(
    session: AsyncSession, order: Row, dispatch_id: UUID, sent: list[dict[str, Any]]
) -> None:
    """The consignment's value (order prices with tax, in rupees) decides whether it needs an e-way bill.

    The bill itself is generated by IRN once the dispatch's invoice is registered, or entered by hand.
    """
    by_line = {line["id"]: line for line in await lines_of(session, order)}
    value = Decimal(0)
    for item in sent:
        line = by_line.get(UUID(str(item["order_line_id"])))
        if line is None:
            continue
        net = Decimal(str(item["quantity"])) * Decimal(line["unit_price"])
        value += net * (1 + Decimal(line["tax_rate"]) / 100)
    value = (value * Decimal(order["exchange_rate"])).quantize(Decimal("0.01"))
    facility = await Catalog(session, order["tenant_id"]).facility(order["facility_id"])
    reg = await registration(session, order["tenant_id"], facility.tax_id)
    status = "not_configured" if value >= eway_threshold(reg) else "not_applicable"
    await session.execute(
        text("UPDATE commerce.dispatches SET value = :v, eway_status = :s WHERE tenant_id = :t AND id = :d"),
        {"v": value, "s": status, "t": order["tenant_id"], "d": dispatch_id},
    )


def workflow_handlers() -> dict[str, Handler]:
    return {PROGRESS: on_progress, DISPATCHED: on_dispatched}
