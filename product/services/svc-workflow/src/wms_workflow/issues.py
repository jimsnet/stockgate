"""Stock issues (P2-F03): a department asks for stock; it is reserved, picked and consumed.

draft → submitted → (approve) reserving → approved → (fulfill) fulfilling → fulfilled or
partially_fulfilled. With the tenant setting ``require_issue_approval`` off, submitting reserves at once.

* Approval reserves the stock (FEFO/FIFO) inside the issue's facility (and below) and, if given, its store,
  so what was approved is what will be issued. Nobody approves their own issue unless the tenant allows it.
* Fulfilment consumes everything still reserved, or only what was picked (scanned) so far; what is left
  stays reserved (``partially_fulfilled``) until it is fulfilled too or the issue is closed short
  (``close`` releases the rest → ``closed``).
* Reservations are held for the tenant's ``reservation_hold_days`` (a supervisor may extend); then a
  background sweep gives them back (→ ``expired``, or ``closed`` when part was already issued).
* Cancelling a draft or submitted issue is immediate; an approved one (supervisor) releases its reservations
  first (releasing → cancelled). Each SKU appears once per issue.
* An issue may instead name a product and the quantity to make (``produce``): its lines are then the
  product's active recipe scaled to that quantity, each with its expected wastage (part of the quantity).
  Once its materials are issued (fulfilled or closed), what was made is recorded (``output``): inventory
  receives it against the issue (a lot named after the issue unless given), pending QC when the product
  needs it. This is what ties each product batch to the material batches the issue consumed.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import Conflict, Forbidden, ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.patching import IfMatch, check_version, set_etag

from . import documents as docs
from . import inspections, recipes, tenant_settings
from .common import (
    APPROVE_ROLES,
    Approver,
    Body,
    Catalog,
    FacilityQuery,
    LimitQuery,
    LongText,
    LotCode,
    NonNegative,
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

router = APIRouter(tags=["issues"])
DOC = "stock_issue"
EXPIRY_ACTOR = "system:reservation-expiry"
Status = Literal[
    "draft",
    "submitted",
    "reserving",
    "approved",
    "fulfilling",
    "partially_fulfilled",
    "fulfilled",
    "releasing",
    "closed",
    "expired",
    "cancelled",
]
Strategy = Literal["fefo", "fifo"]
_HOLDING = ("approved", "partially_fulfilled")

# --- models ----------------------------------------------------------------------------------------


class IssueLineIn(Body):
    sku_id: UUID
    quantity: Quantity


class ProduceIn(Body):
    sku_id: UUID  # the semi-finished or finished product to make
    quantity: Quantity


class IssueIn(Body):
    facility_id: UUID  # stock is taken from this facility and everything below it
    store_id: UUID | None = None  # None = any allocatable store
    strategy: Strategy = "fefo"
    cost_center: ShortText | None = None  # department / cost object charged
    needed_by: date | None = None
    notes: LongText | None = None
    produce: ProduceIn | None = None  # lines come from the product's active recipe (send no lines)
    lines: list[IssueLineIn] = Field(default_factory=list, max_length=500)


@dataclass(frozen=True)
class Plan:
    """What an issue asks for: its lines, and the recipe they came from (if any)."""

    lines: list[tuple[UUID, Decimal, Decimal]]  # SKU, quantity (wastage included), wastage
    recipe_id: UUID | None = None
    produce: ProduceIn | None = None


class FulfilIn(Body):
    only_picked: bool = False  # consume only what was picked (scanned) so far; the rest stays reserved


class ExtendIn(Body):
    days: int = Field(ge=1, le=90)


class OutputIn(Body):
    """What a production issue made. It goes into the issue's facility unless another is named."""

    quantity: Quantity
    lot_code: LotCode | None = None  # lot-tracked products; defaults to the issue number
    manufacture_date: date | None = None  # defaults to today
    expiry_date: date | None = None  # defaults to the manufacture date plus the product's shelf life
    facility_id: UUID | None = None
    store_id: UUID | None = None  # None = the issue's store, else the tenant's default store


class WastageLineIn(Body):
    line_no: int = Field(ge=1)
    wasted_quantity: NonNegative  # of what this line issued
    notes: ShortText | None = None


class WastageIn(Body):
    lines: list[WastageLineIn] = Field(min_length=1, max_length=500)


class IssueLineOut(BaseModel):
    line_no: int
    sku_id: UUID
    sku_code: str
    quantity: Qty
    wastage_quantity: Qty  # the part of quantity expected to be wasted (from the recipe)
    fulfilled_quantity: Qty
    wasted_quantity: Qty | None  # really wasted, as recorded after issuing; None = not recorded yet
    wastage_notes: str | None
    wastage_recorded_by: str | None
    wastage_recorded_at: datetime | None


class PlaceStep(BaseModel):
    """One level of where stock sits (warehouse, zone, rack, bin ...)."""

    id: UUID
    code: str
    name: str


class IssueReservationOut(BaseModel):
    id: UUID
    stock_item_id: UUID
    code: str
    sku_id: UUID
    facility_id: UUID
    store_id: UUID
    location: list[PlaceStep]  # the facility and the ones containing it, outermost first
    quantity: Qty
    open_quantity: Qty
    picked_quantity: Qty
    status: str
    expiry_date: date | None


