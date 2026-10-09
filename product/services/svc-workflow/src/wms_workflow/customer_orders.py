"""Customer orders: the stock workflow holds and the production it raises for commerce's orders.

Commerce publishes every order change (``commerce.customer_order_changed``). When an order is started
(``in_progress``) workflow reserves its ``from_stock`` lines inside the order's facility (FEFO, one
reservation request for all of them) and raises a draft production issue from the active recipe of each
``make`` line's product. A line whose product has no active recipe shows the problem; a reservation that
inventory refuses (not enough stock) can be retried. When the order is cancelled or closed, what is still
reserved is given back and production issues not yet approved are cancelled.

Products made from semi-finished SKUs may need those made first: ``sub-assemblies`` lists what the order's
production issues still waiting to be approved need of products that have a recipe of their own, and raises
production issues for them in one go (each names the order line it is for).

Every change is reported back as ``workflow.customer_order_progress``: per line what is reserved, what was
made, and the issues raised for it.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.consumer import Envelope, Handler
from wms_common.context import Session
from wms_common.errors import Conflict, ProblemError
from wms_common.outbox import enqueue_event
from wms_common.patching import IfMatch, check_version, set_etag

from . import documents as docs
from . import issues, recipes
from .common import Body, Catalog, Operator, Qty, Quantity, Reader, Row
from .documents import ProblemOut

router = APIRouter(tags=["customer orders"])
DOC = "customer_order"
CHANGED = "commerce.customer_order_changed"
PROGRESS = "workflow.customer_order_progress"
# commerce statuses in which the order's stock and production are wanted
ACTIVE = ("in_progress", "ready", "partially_dispatched", "dispatched")
ENDED = ("cancelled", "closed", "invoiced")
# issues that no longer make anything
_DEAD = ("cancelled", "expired")
# production not yet approved: its materials are not reserved, so sub-assemblies may still be needed
_WAITING = ("draft", "submitted")

# --- the copy ------------------------------------------------------------------------------------------


async def on_changed(session: AsyncSession, envelope: Envelope) -> None:
    p = envelope.payload
    actor = envelope.actor or "commerce"
    params = {
        "t": envelope.tenant_id,
        "i": UUID(p["id"]),
        "n": p["number"],
        "s": p["status"],
        "c": UUID(p["customer_id"]),
        "cc": p.get("customer_code") or "?",
        "cn": p.get("customer_name") or "?",
        "f": UUID(p["facility_id"]),
        "v": int(p["version"]),
        "a": actor,
    }
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO workflow.customer_orders (tenant_id, id, number, order_status, customer_id, "
                    "customer_code, customer_name, facility_id, source_version, created_by, updated_by) "
                    "VALUES (:t, :i, :n, :s, :c, :cc, :cn, :f, :v, :a, :a) "
                    "ON CONFLICT (tenant_id, id) DO UPDATE SET number = EXCLUDED.number, "
                    "order_status = EXCLUDED.order_status, customer_id = EXCLUDED.customer_id, "
                    "customer_code = EXCLUDED.customer_code, customer_name = EXCLUDED.customer_name, "
                    "facility_id = EXCLUDED.facility_id, source_version = EXCLUDED.source_version "
                    "WHERE workflow.customer_orders.source_version < EXCLUDED.source_version RETURNING *"
                ),
                params,
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return  # an older event arriving late
    if row["started_at"] is None:
        await _replace_lines(session, row, p.get("lines", []))
    if row["order_status"] in ACTIVE and row["started_at"] is None:
        await _start(session, row, actor)
    elif row["order_status"] in ENDED and row["started_at"] is not None:
        await _stop(session, row, actor)


async def _replace_lines(session: AsyncSession, row: Row, lines: list[dict[str, Any]]) -> None:
    """Lines change only before the order starts; afterwards workflow keeps what it acted on."""
    await session.execute(
        text("DELETE FROM workflow.customer_order_lines WHERE tenant_id = :t AND customer_order_id = :o"),
        {"t": row["tenant_id"], "o": row["id"]},
    )
    for line in lines:
        await session.execute(
            text(
                "INSERT INTO workflow.customer_order_lines (tenant_id, customer_order_id, id, line_no, "
                "sku_id, mode, quantity, facility_id, due_date) VALUES (:t, :o, :i, :n, :sku, :m, :q, :f, :d)"
            ),
            {
                "t": row["tenant_id"],
                "o": row["id"],
                "i": UUID(line["id"]),
                "n": int(line["line_no"]),
                "sku": UUID(line["sku_id"]),
                "m": line["mode"],
                "q": Decimal(line["quantity"]),
                "f": UUID(line["facility_id"]),
                "d": date.fromisoformat(line["due_date"]) if line.get("due_date") else None,
            },
        )


def commerce_handlers() -> dict[str, Handler]:
    return {CHANGED: on_changed}


# --- reading -------------------------------------------------------------------------------------------


async def _lines(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT l.*, coalesce(s.sku_code, '?') AS sku_code FROM workflow.customer_order_lines l "
            "LEFT JOIN workflow.skus s ON s.tenant_id = l.tenant_id AND s.id = l.sku_id "
            "WHERE l.tenant_id = :t AND l.customer_order_id = :o ORDER BY l.line_no"
        ),
        {"t": row["tenant_id"], "o": row["id"]},
    )
    return list(result.mappings().all())


async def reservations(session: AsyncSession, row: Row, *, active_only: bool = False) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT * FROM workflow.order_reservations WHERE tenant_id = :t "  # noqa: S608
            "AND customer_order_id = :o "
            + ("AND status = 'active' " if active_only else "")
            + "ORDER BY sku_id, expiry_date NULLS LAST, code"
        ),
        {"t": row["tenant_id"], "o": row["id"]},
    )
    return list(result.mappings().all())


async def _issues(session: AsyncSession, row: Row) -> list[Row]:
    """Issues raised for the order, with what each has made so far."""
    result = await session.execute(
        text(
            "SELECT x.id, x.number, x.status, x.produce_sku_id, x.produce_quantity, "
            "x.customer_order_line_id, coalesce((SELECT sum(o.quantity) FROM workflow.issue_outputs o "
            "WHERE o.tenant_id = x.tenant_id AND o.issue_id = x.id), 0) AS made FROM workflow.issues x "
            "WHERE x.tenant_id = :t AND x.customer_order_id = :o ORDER BY x.created_at, x.number"
        ),
        {"t": row["tenant_id"], "o": row["id"]},
    )
    return list(result.mappings().all())


async def load(session: AsyncSession, tenant_id: UUID, order_id: UUID, *, lock: bool = False) -> Row:
    return await docs.load(session, DOC, tenant_id, order_id, lock=lock)


async def visible(session: AsyncSession, principal: Principal, order_id: UUID, *, lock: bool = False) -> Row:
    row = await load(session, principal.tenant_id, order_id, lock=lock)
    facility = await Catalog(session, principal.tenant_id).facility(row["facility_id"])
    principal.require_facility(facility.path)
    return row


# --- starting and stopping -----------------------------------------------------------------------------


async def _start(session: AsyncSession, row: Row, actor: str) -> None:
    row = await docs.update(session, DOC, row, actor, {"started_at": datetime.now(UTC)})
    for line in await _lines(session, row):
        if line["mode"] != "make":
            continue
        try:
            async with session.begin_nested():
                await issues.raise_for_order(
                    session,
                    row["tenant_id"],
                    actor,
                    facility_id=line["facility_id"],
                    sku_id=line["sku_id"],
                    quantity=Decimal(line["quantity"]),
                    order_id=row["id"],
                    line_id=line["id"],
                    notes=f"For {row['number']} line {line['line_no']} ({row['customer_code']})",
                )
        except ProblemError as exc:
            await _set_problem(session, line, {"code": exc.code, "detail": exc.detail or exc.title})
    await _reserve(session, actor, row)
    await report(session, row["tenant_id"], row["id"], actor)


async def _set_problem(session: AsyncSession, line: Row, problem: dict[str, Any] | None) -> None:
    await session.execute(
        text(
            "UPDATE workflow.customer_order_lines SET problem = CAST(:p AS jsonb) "
            "WHERE tenant_id = :t AND id = :i"
        ),
        {"t": line["tenant_id"], "i": line["id"], "p": docs.jsonable(problem) if problem else None},
    )


async def _reserve(session: AsyncSession, actor: Principal | str, row: Row) -> bool:
    """Ask inventory to reserve what the stock lines still lack; False when nothing is lacking."""
    held: dict[UUID, Decimal] = defaultdict(Decimal)
    for r in await reservations(session, row, active_only=True):
        held[r["sku_id"]] += Decimal(r["open_quantity"])
    lines = []
    for line in await _lines(session, row):
        if line["mode"] != "from_stock":
            continue
        need = Decimal(line["quantity"]) - Decimal(line["dispatched_quantity"]) - held[line["sku_id"]]
        if need > 0:
            lines.append(
                {
                    "sku_id": str(line["sku_id"]),
                    "strategy": "fefo",
                    "quantity": str(need),
                    "facility_id": str(line["facility_id"]),
                }
            )
    if not lines:
        return False
    await docs.request_posting(
        session, actor, DOC, row, action="reserve", transaction={"kind": "reserve", "lines": lines},
        status="reserving",
    )  # fmt: skip
    return True


async def _stop(session: AsyncSession, row: Row, actor: str) -> None:
    for issue in await _issues(session, row):
        if issue["status"] in _WAITING:
            issue_row = await docs.load(session, issues.DOC, row["tenant_id"], issue["id"], lock=True)
            await docs.update(session, issues.DOC, issue_row, actor, {"status": "cancelled"})
    held = [{"reservation_id": str(r["id"])} for r in await reservations(session, row, active_only=True)]
    if held and row["status"] == "idle":
        await docs.request_posting(
            session, actor, DOC, row, action="release", transaction={"kind": "release", "lines": held},
            status="releasing",
        )  # fmt: skip
    else:
        await report(session, row["tenant_id"], row["id"], actor)


# --- inventory's answers -------------------------------------------------------------------------------


async def _store_reservations(session: AsyncSession, row: Row, payload: dict[str, Any]) -> None:
    for r in payload.get("reservations", []):
        await session.execute(
            text(
                "INSERT INTO workflow.order_reservations (tenant_id, id, customer_order_id, stock_item_id, "
                "code, sku_id, facility_id, store_id, quantity, open_quantity, status, expiry_date) "
                "VALUES (:t, :id, :o, :item, :code, :sku, :f, :s, :q, :open, :st, :exp) "
                "ON CONFLICT (tenant_id, id) DO UPDATE SET open_quantity = EXCLUDED.open_quantity, "
                "status = EXCLUDED.status, "
                "picked_quantity = least(workflow.order_reservations.picked_quantity, EXCLUDED.open_quantity)"
            ),
            {
                "t": row["tenant_id"],
                "id": r["id"],
                "o": row["id"],
                "item": r["stock_item_id"],
                "code": r["code"],
                "sku": r["sku_id"],
                "f": r["facility_id"],
                "s": r["store_id"],
                "q": Decimal(r["quantity"]),
                "open": Decimal(r["open_quantity"]),
                "st": r["status"],
                "exp": date.fromisoformat(r["expiry_date"]) if r.get("expiry_date") else None,
            },
        )


async def on_posted(
    session: AsyncSession, row: Row, event_type: str, payload: dict[str, Any], actor: str
) -> None:
    if event_type not in ("inventory.stock_reserved", "inventory.reservation_released"):
        return
    await _store_reservations(session, row, payload)
    row = await docs.update(session, DOC, row, actor, {"status": "idle", "pending_key": None})
    if row["order_status"] in ENDED:
        await _stop(session, row, actor)  # it ended while inventory was reserving
    else:
        await report(session, row["tenant_id"], row["id"], actor)


async def on_rejected(session: AsyncSession, row: Row, problem: dict[str, Any], actor: str) -> None:
    row = await docs.update(
        session, DOC, row, actor, {"status": "idle", "pending_key": None, "last_error": problem}
    )
    await report(session, row["tenant_id"], row["id"], actor)


# --- reporting -----------------------------------------------------------------------------------------


async def report(session: AsyncSession, tenant_id: UUID, order_id: UUID, actor: str) -> None:
    row = await load(session, tenant_id, order_id)
    held: dict[UUID, Decimal] = defaultdict(Decimal)
    for r in await reservations(session, row, active_only=True):
        held[r["sku_id"]] += Decimal(r["open_quantity"])
    raised = await _issues(session, row)
    out = []
    for line in await _lines(session, row):
        mine = [i for i in raised if i["customer_order_line_id"] == line["id"]]
        made = sum((Decimal(i["made"]) for i in mine if i["produce_sku_id"] == line["sku_id"]), Decimal(0))
        out.append(
            {
                "line_id": str(line["id"]),
                "reserved": str(held[line["sku_id"]] if line["mode"] == "from_stock" else Decimal(0)),
                "made": str(made),
                "production": [
                    {
                        "id": str(i["id"]),
                        "number": i["number"],
                        "status": i["status"],
                        "sku_id": str(i["produce_sku_id"]),
                        "quantity": str(i["produce_quantity"]),
                        "made": str(i["made"]),
                    }
                    for i in mine
                ],
                "problem": line["problem"],
            }
        )
    await enqueue_event(
        session,
        domain="workflow",
        tenant_id=tenant_id,
        event_type=PROGRESS,
        aggregate_type=DOC,
        aggregate_id=str(order_id),
        payload={
            "customer_order_id": str(order_id),
            "status": row["status"],
            "error": row["last_error"],
            "lines": out,
        },
        actor=actor,
    )


async def _issue_changed(session: AsyncSession, issue: Row, actor: str) -> None:
    if issue["customer_order_id"] is not None:
        await report(session, issue["tenant_id"], issue["customer_order_id"], actor)


docs.AFTER_UPDATE.setdefault(issues.DOC, []).append(_issue_changed)


# --- API -----------------------------------------------------------------------------------------------


class ReservationOut(BaseModel):
    id: UUID
    stock_item_id: UUID
    code: str
    sku_id: UUID
    facility_id: UUID
    store_id: UUID
    quantity: Qty
    open_quantity: Qty
    picked_quantity: Qty
    status: str
    expiry_date: date | None


class OrderLineOut(BaseModel):
    id: UUID
    line_no: int
    sku_id: UUID
    sku_code: str
    mode: str
    quantity: Qty
    dispatched_quantity: Qty
    problem: dict[str, Any] | None


class OrderOut(BaseModel):
    id: UUID
    number: str
    status: str  # idle, or waiting for inventory (reserving, releasing)
    order_status: str
    customer_id: UUID
    customer_code: str
    customer_name: str
    facility_id: UUID
    started_at: datetime | None
    last_error: ProblemOut | None
    version: int
    lines: list[OrderLineOut]
    reservations: list[ReservationOut]


async def _out(session: AsyncSession, row: Row) -> OrderOut:
    return OrderOut(
        **{k: row[k] for k in OrderOut.model_fields if k not in ("lines", "reservations", "last_error")},
        last_error=docs.last_error(row),
        lines=[OrderLineOut.model_validate(dict(line)) for line in await _lines(session, row)],
        reservations=[ReservationOut.model_validate(dict(r)) for r in await reservations(session, row)],
    )


def _respond(response: Response, out: OrderOut) -> OrderOut:
    set_etag(response, out.version)
    return out


@router.get("/customer-orders/{order_id}", summary="What workflow holds for a customer order")
async def get_order(order_id: UUID, principal: Reader, session: Session, response: Response) -> OrderOut:
    return _respond(response, await _out(session, await visible(session, principal, order_id)))


@router.post(
    "/customer-orders/{order_id}/reserve",
    status_code=202,
    summary="Reserve again what the stock lines still lack (after inventory refused)",
)
async def reserve_order(
    order_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> OrderOut:
    row = await visible(session, principal, order_id, lock=True)
    check_version(if_match, row["version"])
    if row["order_status"] not in ACTIVE:
        raise Conflict(
            f"The order is {row['order_status']}",
            code="ORDER_NOT_ACTIVE",
            extras={"status": row["order_status"]},
        )
    docs.require_status(row, "idle")
    if not await _reserve(session, principal, row):
        raise Conflict("Everything from stock is already reserved", code="NOTHING_TO_RESERVE")
    return _respond(response, await _out(session, await load(session, principal.tenant_id, order_id)))


class SubAssemblyOut(BaseModel):
    line_id: UUID  # the order line whose production needs it
    line_no: int
    for_sku_code: str
    sku_id: UUID
    sku_code: str
    uom_code: str
    required: Qty  # by the line's production issues still waiting to be approved
    raised: Qty  # production issues already raised for it for this line (not cancelled)
    made: Qty


@router.get(
    "/customer-orders/{order_id}/sub-assemblies",
    summary="Semi-finished materials the order's waiting production needs, and what is raised for them",
)
async def sub_assemblies(order_id: UUID, principal: Reader, session: Session) -> list[SubAssemblyOut]:
    row = await visible(session, principal, order_id)
    return await _sub_assemblies(session, row)


async def _sub_assemblies(session: AsyncSession, row: Row) -> list[SubAssemblyOut]:
    catalog = Catalog(session, row["tenant_id"])
    raised = await _issues(session, row)
    out: list[SubAssemblyOut] = []
    for line in await _lines(session, row):
        if line["mode"] != "make":
            continue
        mine = [i for i in raised if i["customer_order_line_id"] == line["id"] and i["status"] not in _DEAD]
        waiting = sum(
            (
                Decimal(i["produce_quantity"])
                for i in mine
                if i["produce_sku_id"] == line["sku_id"] and i["status"] in _WAITING
            ),
            Decimal(0),
        )
        if waiting <= 0:
            continue
        try:
            recipe = await recipes.active_for(session, row["tenant_id"], line["sku_id"])
        except ProblemError:
            continue
        needs = await recipes.requirements(session, catalog, recipe, waiting)
        made_here = await _with_recipe(session, row["tenant_id"], [n.sku_id for n in needs])
        for need in needs:
            if need.sku_id not in made_here:
                continue
            for_it = [i for i in mine if i["produce_sku_id"] == need.sku_id]
            out.append(
                SubAssemblyOut(
                    line_id=line["id"],
                    line_no=line["line_no"],
                    for_sku_code=line["sku_code"],
                    sku_id=need.sku_id,
                    sku_code=need.sku_code,
                    uom_code=need.base_uom_code,
                    required=need.total,
                    raised=sum((Decimal(i["produce_quantity"]) for i in for_it), Decimal(0)),
                    made=sum((Decimal(i["made"]) for i in for_it), Decimal(0)),
                )
            )
    return out


async def _with_recipe(session: AsyncSession, tenant_id: UUID, sku_ids: list[UUID]) -> set[UUID]:
    rows = await session.execute(
        text(
            "SELECT output_sku_id FROM workflow.recipes WHERE tenant_id = :t AND status = 'active' "
            "AND output_sku_id = ANY(:s)"
        ),
        {"t": tenant_id, "s": sku_ids},
    )
    return {r[0] for r in rows}


class RaiseItem(Body):
    line_id: UUID
    sku_id: UUID
    quantity: Quantity


class RaiseIn(Body):
    items: list[RaiseItem] = Field(min_length=1, max_length=50)


class RaisedOut(BaseModel):
    id: UUID
    number: str
    sku_id: UUID
    quantity: Qty


@router.post(
    "/customer-orders/{order_id}/sub-assemblies",
    status_code=201,
    summary="Raise draft production issues for sub-assemblies of the order's products",
)
async def raise_sub_assemblies(
    order_id: UUID, body: RaiseIn, principal: Operator, session: Session
) -> list[RaisedOut]:
    row = await visible(session, principal, order_id, lock=True)
    if row["order_status"] not in ACTIVE:
        raise Conflict(
            f"The order is {row['order_status']}",
            code="ORDER_NOT_ACTIVE",
            extras={"status": row["order_status"]},
        )
    wanted = {(s.line_id, s.sku_id): s for s in await _sub_assemblies(session, row)}
    raised: list[RaisedOut] = []
    for n, item in enumerate(body.items):
        need = wanted.get((item.line_id, item.sku_id))
        if need is None:
            raise ProblemError(
                f"items[{n}] is not a sub-assembly of this order's waiting production",
                status=422,
                code="NOT_A_SUB_ASSEMBLY",
                extras={"item": n},
            )
        issue = await issues.raise_for_order(
            session,
            principal.tenant_id,
            principal.user_id,
            facility_id=row["facility_id"],
            sku_id=item.sku_id,
            quantity=item.quantity,
            order_id=row["id"],
            line_id=item.line_id,
            notes=f"Sub-assembly for {row['number']} line {need.line_no} ({need.for_sku_code})",
        )
        raised.append(
            RaisedOut(id=issue["id"], number=issue["number"], sku_id=item.sku_id, quantity=item.quantity)
        )
    await report(session, principal.tenant_id, order_id, principal.user_id)
    return raised
