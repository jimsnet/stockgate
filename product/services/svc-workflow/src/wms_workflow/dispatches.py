"""Dispatches (delivery notes, DN-): goods leaving to a customer against a customer order.

draft → (reserve) reserving → ready → (dispatch) dispatching → dispatched; a draft or ready dispatch may be
cancelled (releasing what it reserved itself). A dispatch takes chosen quantities of the order's lines, never
more than is left to dispatch (ordered − dispatched − on other open dispatches).

Reserving allots stock first from the order's own reservations (``from_stock`` lines, reserved when the
order started) and asks inventory to reserve the rest for the dispatch (FEFO in the order's facility; this
is how made-to-order goods are taken once production has put them in stock). Operators confirm picks by
scanning (only allotted stock can be picked). Posting sends one ``dispatch`` transaction: inventory takes
only QC-passed, unexpired stock and records the customer and order against every batch. When it is posted
the order's dispatched quantities move on here, and ``workflow.dispatch_posted`` tells commerce (which
moves the order to partially dispatched / dispatched and invoices from it).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import Conflict, ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.outbox import enqueue_event
from wms_common.patching import IfMatch, check_version, set_etag

from . import customer_orders as orders
from . import documents as docs
from .common import (
    Body,
    Catalog,
    FacilityQuery,
    LimitQuery,
    LongText,
    OffsetQuery,
    Operator,
    Page,
    Qty,
    Quantity,
    Reader,
    Row,
    ShortText,
    check_precision,
    facilities_sql,
    like_pattern,
    scope_sql,
)
from .documents import ProblemOut

router = APIRouter(tags=["dispatches"])
DOC = "dispatch"
POSTED = "workflow.dispatch_posted"
Status = Literal["draft", "reserving", "ready", "dispatching", "dispatched", "releasing", "cancelled"]
_OPEN = ("draft", "reserving", "ready", "dispatching", "releasing")
# order statuses from which goods may be dispatched
_DISPATCHABLE = ("in_progress", "ready", "partially_dispatched")
MAX_LINES = 200

# --- models ----------------------------------------------------------------------------------------


class TransportIn(Body):
    """How the goods travel (printed on the delivery note; needed for an e-way bill)."""

    mode: Literal["road", "rail", "air", "ship"] = "road"
    vehicle_number: (
        Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9 -]{4,20}$")] | None
    ) = None
    transporter_name: ShortText | None = None
    transporter_id: (
        Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9]{1,20}$")] | None
    ) = None
    document_number: ShortText | None = Field(default=None, description="LR / RR / AWB number")
    document_date: date | None = None
    distance_km: Annotated[int, Field(ge=0, le=4000)] | None = None


class DispatchLineIn(Body):
    order_line_id: UUID
    quantity: Quantity


class DispatchIn(Body):
    customer_order_id: UUID
    lines: list[DispatchLineIn] = Field(min_length=1, max_length=MAX_LINES)
    transport: TransportIn | None = None
    notes: LongText | None = None

    @model_validator(mode="after")
    def _unique(self) -> DispatchIn:
        seen: set[UUID] = set()
        for line in self.lines:
            if line.order_line_id in seen:
                raise ValueError("an order line can be listed only once")
            seen.add(line.order_line_id)
        return self


class DispatchLineOut(BaseModel):
    id: UUID
    line_no: int
    order_line_id: UUID
    order_line_no: int
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom_code: str
    mode: str
    quantity: Qty
    dispatched_quantity: Qty


class AllocationOut(BaseModel):
    reservation_id: UUID
    source: Literal["order", "dispatch"]
    stock_item_id: UUID
    code: str
    sku_id: UUID
    facility_id: UUID
    store_id: UUID
    quantity: Qty
    picked_quantity: Qty
    status: str
    expiry_date: date | None


class DispatchItemOut(BaseModel):
    stock_item_id: UUID
    code: str
    item_kind: str
    sku_id: UUID
    sku_code: str
    quantity: Qty
    expiry_date: date | None


class DispatchSummary(BaseModel):
    id: UUID
    number: str
    status: Status
    customer_order_id: UUID
    customer_order_number: str
    customer_id: UUID
    customer_code: str
    customer_name: str
    facility_id: UUID
    facility_code: str
    line_count: int
    dispatched_at: datetime | None
    last_error: ProblemOut | None
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime


class DispatchOut(DispatchSummary):
    transport: dict[str, Any] | None
    notes: str | None
    lines: list[DispatchLineOut]
    allocations: list[AllocationOut]
    items: list[DispatchItemOut]


class PlanLineOut(BaseModel):
    """What can still go out on an order line."""

    order_line_id: UUID
    line_no: int
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom_code: str
    mode: str
    ordered: Qty
    dispatched: Qty
    on_open_dispatches: Qty
    remaining: Qty
    held: Qty  # the order's own reservations not yet allotted to a dispatch


class PlanOut(BaseModel):
    customer_order_id: UUID
    number: str
    order_status: str
    customer_code: str
    customer_name: str
    facility_id: UUID
    lines: list[PlanLineOut]


# --- reading -------------------------------------------------------------------------------------------

_LINE_COUNT = (
    "(SELECT count(*) FROM workflow.dispatch_lines l WHERE l.tenant_id = x.tenant_id "
    "AND l.dispatch_id = x.id) AS line_count"
)
_FROM = (
    "FROM workflow.dispatches x "
    "JOIN workflow.facilities f ON f.tenant_id = x.tenant_id AND f.id = x.facility_id "
)
_SUMMARY = (
    "id", "number", "status", "customer_order_id", "customer_order_number", "customer_id", "customer_code",
    "customer_name", "facility_id", "dispatched_at", "version", "created_by", "created_at", "updated_at",
)  # fmt: skip


def _summary_fields(row: Row) -> dict[str, Any]:
    return {
        **{k: row[k] for k in _SUMMARY},
        "facility_code": row["facility_code"],
        "line_count": row["line_count"],
        "last_error": docs.last_error(row),
    }


async def _lines(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT l.*, ol.line_no AS order_line_no, ol.mode, coalesce(s.sku_code, '?') AS sku_code, "
            "coalesce(s.name, '') AS sku_name, coalesce(s.base_uom_code, '') AS uom_code "
            "FROM workflow.dispatch_lines l "
            "JOIN workflow.customer_order_lines ol ON ol.tenant_id = l.tenant_id AND ol.id = l.order_line_id "
            "LEFT JOIN workflow.skus s ON s.tenant_id = l.tenant_id AND s.id = l.sku_id "
            "WHERE l.tenant_id = :t AND l.dispatch_id = :d ORDER BY l.line_no"
        ),
        {"t": row["tenant_id"], "d": row["id"]},
    )
    return list(result.mappings().all())


async def allocations(session: AsyncSession, row: Row, *, active_only: bool = False) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT * FROM workflow.dispatch_allocations WHERE tenant_id = :t AND dispatch_id = :d "  # noqa: S608
            + ("AND status = 'active' " if active_only else "")
            + "ORDER BY sku_id, expiry_date NULLS LAST, code"
        ),
        {"t": row["tenant_id"], "d": row["id"]},
    )
    return list(result.mappings().all())


async def _items(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT i.*, coalesce(s.sku_code, '?') AS sku_code FROM workflow.dispatch_items i "
            "LEFT JOIN workflow.skus s ON s.tenant_id = i.tenant_id AND s.id = i.sku_id "
            "WHERE i.tenant_id = :t AND i.dispatch_id = :d ORDER BY s.sku_code, i.code"
        ),
        {"t": row["tenant_id"], "d": row["id"]},
    )
    return list(result.mappings().all())


async def _out(session: AsyncSession, row: Row) -> DispatchOut:
    summary = (
        (
            await session.execute(
                text(f"SELECT x.*, f.code AS facility_code, {_LINE_COUNT} {_FROM} "  # noqa: S608
                     "WHERE x.tenant_id = :t AND x.id = :i"),
                {"t": row["tenant_id"], "i": row["id"]},
            )
        )
        .mappings()
        .one()
    )  # fmt: skip
    return DispatchOut(
        **_summary_fields(summary),
        transport=row["transport"],
        notes=row["notes"],
        lines=[DispatchLineOut.model_validate(dict(r)) for r in await _lines(session, row)],
        allocations=[AllocationOut.model_validate(dict(r)) for r in await allocations(session, row)],
        items=[DispatchItemOut.model_validate(dict(r)) for r in await _items(session, row)],
    )


async def visible(
    session: AsyncSession, principal: Principal, dispatch_id: UUID, *, lock: bool = False
) -> Row:
    row = await docs.load(session, DOC, principal.tenant_id, dispatch_id, lock=lock)
    principal.require_facility(
        (await Catalog(session, principal.tenant_id).facility(row["facility_id"])).path
    )
    return row


async def _respond(session: AsyncSession, response: Response, row: Row) -> DispatchOut:
    out = await _out(session, row)
    set_etag(response, out.version)
    return out


# --- what is left to dispatch --------------------------------------------------------------------------


async def _on_open_dispatches(
    session: AsyncSession, order: Row, *, besides: UUID | None
) -> dict[UUID, Decimal]:
    rows = await session.execute(
        text(
            "SELECT l.order_line_id, sum(l.quantity) AS q FROM workflow.dispatch_lines l "
            "JOIN workflow.dispatches x ON x.tenant_id = l.tenant_id AND x.id = l.dispatch_id "
            "WHERE x.tenant_id = :t AND x.customer_order_id = :o AND x.status = ANY(:open) "
            "AND x.id IS DISTINCT FROM :besides GROUP BY l.order_line_id"
        ),
        {"t": order["tenant_id"], "o": order["id"], "open": list(_OPEN), "besides": besides},
    )
    return {r["order_line_id"]: Decimal(r["q"]) for r in rows.mappings()}


async def _allotted_elsewhere(
    session: AsyncSession, tenant_id: UUID, besides: UUID | None
) -> dict[UUID, Decimal]:
    """Of each reservation, what open dispatches (other than ``besides``) have already taken."""
    rows = await session.execute(
        text(
            "SELECT reservation_id, sum(quantity) AS q FROM workflow.dispatch_allocations "
            "WHERE tenant_id = :t AND status = 'active' AND source = 'order' "
            "AND dispatch_id IS DISTINCT FROM :besides GROUP BY reservation_id"
        ),
        {"t": tenant_id, "besides": besides},
    )
    return {r["reservation_id"]: Decimal(r["q"]) for r in rows.mappings()}


async def _held(
    session: AsyncSession, order: Row, besides: UUID | None
) -> dict[UUID, list[tuple[Row, Decimal]]]:
    """The order's active reservations per SKU with what is still free of them (FEFO order)."""
    taken = await _allotted_elsewhere(session, order["tenant_id"], besides)
    out: dict[UUID, list[tuple[Row, Decimal]]] = defaultdict(list)
    for r in await orders.reservations(session, order, active_only=True):
        free = Decimal(r["open_quantity"]) - taken.get(r["id"], Decimal(0))
        if free > 0:
            out[r["sku_id"]].append((r, free))
    return out