class IssueConsumptionOut(BaseModel):
    """What the issue took from one stock item: the lot, unit or pack code is what went out."""

    stock_item_id: UUID
    code: str
    item_kind: str
    sku_id: UUID
    sku_code: str
    facility_id: UUID
    store_id: UUID
    location: list[PlaceStep]
    quantity: Qty
    expiry_date: date | None
    last_issued_at: datetime


class IssueOutputOut(BaseModel):
    """A product batch the issue made."""

    stock_item_id: UUID
    code: str
    item_kind: str
    sku_id: UUID
    sku_code: str
    facility_id: UUID
    store_id: UUID
    location: list[PlaceStep]
    qc_status: str  # as received: pending when the product needs QC
    quantity: Qty
    expiry_date: date | None
    recorded_at: datetime
    recorded_by: str


class IssueSummary(BaseModel):
    id: UUID
    number: str
    status: Status
    facility_id: UUID
    facility_code: str
    store_id: UUID | None
    strategy: Strategy
    cost_center: str | None
    needed_by: date | None
    recipe_id: UUID | None
    recipe_code: str | None
    produce_sku_id: UUID | None
    produce_sku_code: str | None
    produce_quantity: Qty | None
    customer_order_id: UUID | None  # raised for a customer order line (made to order, or a sub-assembly)
    customer_order_line_id: UUID | None
    customer_order_number: str | None
    line_count: int
    last_error: ProblemOut | None
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    approved_by: str | None
    approved_at: datetime | None
    reserved_until: datetime | None
    fulfilled_at: datetime | None
    closed_at: datetime | None


class IssueOut(IssueSummary):
    notes: str | None
    lines: list[IssueLineOut]
    reservations: list[IssueReservationOut]
    consumed: list[IssueConsumptionOut]
    outputs: list[IssueOutputOut]
    recording_output: bool  # an output was sent to inventory and its answer is awaited


# --- helpers -------------------------------------------------------------------------------------------


async def _check(session: AsyncSession, principal: Principal, catalog: Catalog, body: IssueIn) -> Plan:
    facility = await catalog.facility(body.facility_id)
    principal.require_facility(facility.path)
    if body.store_id is not None:
        await catalog.store(body.store_id)
    if body.produce is not None:
        if body.lines:
            raise ProblemError(
                "Lines come from the product's recipe; send either a product or lines",
                status=422,
                code="LINES_FROM_RECIPE",
            )
        recipe = await recipes.active_for(session, principal.tenant_id, body.produce.sku_id)
        needs = await recipes.requirements(session, catalog, recipe, body.produce.quantity)
        lines = [(n.sku_id, n.total, n.wastage_quantity) for n in needs]
        return Plan(lines=lines, recipe_id=recipe["id"], produce=body.produce)
    seen: set[UUID] = set()
    for n, line in enumerate(body.lines, start=1):
        if line.sku_id in seen:
            raise ProblemError(
                "Each SKU may appear once per issue", status=422, code="DUPLICATE_SKU", extras={"line": n}
            )
        seen.add(line.sku_id)
        check_precision(await catalog.sku(line.sku_id), line.quantity, f"lines[{n}].quantity")
    return Plan(lines=[(line.sku_id, line.quantity, Decimal(0)) for line in body.lines])


def _plan_values(plan: Plan) -> dict[str, Any]:
    return {
        "recipe_id": plan.recipe_id,
        "produce_sku_id": plan.produce.sku_id if plan.produce else None,
        "produce_quantity": plan.produce.quantity if plan.produce else None,
    }


async def _write_lines(session: AsyncSession, tenant_id: UUID, issue_id: UUID, plan: Plan) -> None:
    await session.execute(
        text("DELETE FROM workflow.issue_lines WHERE tenant_id = :t AND issue_id = :i"),
        {"t": tenant_id, "i": issue_id},
    )
    for n, (sku_id, quantity, wastage) in enumerate(plan.lines, start=1):
        await session.execute(
            text(
                "INSERT INTO workflow.issue_lines (tenant_id, issue_id, line_no, sku_id, quantity, "
                "wastage_quantity) VALUES (:t, :i, :n, :sku, :q, :w)"
            ),
            {"t": tenant_id, "i": issue_id, "n": n, "sku": sku_id, "q": quantity, "w": wastage},
        )


async def _lines(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT l.*, coalesce(s.sku_code, '?') AS sku_code FROM workflow.issue_lines l "
            "LEFT JOIN workflow.skus s ON s.tenant_id = l.tenant_id AND s.id = l.sku_id "
            "WHERE l.tenant_id = :t AND l.issue_id = :i ORDER BY l.line_no"
        ),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    return list(result.mappings().all())


async def reservations(session: AsyncSession, row: Row, *, active_only: bool = False) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT * FROM workflow.issue_reservations WHERE tenant_id = :t AND issue_id = :i "  # noqa: S608
            + ("AND status = 'active' " if active_only else "")
            + "ORDER BY sku_id, expiry_date NULLS LAST, code"
        ),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    return list(result.mappings().all())


async def _anything_issued(session: AsyncSession, row: Row) -> bool:
    issued = (
        await session.execute(
            text(
                "SELECT coalesce(sum(fulfilled_quantity), 0) FROM workflow.issue_lines "
                "WHERE tenant_id = :t AND issue_id = :i"
            ),
            {"t": row["tenant_id"], "i": row["id"]},
        )
    ).scalar_one()
    return Decimal(issued) > 0


