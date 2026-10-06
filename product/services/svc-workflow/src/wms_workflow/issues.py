"""Stock issues (P2-F03): a department asks for stock; a supervisor approves; the stock is reserved and then
consumed.

draft → submitted → (approve) reserving → approved → (fulfill) fulfilling → fulfilled. Cancelling a draft
or submitted issue is immediate; cancelling an approved one releases its reservations first (releasing).
Approval reserves the stock (FEFO/FIFO) inside the issue's facility (and below) and, if given, its store,
so what was approved is what will be issued. Each SKU appears once per issue.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import ProblemError
from wms_common.patching import IfMatch, check_version, set_etag

from . import documents as docs
from .common import (
    APPROVE_ROLES,
    Approver,
    Body,
    Catalog,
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
    like_pattern,
    scope_sql,
)
from .documents import ProblemOut

router = APIRouter(tags=["issues"])
DOC = "stock_issue"
Status = Literal[
    "draft", "submitted", "reserving", "approved", "fulfilling", "fulfilled", "releasing", "cancelled"
]
Strategy = Literal["fefo", "fifo"]

# --- models ----------------------------------------------------------------------------------------


class IssueLineIn(Body):
    sku_id: UUID
    quantity: Quantity


class IssueIn(Body):
    facility_id: UUID  # stock is taken from this facility and everything below it
    store_id: UUID | None = None  # None = any allocatable store
    strategy: Strategy = "fefo"
    cost_center: ShortText | None = None  # department / cost object charged
    needed_by: date | None = None
    notes: LongText | None = None
    lines: list[IssueLineIn] = Field(default_factory=list, max_length=500)


class IssueLineOut(BaseModel):
    line_no: int
    sku_id: UUID
    sku_code: str
    quantity: Qty
    fulfilled_quantity: Qty


class IssueReservationOut(BaseModel):
    id: UUID
    stock_item_id: UUID
    code: str
    sku_id: UUID
    facility_id: UUID
    store_id: UUID
    quantity: Qty
    open_quantity: Qty
    status: str
    expiry_date: date | None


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
    line_count: int
    last_error: ProblemOut | None
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    approved_by: str | None
    approved_at: datetime | None
    fulfilled_at: datetime | None


class IssueOut(IssueSummary):
    notes: str | None
    lines: list[IssueLineOut]
    reservations: list[IssueReservationOut]


# --- helpers -------------------------------------------------------------------------------------------


async def _check(principal: Principal, catalog: Catalog, body: IssueIn) -> None:
    facility = await catalog.facility(body.facility_id)
    principal.require_facility(facility.path)
    if body.store_id is not None:
        await catalog.store(body.store_id)
    seen: set[UUID] = set()
    for n, line in enumerate(body.lines, start=1):
        if line.sku_id in seen:
            raise ProblemError(
                "Each SKU may appear once per issue", status=422, code="DUPLICATE_SKU", extras={"line": n}
            )
        seen.add(line.sku_id)
        check_precision(await catalog.sku(line.sku_id), line.quantity, f"lines[{n}].quantity")


async def _write_lines(
    session: AsyncSession, tenant_id: UUID, issue_id: UUID, lines: list[IssueLineIn]
) -> None:
    await session.execute(
        text("DELETE FROM workflow.issue_lines WHERE tenant_id = :t AND issue_id = :i"),
        {"t": tenant_id, "i": issue_id},
    )
    for n, line in enumerate(lines, start=1):
        await session.execute(
            text(
                "INSERT INTO workflow.issue_lines (tenant_id, issue_id, line_no, sku_id, quantity) "
                "VALUES (:t, :i, :n, :sku, :q)"
            ),
            {"t": tenant_id, "i": issue_id, "n": n, "sku": line.sku_id, "q": line.quantity},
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


async def _reservations(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT * FROM workflow.issue_reservations WHERE tenant_id = :t AND issue_id = :i "
            "ORDER BY sku_id, expiry_date NULLS LAST, code"
        ),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    return list(result.mappings().all())


_SUMMARY = (
    "id", "number", "status", "facility_id", "store_id", "strategy", "cost_center", "needed_by", "version",
    "created_by", "created_at", "updated_at", "approved_by", "approved_at", "fulfilled_at",
)  # fmt: skip


def _summary_fields(row: Row, facility_code: str | None, line_count: int) -> dict[str, Any]:
    return {
        **{k: row[k] for k in _SUMMARY},
        "facility_code": facility_code or "?",
        "line_count": line_count,
        "last_error": docs.last_error(row),
    }


async def _out(session: AsyncSession, row: Row) -> IssueOut:
    lines = await _lines(session, row)
    facility = await Catalog(session, row["tenant_id"]).facility(row["facility_id"])
    return IssueOut(
        **_summary_fields(row, facility.code, len(lines)),
        notes=row["notes"],
        lines=[IssueLineOut.model_validate(dict(line)) for line in lines],
        reservations=[IssueReservationOut.model_validate(dict(r)) for r in await _reservations(session, row)],
    )


async def _visible(session: AsyncSession, principal: Principal, issue_id: UUID, *, lock: bool = False) -> Row:
    row = await docs.load(session, DOC, principal.tenant_id, issue_id, lock=lock)
    facility = await Catalog(session, principal.tenant_id).facility(row["facility_id"])
    principal.require_facility(facility.path)
    return row


def _respond(response: Response, out: IssueOut) -> IssueOut:
    set_etag(response, out.version)
    return out


# --- endpoints ---------------------------------------------------------------------------------------


@router.post("/issues", status_code=201, summary="Create a draft stock issue")
async def create_issue(
    body: IssueIn, principal: Operator, session: Session, request: Request, response: Response
) -> IssueOut:
    await _check(principal, Catalog(session, principal.tenant_id), body)
    issue_id = uuid4()
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO workflow.issues (tenant_id, id, number, status, facility_id, store_id, "
                    "strategy, cost_center, needed_by, notes, created_by, updated_by) "
                    "VALUES (:t, :id, :n, 'draft', :f, :s, :strategy, :cc, :nb, :notes, :a, :a) RETURNING *"
                ),
                {
                    "t": principal.tenant_id,
                    "id": issue_id,
                    "n": await docs.next_number(session, principal.tenant_id, DOC),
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
    await _write_lines(session, principal.tenant_id, issue_id, body.lines)
    await docs.status_changed(session, DOC, row, principal.user_id, previous=None)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{issue_id}"
    return _respond(response, await _out(session, row))


@router.get("/issues", summary="Stock issues, newest first")
async def list_issues(
    principal: Reader,
    session: Session,
    status: Status | None = None,
    facility_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=100, description="Number or cost center")] = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[IssueSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["x.tenant_id = :t", scope_sql(principal, "f.path", params)]
    for column, value in (("status", status), ("facility_id", facility_id)):
        if value is not None:
            where.append(f"x.{column} = :{column}")
            params[column] = value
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
                "SELECT x.*, f.code AS facility_code, (SELECT count(*) FROM workflow.issue_lines l "  # noqa: S608
                "WHERE l.tenant_id = x.tenant_id AND l.issue_id = x.id) AS line_count "
                f"{body} ORDER BY x.created_at DESC, x.number DESC LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [IssueSummary(**_summary_fields(r, r["facility_code"], r["line_count"])) for r in rows]
    return Page[IssueSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/issues/{issue_id}", summary="An issue with its lines and reservations")
async def get_issue(issue_id: UUID, principal: Reader, session: Session, response: Response) -> IssueOut:
    return _respond(response, await _out(session, await _visible(session, principal, issue_id)))


@router.put("/issues/{issue_id}", summary="Replace a draft issue (header and lines)")
async def replace_issue(
    issue_id: UUID,
    body: IssueIn,
    principal: Operator,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> IssueOut:
    row = await _visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    await _check(principal, Catalog(session, principal.tenant_id), body)
    await _write_lines(session, principal.tenant_id, issue_id, body.lines)
    row = await docs.update(
        session,
        DOC,
        row,
        principal.user_id,
        {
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


@router.post("/issues/{issue_id}/submit", summary="Submit a draft for approval")
async def submit_issue(
    issue_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> IssueOut:
    row = await _visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    if not await _lines(session, row):
        raise ProblemError("An issue needs at least one line", status=422, code="NO_LINES")
    row = await docs.update(session, DOC, row, principal.user_id, {"status": "submitted"})
    return _respond(response, await _out(session, row))


@router.post("/issues/{issue_id}/approve", status_code=202, summary="Approve: inventory reserves the stock")
async def approve_issue(
    issue_id: UUID, principal: Approver, session: Session, response: Response, if_match: IfMatch = None
) -> IssueOut:
    row = await _visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "submitted")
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
    row = await docs.request_posting(
        session,
        principal,
        DOC,
        row,
        action="reserve",
        transaction={"kind": "reserve", "lines": lines},
        status="reserving",
        values={"approved_by": principal.user_id},
    )
    return _respond(response, await _out(session, row))


@router.post(
    "/issues/{issue_id}/fulfill", status_code=202, summary="Fulfill: inventory consumes the reserved stock"
)
async def fulfill_issue(
    issue_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> IssueOut:
    row = await _visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "approved")
    open_reservations = [r for r in await _reservations(session, row) if r["status"] == "active"]
    lines = [
        {
            "stock_item_id": str(r["stock_item_id"]),
            "facility_id": str(r["facility_id"]),
            "store_id": str(r["store_id"]),
            "quantity": str(r["open_quantity"]),
            "reservation_id": str(r["id"]),
        }
        for r in open_reservations
    ]
    if not lines:
        raise ProblemError("Nothing is reserved for this issue", status=409, code="NOTHING_RESERVED")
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


@router.post("/issues/{issue_id}/cancel", summary="Cancel; an approved issue releases its reservations first")
async def cancel_issue(
    issue_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> IssueOut:
    row = await _visible(session, principal, issue_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft", "submitted", "approved")
    if row["status"] != "approved":
        row = await docs.update(session, DOC, row, principal.user_id, {"status": "cancelled"})
        return _respond(response, await _out(session, row))
    if not principal.has_any_role(*APPROVE_ROLES):
        raise ProblemError(
            "Only a supervisor can cancel an approved issue", status=403, code="ROLE_NOT_ALLOWED"
        )
    lines = [
        {"reservation_id": str(r["id"])} for r in await _reservations(session, row) if r["status"] == "active"
    ]
    if not lines:
        row = await docs.update(session, DOC, row, principal.user_id, {"status": "cancelled"})
        return _respond(response, await _out(session, row))
    row = await docs.request_posting(
        session,
        principal,
        DOC,
        row,
        action="release",
        transaction={"kind": "release", "lines": lines},
        status="releasing",
    )
    response.status_code = 202
    return _respond(response, await _out(session, row))


# --- inventory's answers -----------------------------------------------------------------------------

_ANSWERS = {
    "reserving": ("inventory.stock_reserved", "approved"),
    "fulfilling": ("inventory.stock_consumed", "fulfilled"),
    "releasing": ("inventory.reservation_released", "cancelled"),
}
_BACK = {"reserving": "submitted", "fulfilling": "approved", "releasing": "approved"}


async def on_posted(
    session: AsyncSession, row: Row, event_type: str, payload: dict[str, Any], actor: str
) -> None:
    expected = _ANSWERS.get(row["status"])
    if expected is None or expected[0] != event_type:
        return
    for r in payload.get("reservations", []):
        await session.execute(
            text(
                "INSERT INTO workflow.issue_reservations (tenant_id, id, issue_id, stock_item_id, code, "
                "sku_id, facility_id, store_id, quantity, open_quantity, status, expiry_date) "
                "VALUES (:t, :id, :i, :item, :code, :sku, :f, :s, :q, :o, :st, :exp) "
                "ON CONFLICT (tenant_id, id) DO UPDATE SET "
                "open_quantity = EXCLUDED.open_quantity, status = EXCLUDED.status"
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
    values: dict[str, Any] = {"status": expected[1], "pending_key": None}
    at = datetime.fromisoformat(payload["occurred_at"])
    if expected[1] == "approved":
        values["approved_at"] = at
    if expected[1] == "fulfilled":
        values["fulfilled_at"] = at
        consumed: dict[str, Decimal] = {}
        for m in payload.get("movements", []):
            consumed[m["sku_id"]] = consumed.get(m["sku_id"], Decimal(0)) + Decimal(m["quantity"])
        for sku_id, quantity in consumed.items():
            await session.execute(
                text(
                    "UPDATE workflow.issue_lines SET fulfilled_quantity = fulfilled_quantity + :q "
                    "WHERE tenant_id = :t AND issue_id = :i AND sku_id = :sku"
                ),
                {"q": quantity, "t": row["tenant_id"], "i": row["id"], "sku": sku_id},
            )
    await docs.update(session, DOC, row, actor, values)


async def on_rejected(session: AsyncSession, row: Row, problem: dict[str, Any], actor: str) -> None:
    back = _BACK.get(row["status"])
    if back is None:
        return
    values: dict[str, Any] = {"status": back, "pending_key": None, "last_error": problem}
    if back == "submitted":
        values["approved_by"] = None
    await docs.update(session, DOC, row, actor, values)