@router.get(
    "/customer-orders/{order_id}/dispatchable",
    summary="What can still be dispatched on each line of a customer order",
)
async def dispatchable(order_id: UUID, principal: Reader, session: Session) -> PlanOut:
    order = await orders.visible(session, principal, order_id)
    open_qty = await _on_open_dispatches(session, order, besides=None)
    held = await _held(session, order, None)
    lines = []
    for line in await _order_lines(session, order):
        ordered, sent = Decimal(line["quantity"]), Decimal(line["dispatched_quantity"])
        pending = open_qty.get(line["id"], Decimal(0))
        lines.append(
            PlanLineOut(
                order_line_id=line["id"],
                line_no=line["line_no"],
                sku_id=line["sku_id"],
                sku_code=line["sku_code"],
                sku_name=line["sku_name"],
                uom_code=line["uom_code"],
                mode=line["mode"],
                ordered=ordered,
                dispatched=sent,
                on_open_dispatches=pending,
                remaining=max(ordered - sent - pending, Decimal(0)),
                held=sum((free for _, free in held.get(line["sku_id"], [])), Decimal(0)),
            )
        )
    return PlanOut(
        customer_order_id=order["id"],
        number=order["number"],
        order_status=order["order_status"],
        customer_code=order["customer_code"],
        customer_name=order["customer_name"],
        facility_id=order["facility_id"],
        lines=lines,
    )