_SUMMARY = (
    "id", "number", "status", "facility_id", "store_id", "strategy", "cost_center", "needed_by", "version",
    "created_by", "created_at", "updated_at", "approved_by", "approved_at", "reserved_until", "fulfilled_at",
    "closed_at", "recipe_id", "produce_sku_id", "produce_quantity", "recipe_code", "produce_sku_code",
    "customer_order_id", "customer_order_line_id", "customer_order_number",
)  # fmt: skip
# recipe_code, produce_sku_code and customer_order_number of an issue row (``x``); the list joins them too
_PRODUCE_SQL = (
    "(SELECT rc.code FROM workflow.recipes rc WHERE rc.tenant_id = x.tenant_id AND rc.id = x.recipe_id) "
    "AS recipe_code, (SELECT ps.sku_code FROM workflow.skus ps WHERE ps.tenant_id = x.tenant_id "
    "AND ps.id = x.produce_sku_id) AS produce_sku_code, (SELECT co.number FROM workflow.customer_orders co "
    "WHERE co.tenant_id = x.tenant_id AND co.id = x.customer_order_id) AS customer_order_number"
)


def _summary_fields(row: Mapping[Any, Any], facility_code: str | None, line_count: int) -> dict[str, Any]:
    error = row["last_error"]
    return {
        **{k: row[k] for k in _SUMMARY},
        "facility_code": facility_code or "?",
        "line_count": line_count,
        "last_error": ProblemOut.model_validate(error) if error else None,
    }


async def _out(session: AsyncSession, row: Row) -> IssueOut:
    lines = await _lines(session, row)
    facility = await Catalog(session, row["tenant_id"]).facility(row["facility_id"])
    produce = (
        (
            await session.execute(
                text(f"SELECT {_PRODUCE_SQL} FROM workflow.issues x WHERE x.tenant_id = :t AND x.id = :i"),  # noqa: S608
                {"t": row["tenant_id"], "i": row["id"]},
            )
        )
        .mappings()
        .one()
    )
    held, consumed, outputs = (
        await reservations(session, row),
        await _consumed(session, row),
        await _outputs(session, row),
    )
    places = await _locations(
        session, row["tenant_id"], {r["facility_id"] for r in [*held, *consumed, *outputs]}
    )
    return IssueOut(
        **_summary_fields({**row, **produce}, facility.code, len(lines)),
        notes=row["notes"],
        lines=[IssueLineOut.model_validate(dict(line)) for line in lines],
        reservations=[
            IssueReservationOut.model_validate({**r, "location": places.get(r["facility_id"], [])})
            for r in held
        ],
        consumed=[
            IssueConsumptionOut.model_validate({**c, "location": places.get(c["facility_id"], [])})
            for c in consumed
        ],
        outputs=[
            IssueOutputOut.model_validate({**o, "location": places.get(o["facility_id"], [])})
            for o in outputs
        ],
        recording_output=docs.pending_action(row) == "output",
    )


async def _locations(
    session: AsyncSession, tenant_id: UUID, ids: set[UUID]
) -> dict[UUID, list[dict[str, Any]]]:
    """Each facility with the ones containing it, outermost first (paths are dotted codes from the root)."""
    if not ids:
        return {}
    paths = {
        r["id"]: r["path"]
        for r in (
            await session.execute(
                text("SELECT id, path FROM workflow.facilities WHERE tenant_id = :t AND id = ANY(:ids)"),
                {"t": tenant_id, "ids": list(ids)},
            )
        ).mappings()
    }
    prefixes = {".".join(p.split(".")[:n]) for p in paths.values() for n in range(1, p.count(".") + 2)}
    by_path = {
        r["path"]: dict(r)
        for r in (
            await session.execute(
                text(
                    "SELECT id, code, name, path FROM workflow.facilities "
                    "WHERE tenant_id = :t AND path = ANY(:p)"
                ),
                {"t": tenant_id, "p": list(prefixes)},
            )
        ).mappings()
    }
    out: dict[UUID, list[dict[str, Any]]] = {}
    for facility_id, path in paths.items():
        parts = path.split(".")
        steps = (by_path.get(".".join(parts[:n])) for n in range(1, len(parts) + 1))
        out[facility_id] = [s for s in steps if s is not None]
    return out


async def _consumed(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT c.*, coalesce(s.sku_code, '?') AS sku_code, "
            "(SELECT max(r.expiry_date) FROM workflow.issue_reservations r WHERE r.tenant_id = c.tenant_id "
            "AND r.issue_id = c.issue_id AND r.stock_item_id = c.stock_item_id) AS expiry_date "
            "FROM workflow.issue_consumptions c "
            "LEFT JOIN workflow.skus s ON s.tenant_id = c.tenant_id AND s.id = c.sku_id "
            "WHERE c.tenant_id = :t AND c.issue_id = :i ORDER BY s.sku_code, c.code"
        ),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    return list(result.mappings().all())


async def _outputs(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT o.*, coalesce(s.sku_code, '?') AS sku_code FROM workflow.issue_outputs o "
            "LEFT JOIN workflow.skus s ON s.tenant_id = o.tenant_id AND s.id = o.sku_id "
            "WHERE o.tenant_id = :t AND o.issue_id = :i ORDER BY o.recorded_at, o.code"
        ),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    return list(result.mappings().all())


async def visible(session: AsyncSession, principal: Principal, issue_id: UUID, *, lock: bool = False) -> Row:
    row = await docs.load(session, DOC, principal.tenant_id, issue_id, lock=lock)
    facility = await Catalog(session, principal.tenant_id).facility(row["facility_id"])
    principal.require_facility(facility.path)
    return row


def _respond(response: Response, out: IssueOut) -> IssueOut:
    set_etag(response, out.version)
    return out


async def _reserve(session: AsyncSession, principal: Principal, row: Row, approved_by: str | None) -> Row:
    lines = []
    for line in await _lines(session, row):
        reserve: dict[str, Any] = {
            "sku_id": str(line["sku_id"]),
            "strategy": row["strategy"],
            "quantity": str(line["quantity"]),
            "facility_id": str(row["facility_id"]),
        }
        if row["store_id"] is not None:
            reserve["store_id"] = str(row["store_id"])
        lines.append(reserve)
    return await docs.request_posting(
        session,
        principal,
        DOC,
        row,
        action="reserve",
        transaction={"kind": "reserve", "lines": lines},
        status="reserving",
        values={"approved_by": approved_by},
    )


async def _release(session: AsyncSession, actor: Principal | str, row: Row, action: str, done: str) -> Row:
    """Give back every open reservation (``action`` names why), or finish at once when none is open."""
    lines = [{"reservation_id": str(r["id"])} for r in await reservations(session, row, active_only=True)]
    if not lines:
        user = actor.user_id if isinstance(actor, Principal) else actor
        return await docs.update(session, DOC, row, user, _finished(done))
    return await docs.request_posting(
        session,
        actor,
        DOC,
        row,
        action=action,
        transaction={"kind": "release", "lines": lines},
        status="releasing",
    )


def _finished(status: str) -> dict[str, Any]:
    values: dict[str, Any] = {"status": status, "pending_key": None, "reserved_until": None}
    if status in ("closed", "expired"):
        values["closed_at"] = datetime.now(UTC)
    return values


# --- endpoints ---------------------------------------------------------------------------------------


@router.post("/issues", status_code=201, summary="Create a draft stock issue")
async def create_issue(
    body: IssueIn, principal: Operator, session: Session, request: Request, response: Response
) -> IssueOut:
    plan = await _check(session, principal, Catalog(session, principal.tenant_id), body)
    issue_id = uuid4()
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO workflow.issues (tenant_id, id, number, status, facility_id, store_id, "
                    "strategy, cost_center, needed_by, notes, recipe_id, produce_sku_id, produce_quantity, "
                    "created_by, updated_by) VALUES (:t, :id, :n, 'draft', :f, :s, :strategy, :cc, :nb, "
                    ":notes, :recipe_id, :produce_sku_id, :produce_quantity, :a, :a) RETURNING *"
                ),
                {
                    **_plan_values(plan),
                    "t": principal.tenant_id,
                    "id": issue_id,
                    "n": await docs.next_number(
                        session, principal.tenant_id, DOC, production=body.produce is not None
                    ),
                    "f": body.facility_id,
                    "s": body.store_id,
                    "strategy": body.strategy,
                    "cc": body.cost_center,
                    "nb": body.needed_by,
                    "notes": body.notes,
                    "a": principal.user_id,
                },
            )
        )
        .mappings()
        .one()
    )
    await _write_lines(session, principal.tenant_id, issue_id, plan)
    await docs.status_changed(session, DOC, row, principal.user_id, previous=None)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{issue_id}"
    return _respond(response, await _out(session, row))


async def raise_for_order(
    session: AsyncSession,
    tenant_id: UUID,
    actor: str,
    *,
    facility_id: UUID,
    sku_id: UUID,
    quantity: Decimal,
    order_id: UUID,
    line_id: UUID,
    notes: str,
) -> Row:
    """A draft production issue for a customer order line, from the product's active recipe
    (``NO_ACTIVE_RECIPE`` when it has none). Production submits it like any other issue."""
    catalog = Catalog(session, tenant_id)
    recipe = await recipes.active_for(session, tenant_id, sku_id)
    needs = await recipes.requirements(session, catalog, recipe, quantity)
    plan = Plan(
        lines=[(n.sku_id, n.total, n.wastage_quantity) for n in needs],
        recipe_id=recipe["id"],
        produce=ProduceIn(sku_id=sku_id, quantity=quantity),
    )
    issue_id = uuid4()
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO workflow.issues (tenant_id, id, number, status, facility_id, strategy, "
                    "notes, recipe_id, produce_sku_id, produce_quantity, customer_order_id, "
                    "customer_order_line_id, created_by, updated_by) VALUES (:t, :id, :n, 'draft', :f, "
                    "'fefo', :notes, :recipe_id, :produce_sku_id, :produce_quantity, :o, :l, :a, :a) "
                    "RETURNING *"
                ),
                {
                    **_plan_values(plan),
                    "t": tenant_id,
                    "id": issue_id,
                    "n": await docs.next_number(session, tenant_id, DOC, production=True),
                    "f": facility_id,
                    "notes": notes,
                    "o": order_id,
                    "l": line_id,
                    "a": actor,
                },
            )
        )
        .mappings()
        .one()
    )
    await _write_lines(session, tenant_id, issue_id, plan)
    await docs.status_changed(session, DOC, row, actor, previous=None)
    return row


_LINE_COUNT = (
    "(SELECT count(*) FROM workflow.issue_lines l WHERE l.tenant_id = x.tenant_id AND l.issue_id = x.id)"
)
_COLUMNS = {
    "number": Col("x.number"),
    "status": Col("x.status", "exact"),
    "facility": Col("f.code"),
    "makes": Col(
        "(SELECT ps.sku_code FROM workflow.skus ps "
        "WHERE ps.tenant_id = x.tenant_id AND ps.id = x.produce_sku_id)"
    ),
    "cc": Col("x.cost_center"),
    "needed": Col("x.needed_by", "date"),
    "lines": Col(_LINE_COUNT, "number"),
    "created": Col("x.created_at", "date"),
}