async def _order_lines(session: AsyncSession, order: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT l.*, coalesce(s.sku_code, '?') AS sku_code, coalesce(s.name, '') AS sku_name, "
            "coalesce(s.base_uom_code, '') AS uom_code FROM workflow.customer_order_lines l "
            "LEFT JOIN workflow.skus s ON s.tenant_id = l.tenant_id AND s.id = l.sku_id "
            "WHERE l.tenant_id = :t AND l.customer_order_id = :o ORDER BY l.line_no"
        ),
        {"t": order["tenant_id"], "o": order["id"]},
    )
    return list(result.mappings().all())


async def _check(
    session: AsyncSession, principal: Principal, body: DispatchIn, besides: UUID | None
) -> tuple[Row, list[tuple[Row, Decimal]]]:
    order = await orders.visible(session, principal, body.customer_order_id, lock=True)
    if order["order_status"] not in _DISPATCHABLE:
        raise Conflict(
            f"The order is {order['order_status']}",
            code="ORDER_NOT_DISPATCHABLE",
            extras={"status": order["order_status"]},
        )
    by_id = {line["id"]: line for line in await _order_lines(session, order)}
    open_qty = await _on_open_dispatches(session, order, besides=besides)
    catalog = Catalog(session, principal.tenant_id)
    out: list[tuple[Row, Decimal]] = []
    for n, item in enumerate(body.lines):
        line = by_id.get(item.order_line_id)
        if line is None:
            raise ProblemError(
                f"lines[{n}] is not a line of {order['number']}",
                status=422,
                code="UNKNOWN_LINE",
                extras={"line": n},
            )
        check_precision(await catalog.sku(line["sku_id"]), item.quantity, f"lines[{n}].quantity")
        left = (
            Decimal(line["quantity"])
            - Decimal(line["dispatched_quantity"])
            - open_qty.get(line["id"], Decimal(0))
        )
        if item.quantity > left:
            raise ProblemError(
                f"lines[{n}]: only {left} is left to dispatch",
                status=422,
                code="OVER_DISPATCH",
                extras={"line": n, "left": str(max(left, Decimal(0)))},
            )
        out.append((line, item.quantity))
    return order, out