@router.get("/issues", summary="Stock issues, newest first")
async def list_issues(
    principal: Reader,
    session: Session,
    status: Status | None = None,
    facility_id: FacilityQuery = None,
    q: Annotated[str | None, Query(max_length=100, description="Number or cost center")] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[IssueSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["x.tenant_id = :t", scope_sql(principal, "f.path", params)]
    where += filters_sql(_COLUMNS, filters, params)
    if status is not None:
        where.append("x.status = :status")
        params["status"] = status
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if q:
        where.append("(x.number ILIKE :q ESCAPE '\\' OR x.cost_center ILIKE :q ESCAPE '\\')")
        params["q"] = like_pattern(q)
    body = (
        "FROM workflow.issues x "
        "JOIN workflow.facilities f ON f.tenant_id = x.tenant_id AND f.id = x.facility_id "
        f"WHERE {' AND '.join(where)}"
    )
    total = (await session.execute(text(f"SELECT count(*) {body}"), params)).scalar_one()  # noqa: S608
    rows = (
        await session.execute(
            text(
                f"SELECT x.*, f.code AS facility_code, {_LINE_COUNT} AS line_count, {_PRODUCE_SQL} "  # noqa: S608
                f"{body} ORDER BY {order_sql(_COLUMNS, sort, 'x.created_at DESC, x.number DESC')} "
                "LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [IssueSummary(**_summary_fields(r, r["facility_code"], r["line_count"])) for r in rows]
    return Page[IssueSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/issues/{issue_id}", summary="An issue with its lines and reservations")
async def get_issue(issue_id: UUID, principal: Reader, session: Session, response: Response) -> IssueOut:
    return _respond(response, await _out(session, await visible(session, principal, issue_id)))


@router.put("/issues/{issue_id}", summary="Replace a draft issue (header and lines)")
async def replace_issue(
    issue_id: UUID,
    body: IssueIn,
    principal: Operator,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> IssueOut:
    row = await visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    plan = await _check(session, principal, Catalog(session, principal.tenant_id), body)
    await _write_lines(session, principal.tenant_id, issue_id, plan)
    row = await docs.update(
        session,
        DOC,
        row,
        principal.user_id,
        {
            **_plan_values(plan),
            "facility_id": body.facility_id,
            "store_id": body.store_id,
            "strategy": body.strategy,
            "cost_center": body.cost_center,
            "needed_by": body.needed_by,
            "notes": body.notes,
            "last_error": None,
        },
    )
    return _respond(response, await _out(session, row))


@router.post(
    "/issues/{issue_id}/submit", summary="Submit: for approval, or reserved at once if none is needed"
)
async def submit_issue(
    issue_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> IssueOut:
    row = await visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    if not await _lines(session, row):
        raise ProblemError("An issue needs at least one line", status=422, code="NO_LINES")
    if (await tenant_settings.load(session, principal.tenant_id)).require_issue_approval:
        row = await docs.update(session, DOC, row, principal.user_id, {"status": "submitted"})
    else:
        row = await _reserve(session, principal, row, approved_by=None)
        response.status_code = 202
    return _respond(response, await _out(session, row))


@router.post("/issues/{issue_id}/approve", status_code=202, summary="Approve: inventory reserves the stock")
async def approve_issue(
    issue_id: UUID, principal: Approver, session: Session, response: Response, if_match: IfMatch = None
) -> IssueOut:
    row = await visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "submitted")
    await tenant_settings.require_not_own(session, principal, row, "issue")
    row = await _reserve(session, principal, row, approved_by=principal.user_id)
    return _respond(response, await _out(session, row))


@router.post(
    "/issues/{issue_id}/fulfill", status_code=202, summary="Fulfil: consume reserved (or picked) stock"
)
async def fulfill_issue(
    issue_id: UUID,
    principal: Operator,
    session: Session,
    response: Response,
    body: FulfilIn | None = None,
    if_match: IfMatch = None,
) -> IssueOut:
    row = await visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, *_HOLDING)
    only_picked = body is not None and body.only_picked
    lines = []
    for r in await reservations(session, row, active_only=True):
        quantity = Decimal(r["picked_quantity"]) if only_picked else Decimal(r["open_quantity"])
        if quantity > 0:
            lines.append(
                {
                    "stock_item_id": str(r["stock_item_id"]),
                    "facility_id": str(r["facility_id"]),
                    "store_id": str(r["store_id"]),
                    "quantity": str(quantity),
                    "reservation_id": str(r["id"]),
                }
            )
    if not lines:
        if only_picked:
            raise Conflict("Nothing has been picked for this issue yet", code="NOTHING_PICKED")
        raise Conflict("Nothing is reserved for this issue", code="NOTHING_RESERVED")
    row = await docs.request_posting(
        session,
        principal,
        DOC,
        row,
        action="fulfill",
        transaction={"kind": "consumption", "lines": lines},
        status="fulfilling",
    )
    return _respond(response, await _out(session, row))


@router.post("/issues/{issue_id}/close", summary="Close a partially fulfilled issue; the rest is given back")
async def close_issue(
    issue_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> IssueOut:
    row = await visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "partially_fulfilled")
    row = await _release(session, principal, row, "close", "closed")
    if row["status"] == "releasing":
        response.status_code = 202
    return _respond(response, await _out(session, row))


@router.post("/issues/{issue_id}/extend", summary="Hold the reservations longer")
async def extend_issue(
    issue_id: UUID,
    body: ExtendIn,
    principal: Approver,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> IssueOut:
    row = await visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, *_HOLDING)
    if row["reserved_until"] is None:
        raise Conflict("These reservations are held until used", code="NO_HOLD_LIMIT")
    start = max(row["reserved_until"], datetime.now(UTC))
    row = await docs.update(
        session, DOC, row, principal.user_id, {"reserved_until": start + timedelta(days=body.days)}
    )
    return _respond(response, await _out(session, row))


@router.post("/issues/{issue_id}/cancel", summary="Cancel; an approved issue releases its reservations first")
async def cancel_issue(
    issue_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> IssueOut:
    row = await visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft", "submitted", "approved")
    if row["status"] != "approved":
        row = await docs.update(session, DOC, row, principal.user_id, {"status": "cancelled"})
        return _respond(response, await _out(session, row))
    if not principal.has_any_role(*APPROVE_ROLES):
        raise Forbidden("Only a supervisor can cancel an approved issue", code="ROLE_NOT_ALLOWED")
    row = await _release(session, principal, row, "release", "cancelled")
    if row["status"] == "releasing":
        response.status_code = 202
    return _respond(response, await _out(session, row))


@router.post(
    "/issues/{issue_id}/output",
    status_code=202,
    summary="Record what a production issue made: inventory receives it against the issue",
)
async def record_output(
    issue_id: UUID,
    body: OutputIn,
    principal: Operator,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> IssueOut:
    row = await visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    if row["produce_sku_id"] is None:
        raise Conflict("Only an issue raised for a product records what was made", code="NOT_PRODUCTION")
    docs.require_status(row, "fulfilled", "closed")
    if row["pending_key"] is not None:
        raise Conflict("The last output is still being recorded", code="OUTPUT_PENDING")
    catalog = Catalog(session, principal.tenant_id)
    sku = await catalog.sku(row["produce_sku_id"])
    check_precision(sku, body.quantity)
    if body.lot_code is not None and sku.tracking_mode != "lot_quantity":
        raise ProblemError(
            f"lot_code does not apply to SKU {sku.sku_code} ({sku.tracking_mode})",
            status=422,
            code="FIELD_NOT_APPLICABLE",
            extras={"field": "lot_code"},
        )
    made = body.manufacture_date or datetime.now(UTC).date()
    if made > datetime.now(UTC).date() + timedelta(days=1):  # a day's slack for time zones
        raise ProblemError(
            "The manufacture date is in the future", status=422, code="MANUFACTURE_DATE_FUTURE"
        )
    if body.expiry_date is not None and body.expiry_date < made:
        raise ProblemError("It expires before it was made", status=422, code="EXPIRY_BEFORE_MANUFACTURE")
    facility = await catalog.facility(body.facility_id or row["facility_id"])
    principal.require_facility(facility.path)
    line: dict[str, Any] = {
        "sku_id": str(sku.id),
        "facility_id": str(facility.id),
        "quantity": str(body.quantity),
        "manufacture_date": made.isoformat(),
    }
    store_id = body.store_id or row["store_id"]
    if store_id is not None:
        await catalog.store(store_id)
        line["store_id"] = str(store_id)
    if sku.tracking_mode == "lot_quantity":
        line["lot_code"] = body.lot_code or row["number"]
    if body.expiry_date is not None:
        line["expiry_date"] = body.expiry_date.isoformat()
    row = await docs.request_posting(
        session,
        principal,
        DOC,
        row,
        action="output",
        transaction={"kind": "receipt", "lines": [line]},
        status=row["status"],
    )
    return _respond(response, await _out(session, row))


@router.put(
    "/issues/{issue_id}/wastage",
    summary="Record how much of the issued material was really wasted (replaces the line's last figure)",
)
async def record_wastage(
    issue_id: UUID,
    body: WastageIn,
    principal: Operator,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> IssueOut:
    row = await visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "partially_fulfilled", "fulfilled", "closed")
    lines = {line["line_no"]: line for line in await _lines(session, row)}
    catalog = Catalog(session, principal.tenant_id)
    seen: set[int] = set()
    for n, entry in enumerate(body.lines):
        line = lines.get(entry.line_no)
        if line is None or entry.line_no in seen:
            raise ProblemError(
                f"Line {entry.line_no} is not on this issue or appears twice",
                status=422,
                code="UNKNOWN_LINE",
                extras={"line": entry.line_no},
            )
        seen.add(entry.line_no)
        issued = Decimal(line["fulfilled_quantity"])
        if entry.wasted_quantity > issued:
            raise ProblemError(
                "More wasted than was issued on this line",
                status=422,
                code="WASTAGE_TOO_LARGE",
                extras={"line": entry.line_no, "issued": str(issued)},
            )
        check_precision(
            await catalog.sku(line["sku_id"]), entry.wasted_quantity, f"lines[{n}].wasted_quantity"
        )
    for entry in body.lines:
        values = {
            "t": principal.tenant_id,
            "i": row["id"],
            "n": entry.line_no,
            "w": entry.wasted_quantity,
            "notes": entry.notes,
            "by": principal.user_id,
        }
        await session.execute(
            text(
                "UPDATE workflow.issue_lines SET wasted_quantity = :w, wastage_notes = :notes, "
                "wastage_recorded_by = :by, wastage_recorded_at = now() "
                "WHERE tenant_id = :t AND issue_id = :i AND line_no = :n"
            ),
            values,
        )
        await session.execute(
            text(
                "INSERT INTO workflow.issue_wastage_records (tenant_id, issue_id, line_no, wasted_quantity, "
                "notes, recorded_by) VALUES (:t, :i, :n, :w, :notes, :by)"
            ),
            values,
        )
    row = await docs.update(session, DOC, row, principal.user_id, {})
    return _respond(response, await _out(session, row))


# --- picking by scan -----------------------------------------------------------------------------------


async def scan_pick(
    session: AsyncSession, principal: Principal, issue_id: UUID, code: str, quantity: Decimal | None
) -> tuple[Row, list[dict[str, str]]]:
    """Record that scanned stock was picked for an issue. Only reserved stock can be picked, so the
    operator cannot take a later-expiring lot than the one FEFO/FIFO reserved."""
    row = await visible(session, principal, issue_id, lock=True)
    docs.require_status(row, *_HOLDING)
    active = await reservations(session, row, active_only=True)
    matched = [r for r in active if r["code"] == code or r["code"].startswith(code + "-")]
    if not matched:
        suggestions = [
            r["code"] for r in active if Decimal(r["open_quantity"]) > Decimal(r["picked_quantity"])
        ]
        raise Conflict(
            "This stock is not reserved for this issue; pick one of the suggested codes",
            code="NOT_RESERVED_FOR_ISSUE",
            extras={"code": code, "suggested": suggestions[:10]},
        )
    if quantity is not None and len(matched) != 1:
        raise ProblemError("A quantity needs the code of one stock item", status=422, code="SCAN_TOO_BROAD")
    picked: list[dict[str, str]] = []
    for r in matched:
        left = Decimal(r["open_quantity"]) - Decimal(r["picked_quantity"])
        take = left if quantity is None else quantity
        if take > left:
            raise Conflict(
                "More than is left to pick from this stock",
                code="PICK_TOO_LARGE",
                extras={"left": str(left), "code": r["code"]},
            )
        if take <= 0:
            continue
        check_precision(await Catalog(session, principal.tenant_id).sku(r["sku_id"]), take)
        await session.execute(
            text(
                "UPDATE workflow.issue_reservations SET picked_quantity = picked_quantity + :q "
                "WHERE tenant_id = :t AND id = :i"
            ),
            {"q": take, "t": row["tenant_id"], "i": r["id"]},
        )
        picked.append({"code": r["code"], "quantity": str(take)})
    if not picked:
        raise Conflict("This stock has already been picked", code="ALREADY_PICKED", extras={"code": code})
    row = await docs.update(session, DOC, row, principal.user_id, {})
    return row, picked


# --- reservation expiry --------------------------------------------------------------------------------


async def expire_due(session: AsyncSession, limit: int = 50) -> int:
    """Give back the reservations of issues whose hold ran out. Safe to run on several instances at once."""
    rows = (
        await session.execute(
            text(
                "SELECT * FROM workflow.issues WHERE status IN ('approved', 'partially_fulfilled') "
                "AND reserved_until IS NOT NULL AND reserved_until < now() "
                "ORDER BY reserved_until LIMIT :l FOR UPDATE SKIP LOCKED"
            ),
            {"l": limit},
        )
    ).mappings()
    count = 0
    for row in list(rows):
        done = "closed" if await _anything_issued(session, row) else "expired"
        await _release(session, EXPIRY_ACTOR, row, "expire", done)
        count += 1
    return count


# --- inventory's answers -----------------------------------------------------------------------------


async def _store_reservations(
    session: AsyncSession, row: Row, payload: dict[str, Any], *, picked_reset: bool
) -> None:
    for r in payload.get("reservations", []):
        await session.execute(
            text(
                "INSERT INTO workflow.issue_reservations (tenant_id, id, issue_id, stock_item_id, code, "
                "sku_id, facility_id, store_id, quantity, open_quantity, status, expiry_date) "
                "VALUES (:t, :id, :i, :item, :code, :sku, :f, :s, :q, :o, :st, :exp) "
                "ON CONFLICT (tenant_id, id) DO UPDATE SET open_quantity = EXCLUDED.open_quantity, "
                "status = EXCLUDED.status" + (", picked_quantity = 0" if picked_reset else "")
            ),
            {
                "t": row["tenant_id"],
                "id": r["id"],
                "i": row["id"],
                "item": r["stock_item_id"],
                "code": r["code"],
                "sku": r["sku_id"],
                "f": r["facility_id"],
                "s": r["store_id"],
                "q": Decimal(r["quantity"]),
                "o": Decimal(r["open_quantity"]),
                "st": r["status"],
                "exp": date.fromisoformat(r["expiry_date"]) if r.get("expiry_date") else None,
            },
        )


async def _record_consumption(session: AsyncSession, row: Row, m: dict[str, Any], at: datetime) -> None:
    await session.execute(
        text(
            "INSERT INTO workflow.issue_consumptions (tenant_id, issue_id, stock_item_id, code, item_kind, "
            "sku_id, facility_id, store_id, quantity, last_issued_at) "
            "VALUES (:t, :i, :item, :code, :kind, :sku, :f, :s, :q, :at) "
            "ON CONFLICT (tenant_id, issue_id, stock_item_id) DO UPDATE SET "
            "quantity = workflow.issue_consumptions.quantity + EXCLUDED.quantity, "
            "last_issued_at = EXCLUDED.last_issued_at"
        ),
        {
            "t": row["tenant_id"],
            "i": row["id"],
            "item": m["stock_item_id"],
            "code": m["code"],
            "kind": m["item_kind"],
            "sku": m["sku_id"],
            "f": m["facility_id"],
            "s": m["store_id"],
            "q": Decimal(m["quantity"]),
            "at": at,
        },
    )


async def on_posted(
    session: AsyncSession, row: Row, event_type: str, payload: dict[str, Any], actor: str
) -> None:
    status, action = row["status"], docs.pending_action(row)
    at = datetime.fromisoformat(payload["occurred_at"])
    if action == "output" and event_type == "inventory.stock_received":
        await _record_output(session, row, payload, at, actor)
    elif status == "reserving" and event_type == "inventory.stock_reserved":
        await _store_reservations(session, row, payload, picked_reset=False)
        hold = (await tenant_settings.load(session, row["tenant_id"])).reservation_hold_days
        values = {
            "status": "approved",
            "pending_key": None,
            "approved_at": at,
            "reserved_until": at + timedelta(days=hold) if hold else None,
        }
        await docs.update(session, DOC, row, actor, values)
    elif status == "fulfilling" and event_type == "inventory.stock_consumed":
        await _store_reservations(session, row, payload, picked_reset=True)
        consumed: dict[str, Decimal] = {}
        for m in payload.get("movements", []):
            consumed[m["sku_id"]] = consumed.get(m["sku_id"], Decimal(0)) + Decimal(m["quantity"])
            await _record_consumption(session, row, m, at)
        for sku_id, quantity in consumed.items():
            await session.execute(
                text(
                    "UPDATE workflow.issue_lines SET fulfilled_quantity = fulfilled_quantity + :q "
                    "WHERE tenant_id = :t AND issue_id = :i AND sku_id = :sku"
                ),
                {"q": quantity, "t": row["tenant_id"], "i": row["id"], "sku": sku_id},
            )
        if await reservations(session, row, active_only=True):
            await docs.update(
                session, DOC, row, actor, {"status": "partially_fulfilled", "pending_key": None}
            )
        else:
            values = {"status": "fulfilled", "pending_key": None, "fulfilled_at": at, "reserved_until": None}
            await docs.update(session, DOC, row, actor, values)
    elif status == "releasing" and event_type == "inventory.reservation_released":
        await _store_reservations(session, row, payload, picked_reset=True)
        if action == "release":
            done = "cancelled"
        elif action == "close":
            done = "closed"
        else:
            done = "closed" if await _anything_issued(session, row) else "expired"
        await docs.update(session, DOC, row, actor, _finished(done))


async def _record_output(
    session: AsyncSession, row: Row, payload: dict[str, Any], at: datetime, actor: str
) -> None:
    expiries = {i["id"]: i.get("expiry_date") for i in payload.get("stock_items", [])}
    movements = payload.get("movements", [])
    for m in movements:
        if m.get("to_status") is None:
            continue
        expiry = expiries.get(m["stock_item_id"])
        if expiry is None:
            known = (
                await session.execute(
                    text(
                        "SELECT expiry_date FROM workflow.issue_outputs WHERE tenant_id = :t "
                        "AND stock_item_id = :item LIMIT 1"
                    ),
                    {"t": row["tenant_id"], "item": m["stock_item_id"]},
                )
            ).scalar_one_or_none()
            expiry = known.isoformat() if known else None
        await session.execute(
            text(
                "INSERT INTO workflow.issue_outputs (tenant_id, issue_id, stock_item_id, code, item_kind, "
                "sku_id, facility_id, store_id, qc_status, quantity, expiry_date, recorded_at, recorded_by) "
                "VALUES (:t, :i, :item, :code, :kind, :sku, :f, :s, :q, :qty, :exp, :at, :by) "
                "ON CONFLICT (tenant_id, issue_id, stock_item_id, facility_id, store_id) DO UPDATE SET "
                "quantity = workflow.issue_outputs.quantity + EXCLUDED.quantity, "
                "recorded_at = EXCLUDED.recorded_at"
            ),
            {
                "t": row["tenant_id"],
                "i": row["id"],
                "item": m["stock_item_id"],
                "code": m["code"],
                "kind": m["item_kind"],
                "sku": m["sku_id"],
                "f": m["facility_id"],
                "s": m["store_id"],
                "q": m["to_status"],
                "qty": Decimal(m["quantity"]),
                "exp": date.fromisoformat(expiry) if expiry else None,
                "at": at,
                "by": actor,
            },
        )
    row = await docs.update(session, DOC, row, actor, {"pending_key": None})
    await inspections.open_for(session, row, DOC, movements, actor)


async def on_rejected(session: AsyncSession, row: Row, problem: dict[str, Any], actor: str) -> None:
    status = row["status"]
    if docs.pending_action(row) == "output":
        await docs.update(session, DOC, row, actor, {"pending_key": None, "last_error": problem})
        return
    if status == "reserving":
        back = "submitted" if row["approved_by"] is not None else "draft"
        values: dict[str, Any] = {"status": back, "approved_by": None}
    elif status in ("fulfilling", "releasing"):
        values = {"status": "partially_fulfilled" if await _anything_issued(session, row) else "approved"}
    else:
        return
    await docs.update(session, DOC, row, actor, {**values, "pending_key": None, "last_error": problem})