async def _write_lines(session: AsyncSession, row: Row, lines: list[tuple[Row, Decimal]]) -> None:
    await session.execute(
        text("DELETE FROM workflow.dispatch_lines WHERE tenant_id = :t AND dispatch_id = :d"),
        {"t": row["tenant_id"], "d": row["id"]},
    )
    for n, (line, quantity) in enumerate(lines, start=1):
        await session.execute(
            text(
                "INSERT INTO workflow.dispatch_lines (tenant_id, dispatch_id, id, line_no, order_line_id, "
                "sku_id, quantity) VALUES (:t, :d, :i, :n, :ol, :sku, :q)"
            ),
            {
                "t": row["tenant_id"],
                "d": row["id"],
                "i": uuid4(),
                "n": n,
                "ol": line["id"],
                "sku": line["sku_id"],
                "q": quantity,
            },
        )


def _transport(body: DispatchIn | TransportIn | None) -> dict[str, Any] | None:
    transport = body.transport if isinstance(body, DispatchIn) else body
    return transport.model_dump(mode="json", exclude_none=True) if transport else None


# --- endpoints -----------------------------------------------------------------------------------------


@router.post("/dispatches", status_code=201, summary="Start a dispatch for a customer order (draft)")
async def create_dispatch(
    body: DispatchIn, principal: Operator, session: Session, request: Request, response: Response
) -> DispatchOut:
    order, lines = await _check(session, principal, body, None)
    dispatch_id = uuid4()
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO workflow.dispatches (tenant_id, id, number, status, customer_order_id, "
                    "customer_order_number, customer_id, customer_code, customer_name, facility_id, "
                    "transport, notes, created_by, updated_by) VALUES (:t, :id, :n, 'draft', :o, :on, :c, "
                    ":cc, :cn, :f, CAST(:tr AS jsonb), :notes, :a, :a) RETURNING *"
                ),
                {
                    "t": principal.tenant_id,
                    "id": dispatch_id,
                    "n": await docs.next_number(session, principal.tenant_id, DOC),
                    "o": order["id"],
                    "on": order["number"],
                    "c": order["customer_id"],
                    "cc": order["customer_code"],
                    "cn": order["customer_name"],
                    "f": order["facility_id"],
                    "tr": docs.jsonable(_transport(body)),
                    "notes": body.notes,
                    "a": principal.user_id,
                },
            )
        )
        .mappings()
        .one()
    )
    await _write_lines(session, row, lines)
    await docs.status_changed(session, DOC, row, principal.user_id, previous=None)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{dispatch_id}"
    return await _respond(session, response, row)


_COLUMNS = {
    "number": Col("x.number"),
    "status": Col("x.status", "exact"),
    "order": Col("x.customer_order_number"),
    "customer": Col("x.customer_code"),
    "facility": Col("f.code"),
    "created": Col("x.created_at", "date"),
    "dispatched": Col("x.dispatched_at", "date"),
}


@router.get("/dispatches", summary="Dispatches, newest first")
async def list_dispatches(
    principal: Reader,
    session: Session,
    status: Annotated[list[Status] | None, Query()] = None,
    customer_order_id: UUID | None = None,
    customer_id: UUID | None = None,
    facility_id: FacilityQuery = None,
    q: Annotated[str | None, Query(max_length=100, description="Dispatch or order number, customer")] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[DispatchSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["x.tenant_id = :t", scope_sql(principal, "f.path", params)]
    where += filters_sql(_COLUMNS, filters, params)
    if status:
        where.append("x.status = ANY(:status)")
        params["status"] = list(status)
    if customer_order_id is not None:
        where.append("x.customer_order_id = :o")
        params["o"] = customer_order_id
    if customer_id is not None:
        where.append("x.customer_id = :c")
        params["c"] = customer_id
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if q:
        where.append(
            "(x.number ILIKE :q ESCAPE '\\' OR x.customer_order_number ILIKE :q ESCAPE '\\' "
            "OR x.customer_code ILIKE :q ESCAPE '\\' OR x.customer_name ILIKE :q ESCAPE '\\')"
        )
        params["q"] = like_pattern(q)
    condition = " AND ".join(where)
    total = (
        await session.execute(text(f"SELECT count(*) {_FROM} WHERE {condition}"), params)  # noqa: S608
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT x.*, f.code AS facility_code, {_LINE_COUNT} {_FROM} "  # noqa: S608
                f"WHERE {condition} "
                f"ORDER BY {order_sql(_COLUMNS, sort, 'x.created_at DESC, x.number DESC')} "
                "LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [DispatchSummary(**_summary_fields(r)) for r in rows]
    return Page[DispatchSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/dispatches/{dispatch_id}", summary="A dispatch with its lines, allotted stock and what left")
async def get_dispatch(
    dispatch_id: UUID, principal: Reader, session: Session, response: Response
) -> DispatchOut:
    return await _respond(session, response, await visible(session, principal, dispatch_id))


@router.put("/dispatches/{dispatch_id}", summary="Replace a draft dispatch")
async def replace_dispatch(
    dispatch_id: UUID,
    body: DispatchIn,
    principal: Operator,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> DispatchOut:
    row = await visible(session, principal, dispatch_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    if body.customer_order_id != row["customer_order_id"]:
        raise ProblemError("A dispatch stays with its order", status=422, code="ORDER_CHANGED")
    _, lines = await _check(session, principal, body, row["id"])
    await _write_lines(session, row, lines)
    values = {"transport": _transport(body), "notes": body.notes}
    row = await docs.update(session, DOC, row, principal.user_id, values)
    return await _respond(session, response, row)


@router.put("/dispatches/{dispatch_id}/transport", summary="Set how the goods travel (until dispatched)")
async def set_transport(
    dispatch_id: UUID,
    body: TransportIn,
    principal: Operator,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> DispatchOut:
    row = await visible(session, principal, dispatch_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft", "ready")
    row = await docs.update(session, DOC, row, principal.user_id, {"transport": _transport(body)})
    return await _respond(session, response, row)


@router.post(
    "/dispatches/{dispatch_id}/reserve",
    status_code=202,
    summary="Allot stock: the order's reservations first, the rest reserved by inventory",
)
async def reserve_dispatch(
    dispatch_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> DispatchOut:
    row = await visible(session, principal, dispatch_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    order = await orders.load(session, principal.tenant_id, row["customer_order_id"], lock=True)
    if order["order_status"] not in _DISPATCHABLE:
        raise Conflict(
            f"The order is {order['order_status']}",
            code="ORDER_NOT_DISPATCHABLE",
            extras={"status": order["order_status"]},
        )
    held = await _held(session, order, row["id"])
    to_reserve = []
    for line in await _lines(session, row):
        need = Decimal(line["quantity"])
        for reservation, free in held.get(line["sku_id"], []):
            take = min(need, free)
            if take <= 0:
                continue
            await _allot(session, row, reservation, "order", take)
            need -= take
        if need > 0:
            to_reserve.append(
                {
                    "sku_id": str(line["sku_id"]),
                    "strategy": "fefo",
                    "quantity": str(need),
                    "facility_id": str(row["facility_id"]),
                }
            )
    if to_reserve:
        row = await docs.request_posting(
            session, principal, DOC, row, action="reserve",
            transaction={"kind": "reserve", "lines": to_reserve}, status="reserving",
        )  # fmt: skip
    else:
        row = await docs.update(session, DOC, row, principal.user_id, {"status": "ready", "last_error": None})
        response.status_code = 200
    return await _respond(session, response, row)


async def _allot(
    session: AsyncSession, row: Row, r: Row | dict[str, Any], source: str, quantity: Decimal
) -> None:
    expiry = r.get("expiry_date")
    await session.execute(
        text(
            "INSERT INTO workflow.dispatch_allocations (tenant_id, dispatch_id, reservation_id, source, "
            "stock_item_id, code, sku_id, facility_id, store_id, quantity, status, expiry_date) "
            "VALUES (:t, :d, :r, :src, :item, :code, :sku, :f, :s, :q, 'active', :exp) "
            "ON CONFLICT (tenant_id, dispatch_id, reservation_id) DO UPDATE SET "
            "quantity = EXCLUDED.quantity, status = 'active'"
        ),
        {
            "t": row["tenant_id"],
            "d": row["id"],
            "r": UUID(str(r["id"])),
            "src": source,
            "item": UUID(str(r["stock_item_id"])),
            "code": r["code"],
            "sku": UUID(str(r["sku_id"])),
            "f": UUID(str(r["facility_id"])),
            "s": UUID(str(r["store_id"])),
            "q": quantity,
            "exp": date.fromisoformat(expiry) if isinstance(expiry, str) else expiry,
        },
    )


@router.post(
    "/dispatches/{dispatch_id}/dispatch", status_code=202, summary="Dispatch: inventory takes the stock out"
)
async def post_dispatch(
    dispatch_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> DispatchOut:
    row = await visible(session, principal, dispatch_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "ready")
    lines = [
        {
            "stock_item_id": str(a["stock_item_id"]),
            "facility_id": str(a["facility_id"]),
            "store_id": str(a["store_id"]),
            "quantity": str(a["quantity"]),
            "reservation_id": str(a["reservation_id"]),
        }
        for a in await allocations(session, row, active_only=True)
    ]
    if not lines:
        raise Conflict("Nothing is allotted to this dispatch", code="NOTHING_RESERVED")
    transaction = {
        "kind": "dispatch",
        "lines": lines,
        "customer_id": str(row["customer_id"]),
        "customer_code": row["customer_code"],
        "customer_name": row["customer_name"],
        "customer_order_id": str(row["customer_order_id"]),
        "customer_order_number": row["customer_order_number"],
    }
    row = await docs.request_posting(
        session, principal, DOC, row, action="dispatch", transaction=transaction, status="dispatching"
    )
    return await _respond(session, response, row)


@router.post("/dispatches/{dispatch_id}/cancel", summary="Cancel a dispatch that has not left")
async def cancel_dispatch(
    dispatch_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> DispatchOut:
    row = await visible(session, principal, dispatch_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft", "ready")
    own = [a for a in await allocations(session, row, active_only=True) if a["source"] == "dispatch"]
    if own:
        release = [{"reservation_id": str(a["reservation_id"])} for a in own]
        row = await docs.request_posting(
            session, principal, DOC, row, action="release", transaction={"kind": "release", "lines": release},
            status="releasing",
        )  # fmt: skip
        response.status_code = 202
    else:
        row = await _cancel(session, row, principal.user_id)
    return await _respond(session, response, row)


async def _cancel(session: AsyncSession, row: Row, actor: str) -> Row:
    """What the dispatch held goes back: the order keeps its reservations, its own were released."""
    await session.execute(
        text(
            "UPDATE workflow.dispatch_allocations SET status = 'released' "
            "WHERE tenant_id = :t AND dispatch_id = :d AND status = 'active'"
        ),
        {"t": row["tenant_id"], "d": row["id"]},
    )
    values = {"status": "cancelled", "pending_key": None, "cancelled_at": datetime.now(UTC)}
    return await docs.update(session, DOC, row, actor, values)


# --- picking by scan -----------------------------------------------------------------------------------


async def scan_pick(
    session: AsyncSession, principal: Principal, dispatch_id: UUID, code: str, quantity: Decimal | None
) -> tuple[Row, list[dict[str, str]]]:
    """Record that scanned stock was picked for a dispatch. Only allotted stock can be picked."""
    row = await visible(session, principal, dispatch_id, lock=True)
    docs.require_status(row, "ready")
    active = await allocations(session, row, active_only=True)
    matched = [a for a in active if a["code"] == code or a["code"].startswith(code + "-")]
    if not matched:
        suggestions = [a["code"] for a in active if Decimal(a["quantity"]) > Decimal(a["picked_quantity"])]
        raise Conflict(
            "This stock is not allotted to this dispatch; pick one of the suggested codes",
            code="NOT_ALLOTTED",
            extras={"code": code, "suggested": suggestions[:10]},
        )
    if quantity is not None and len(matched) != 1:
        raise ProblemError("A quantity needs the code of one stock item", status=422, code="SCAN_TOO_BROAD")
    picked: list[dict[str, str]] = []
    for a in matched:
        left = Decimal(a["quantity"]) - Decimal(a["picked_quantity"])
        take = left if quantity is None else quantity
        if take > left:
            raise Conflict(
                "More than is left to pick from this stock",
                code="PICK_TOO_LARGE",
                extras={"left": str(left), "code": a["code"]},
            )
        if take <= 0:
            continue
        check_precision(await Catalog(session, principal.tenant_id).sku(a["sku_id"]), take)
        await session.execute(
            text(
                "UPDATE workflow.dispatch_allocations SET picked_quantity = picked_quantity + :q "
                "WHERE tenant_id = :t AND dispatch_id = :d AND reservation_id = :r"
            ),
            {"q": take, "t": row["tenant_id"], "d": row["id"], "r": a["reservation_id"]},
        )
        picked.append({"code": a["code"], "quantity": str(take)})
    if not picked:
        raise Conflict("This stock has already been picked", code="ALREADY_PICKED", extras={"code": code})
    row = await docs.update(session, DOC, row, principal.user_id, {})
    return row, picked


async def left_to_pick(session: AsyncSession, row: Row) -> Decimal:
    return sum(
        (
            Decimal(a["quantity"]) - Decimal(a["picked_quantity"])
            for a in await allocations(session, row, active_only=True)
        ),
        Decimal(0),
    )


# --- inventory's answers -------------------------------------------------------------------------------


async def _sync_order_reservations(session: AsyncSession, row: Row, payload: dict[str, Any]) -> None:
    """Dispatching draws on the order's reservations: keep the order's copy of them current."""
    for r in payload.get("reservations", []):
        await session.execute(
            text(
                "UPDATE workflow.order_reservations SET open_quantity = :o, status = :s "
                "WHERE tenant_id = :t AND id = :i"
            ),
            {"o": Decimal(r["open_quantity"]), "s": r["status"], "t": row["tenant_id"], "i": UUID(r["id"])},
        )


async def on_posted(
    session: AsyncSession, row: Row, event_type: str, payload: dict[str, Any], actor: str
) -> None:
    status = row["status"]
    if status == "reserving" and event_type == "inventory.stock_reserved":
        for r in payload.get("reservations", []):
            await _allot(session, row, r, "dispatch", Decimal(r["open_quantity"]))
        await docs.update(session, DOC, row, actor, {"status": "ready", "pending_key": None})
    elif status == "dispatching" and event_type == "inventory.stock_dispatched":
        await _dispatched(session, row, payload, actor)
    elif status == "releasing" and event_type == "inventory.reservation_released":
        await _cancel(session, row, actor)


async def _dispatched(session: AsyncSession, row: Row, payload: dict[str, Any], actor: str) -> None:
    tenant = row["tenant_id"]
    at = datetime.fromisoformat(payload["occurred_at"])
    await _sync_order_reservations(session, row, payload)
    await session.execute(
        text(
            "UPDATE workflow.dispatch_allocations SET status = 'consumed' "
            "WHERE tenant_id = :t AND dispatch_id = :d AND status = 'active'"
        ),
        {"t": tenant, "d": row["id"]},
    )
    moved: dict[UUID, Decimal] = defaultdict(Decimal)
    expiries = {UUID(r["stock_item_id"]): r.get("expiry_date") for r in payload.get("reservations", [])}
    for m in payload.get("movements", []):
        sku_id, item_id, quantity = UUID(m["sku_id"]), UUID(m["stock_item_id"]), Decimal(m["quantity"])
        moved[sku_id] += quantity
        expiry = expiries.get(item_id)
        await session.execute(
            text(
                "INSERT INTO workflow.dispatch_items (tenant_id, dispatch_id, stock_item_id, code, "
                "item_kind, sku_id, quantity, expiry_date) VALUES (:t, :d, :item, :code, :kind, :sku, :q, "
                "coalesce(:exp, (SELECT expiry_date FROM workflow.dispatch_allocations a "
                "WHERE a.tenant_id = :t AND a.dispatch_id = :d AND a.stock_item_id = :item LIMIT 1))) "
                "ON CONFLICT (tenant_id, dispatch_id, stock_item_id) DO UPDATE SET "
                "quantity = workflow.dispatch_items.quantity + EXCLUDED.quantity"
            ),
            {
                "t": tenant,
                "d": row["id"],
                "item": item_id,
                "code": m["code"],
                "kind": m["item_kind"],
                "sku": sku_id,
                "q": quantity,
                "exp": date.fromisoformat(expiry) if expiry else None,
            },
        )
    sent = []
    for line in await _lines(session, row):
        quantity = min(moved[line["sku_id"]], Decimal(line["quantity"]))
        moved[line["sku_id"]] -= quantity
        await session.execute(
            text(
                "UPDATE workflow.dispatch_lines SET dispatched_quantity = :q WHERE tenant_id = :t AND id = :i"
            ),
            {"q": quantity, "t": tenant, "i": line["id"]},
        )
        await session.execute(
            text(
                "UPDATE workflow.customer_order_lines SET dispatched_quantity = dispatched_quantity + :q "
                "WHERE tenant_id = :t AND id = :i"
            ),
            {"q": quantity, "t": tenant, "i": line["order_line_id"]},
        )
        sent.append(
            {
                "order_line_id": str(line["order_line_id"]),
                "sku_id": str(line["sku_id"]),
                "quantity": str(quantity),
            }
        )
    row = await docs.update(
        session, DOC, row, actor, {"status": "dispatched", "pending_key": None, "dispatched_at": at}
    )
    items = [
        {
            "stock_item_id": str(i["stock_item_id"]),
            "code": i["code"],
            "item_kind": i["item_kind"],
            "sku_id": str(i["sku_id"]),
            "quantity": str(i["quantity"]),
            "expiry_date": i["expiry_date"].isoformat() if i["expiry_date"] else None,
        }
        for i in await _items(session, row)
    ]
    await enqueue_event(
        session,
        domain="workflow",
        tenant_id=tenant,
        event_type=POSTED,
        aggregate_type=DOC,
        aggregate_id=str(row["id"]),
        payload={
            "id": str(row["id"]),
            "number": row["number"],
            "customer_order_id": str(row["customer_order_id"]),
            "customer_id": str(row["customer_id"]),
            "facility_id": str(row["facility_id"]),
            "dispatched_at": at.isoformat(),
            "transport": row["transport"],
            "lines": sent,
            "items": items,
        },
        actor=actor,
    )
    await orders.report(session, tenant, row["customer_order_id"], actor)


async def on_rejected(session: AsyncSession, row: Row, problem: dict[str, Any], actor: str) -> None:
    status = row["status"]
    values: dict[str, Any] = {"pending_key": None, "last_error": problem}
    if status == "reserving":
        await session.execute(
            text("DELETE FROM workflow.dispatch_allocations WHERE tenant_id = :t AND dispatch_id = :d"),
            {"t": row["tenant_id"], "d": row["id"]},
        )
        values["status"] = "draft"
    elif status == "dispatching":
        values["status"] = "ready"
    elif status == "releasing":
        values["status"] = "ready"
    await docs.update(session, DOC, row, actor, values)
