"""Stock corrections: set the quantity of stock positions to what was counted (or write stock off).

draft → (submit) submitted → (approve) posting → posted; an approver may reject a submitted correction
instead, and its author may withdraw it back to a draft. Each line is one stock position (stock item,
facility, store, QC status) with the quantity the system showed when it was added (``expected``) and the
quantity counted. Inventory posts one ``adjustment`` and refuses the lot if any position no longer holds
the expected quantity (``STOCK_CHANGED``): the correction returns to submitted with that problem, to be
withdrawn and counted again. Nobody approves their own correction unless the tenant allows it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.patching import IfMatch, check_version, set_etag

from . import documents as docs
from . import tenant_settings
from .common import (
    Approver,
    Body,
    Catalog,
    FacilityQuery,
    LimitQuery,
    LongText,
    NonNegative,
    OffsetQuery,
    Operator,
    Page,
    Qty,
    Reader,
    Row,
    ShortText,
    StockCode,
    check_precision,
    facilities_sql,
    like_pattern,
    scope_sql,
    under,
)
from .documents import ProblemOut

router = APIRouter(tags=["corrections"])
DOC = "stock_correction"
Status = Literal["draft", "submitted", "posting", "posted", "rejected", "cancelled"]
QcStatus = Literal["pending", "passed", "failed"]
Reason = Literal["count_difference", "damaged", "expired", "lost", "found", "data_entry", "other"]
MAX_LINES = 500

# --- models ----------------------------------------------------------------------------------------


class CorrectionLineIn(Body):
    stock_item_id: UUID
    code: StockCode
    sku_id: UUID
    facility_id: UUID
    store_id: UUID
    qc_status: QcStatus
    expected: NonNegative  # what the system showed when the line was added
    counted: NonNegative


class CorrectionIn(Body):
    facility_id: UUID
    reason_code: Reason
    notes: LongText | None = None
    lines: list[CorrectionLineIn] = Field(default_factory=list, max_length=MAX_LINES)

    @model_validator(mode="after")
    def _valid(self) -> CorrectionIn:
        if self.reason_code == "other" and self.notes is None:
            raise ValueError("notes are required when the reason is 'other'")
        seen: set[tuple[UUID, UUID, UUID, str]] = set()
        for line in self.lines:
            position = (line.stock_item_id, line.facility_id, line.store_id, line.qc_status)
            if position in seen:
                raise ValueError(f"stock {line.code} is listed twice for the same place and QC status")
            seen.add(position)
        return self


class RejectIn(Body):
    note: ShortText


class CorrectionLineOut(BaseModel):
    line_no: int
    stock_item_id: UUID
    code: str
    sku_id: UUID
    sku_code: str
    uom_code: str | None
    facility_id: UUID
    store_id: UUID
    qc_status: QcStatus
    expected: Qty
    counted: Qty
    delta: Qty


class CorrectionSummary(BaseModel):
    id: UUID
    number: str
    status: Status
    facility_id: UUID
    facility_code: str
    reason_code: Reason
    line_count: int
    increase_lines: int
    decrease_lines: int
    last_error: ProblemOut | None
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None
    approved_by: str | None
    approved_at: datetime | None
    rejected_by: str | None
    rejected_at: datetime | None
    posted_at: datetime | None


class CorrectionOut(CorrectionSummary):
    notes: str | None
    review_note: str | None
    lines: list[CorrectionLineOut]


# --- helpers -------------------------------------------------------------------------------------------

_LINE_COUNTS = (
    "(SELECT count(*) FROM workflow.correction_lines l WHERE l.tenant_id = x.tenant_id "
    "AND l.correction_id = x.id) AS line_count, "
    "(SELECT count(*) FROM workflow.correction_lines l WHERE l.tenant_id = x.tenant_id "
    "AND l.correction_id = x.id AND l.counted > l.expected) AS increase_lines, "
    "(SELECT count(*) FROM workflow.correction_lines l WHERE l.tenant_id = x.tenant_id "
    "AND l.correction_id = x.id AND l.counted < l.expected) AS decrease_lines"
)
_FROM = (
    "FROM workflow.corrections x "
    "JOIN workflow.facilities f ON f.tenant_id = x.tenant_id AND f.id = x.facility_id "
)
_SUMMARY = (
    "id", "number", "status", "facility_id", "reason_code", "version", "created_by", "created_at",
    "updated_at", "submitted_at", "approved_by", "approved_at", "rejected_by", "rejected_at", "posted_at",
)  # fmt: skip


def _summary_fields(row: Row) -> dict[str, Any]:
    return {
        **{k: row[k] for k in _SUMMARY},
        "facility_code": row["facility_code"],
        "line_count": row["line_count"],
        "increase_lines": row["increase_lines"],
        "decrease_lines": row["decrease_lines"],
        "last_error": docs.last_error(row),
    }


async def _check(session: AsyncSession, principal: Principal, body: CorrectionIn) -> None:
    catalog = Catalog(session, principal.tenant_id)
    facility = await catalog.facility(body.facility_id)
    principal.require_facility(facility.path)
    for n, line in enumerate(body.lines, start=1):
        place = await catalog.facility(line.facility_id)
        if not under(place.path, facility.path):
            raise ProblemError(
                f"lines[{n}] is not in {facility.code}",
                status=422,
                code="OUTSIDE_FACILITY",
                extras={"line": n, "facility": facility.code},
            )
        await catalog.store(line.store_id)
        sku = await catalog.sku(line.sku_id)
        check_precision(sku, line.counted, f"lines[{n}].counted")
        if sku.discrete and line.counted > 1:
            raise ProblemError(
                "A serial unit is counted as 0 or 1",
                status=422,
                code="SERIAL_QUANTITY",
                extras={"line": n, "code": line.code},
            )


async def _write_lines(
    session: AsyncSession, tenant_id: UUID, correction_id: UUID, lines: list[CorrectionLineIn]
) -> None:
    await session.execute(
        text("DELETE FROM workflow.correction_lines WHERE tenant_id = :t AND correction_id = :i"),
        {"t": tenant_id, "i": correction_id},
    )
    for n, line in enumerate(lines, start=1):
        await session.execute(
            text(
                "INSERT INTO workflow.correction_lines (tenant_id, correction_id, line_no, stock_item_id, "
                "code, sku_id, facility_id, store_id, qc_status, expected, counted) "
                "VALUES (:t, :i, :n, :item, :code, :sku, :f, :s, :qc, :e, :c)"
            ),
            {
                "t": tenant_id,
                "i": correction_id,
                "n": n,
                "item": line.stock_item_id,
                "code": line.code,
                "sku": line.sku_id,
                "f": line.facility_id,
                "s": line.store_id,
                "qc": line.qc_status,
                "e": line.expected,
                "c": line.counted,
            },
        )


async def _lines(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT l.*, l.counted - l.expected AS delta, coalesce(s.sku_code, '?') AS sku_code, "
            "s.base_uom_code AS uom_code FROM workflow.correction_lines l "
            "LEFT JOIN workflow.skus s ON s.tenant_id = l.tenant_id AND s.id = l.sku_id "
            "WHERE l.tenant_id = :t AND l.correction_id = :i ORDER BY l.line_no"
        ),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    return list(result.mappings().all())


async def _out(session: AsyncSession, row: Row) -> CorrectionOut:
    summary = (
        (
            await session.execute(
                text(f"SELECT x.*, f.code AS facility_code, {_LINE_COUNTS} {_FROM} "  # noqa: S608
                     "WHERE x.tenant_id = :t AND x.id = :i"),
                {"t": row["tenant_id"], "i": row["id"]},
            )
        )
        .mappings()
        .one()
    )  # fmt: skip
    return CorrectionOut(
        **_summary_fields(summary),
        notes=row["notes"],
        review_note=row["review_note"],
        lines=[CorrectionLineOut.model_validate(dict(line)) for line in await _lines(session, row)],
    )


async def _visible(
    session: AsyncSession, principal: Principal, correction_id: UUID, *, lock: bool = False
) -> Row:
    row = await docs.load(session, DOC, principal.tenant_id, correction_id, lock=lock)
    principal.require_facility(
        (await Catalog(session, principal.tenant_id).facility(row["facility_id"])).path
    )
    return row


def _require_author(principal: Principal, row: Row) -> None:
    if row["created_by"] != principal.user_id:
        raise ProblemError(
            "Only the person who raised this correction can do this", status=403, code="NOT_AUTHOR"
        )


async def _respond(session: AsyncSession, response: Response, row: Row) -> CorrectionOut:
    out = await _out(session, row)
    set_etag(response, out.version)
    return out


# --- endpoints ---------------------------------------------------------------------------------------


@router.post("/corrections", status_code=201, summary="Start a stock correction (draft)")
async def create_correction(
    body: CorrectionIn, principal: Operator, session: Session, request: Request, response: Response
) -> CorrectionOut:
    await _check(session, principal, body)
    correction_id = uuid4()
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO workflow.corrections (tenant_id, id, number, status, facility_id, "
                    "reason_code, notes, created_by, updated_by) "
                    "VALUES (:t, :id, :n, 'draft', :f, :r, :notes, :a, :a) RETURNING *"
                ),
                {
                    "t": principal.tenant_id,
                    "id": correction_id,
                    "n": await docs.next_number(session, principal.tenant_id, DOC),
                    "f": body.facility_id,
                    "r": body.reason_code,
                    "notes": body.notes,
                    "a": principal.user_id,
                },
            )
        )
        .mappings()
        .one()
    )
    await _write_lines(session, principal.tenant_id, correction_id, body.lines)
    await docs.status_changed(session, DOC, row, principal.user_id, previous=None)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{correction_id}"
    return await _respond(session, response, row)


_COLUMNS = {
    "number": Col("x.number"),
    "status": Col("x.status", "exact"),
    "facility": Col("f.code"),
    "reason": Col("x.reason_code", "exact"),
    "lines": Col(
        "(SELECT count(*) FROM workflow.correction_lines l WHERE l.tenant_id = x.tenant_id "
        "AND l.correction_id = x.id)",
        "number",
    ),
    "created": Col("x.created_at", "date"),
    "posted": Col("x.posted_at", "date"),
}


@router.get("/corrections", summary="Stock corrections, newest first")
async def list_corrections(
    principal: Reader,
    session: Session,
    status: Status | None = None,
    facility_id: FacilityQuery = None,
    q: Annotated[str | None, Query(max_length=100, description="Correction number")] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[CorrectionSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["x.tenant_id = :t", scope_sql(principal, "f.path", params)]
    where += filters_sql(_COLUMNS, filters, params)
    if status is not None:
        where.append("x.status = :status")
        params["status"] = status
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if q:
        where.append("x.number ILIKE :q ESCAPE '\\'")
        params["q"] = like_pattern(q)
    condition = " AND ".join(where)
    total = (
        await session.execute(text(f"SELECT count(*) {_FROM} WHERE {condition}"), params)  # noqa: S608
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT x.*, f.code AS facility_code, {_LINE_COUNTS} {_FROM} "  # noqa: S608
                f"WHERE {condition} "
                f"ORDER BY {order_sql(_COLUMNS, sort, 'x.created_at DESC, x.number DESC')} "
                "LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [CorrectionSummary(**_summary_fields(r)) for r in rows]
    return Page[CorrectionSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/corrections/{correction_id}", summary="A stock correction with its lines")
async def get_correction(
    correction_id: UUID, principal: Reader, session: Session, response: Response
) -> CorrectionOut:
    return await _respond(session, response, await _visible(session, principal, correction_id))


@router.put("/corrections/{correction_id}", summary="Replace a draft correction")
async def replace_correction(
    correction_id: UUID,
    body: CorrectionIn,
    principal: Operator,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> CorrectionOut:
    row = await _visible(session, principal, correction_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    await _check(session, principal, body)
    await _write_lines(session, principal.tenant_id, correction_id, body.lines)
    values = {
        "facility_id": body.facility_id,
        "reason_code": body.reason_code,
        "notes": body.notes,
        "last_error": None,
    }
    row = await docs.update(session, DOC, row, principal.user_id, values)
    return await _respond(session, response, row)


@router.post("/corrections/{correction_id}/submit", summary="Send a draft for approval")
async def submit_correction(
    correction_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> CorrectionOut:
    row = await _visible(session, principal, correction_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    lines = await _lines(session, row)
    if not lines:
        raise ProblemError("A correction needs at least one line", status=422, code="NO_LINES")
    unchanged = [line["code"] for line in lines if Decimal(line["delta"]) == 0]
    if unchanged:
        raise ProblemError(
            "Some lines count what the system already shows",
            status=422,
            code="NO_CHANGE",
            extras={"codes": unchanged[:20]},
        )
    values = {"status": "submitted", "submitted_at": datetime.now(UTC), "last_error": None}
    row = await docs.update(session, DOC, row, principal.user_id, values)
    return await _respond(session, response, row)


@router.post("/corrections/{correction_id}/withdraw", summary="Take a submitted correction back to draft")
async def withdraw_correction(
    correction_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> CorrectionOut:
    row = await _visible(session, principal, correction_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "submitted")
    _require_author(principal, row)
    row = await docs.update(session, DOC, row, principal.user_id, {"status": "draft", "submitted_at": None})
    return await _respond(session, response, row)


@router.post(
    "/corrections/{correction_id}/approve", status_code=202, summary="Approve: inventory posts the change"
)
async def approve_correction(
    correction_id: UUID, principal: Approver, session: Session, response: Response, if_match: IfMatch = None
) -> CorrectionOut:
    row = await _visible(session, principal, correction_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "submitted")
    await tenant_settings.require_not_own(session, principal, row, "correction")
    reason = f"{row['number']} {row['reason_code']}" + (f": {row['notes']}" if row["notes"] else "")
    transaction = {
        "kind": "adjustment",
        "reason": reason[:500],
        "lines": [
            {
                "stock_item_id": str(line["stock_item_id"]),
                "facility_id": str(line["facility_id"]),
                "store_id": str(line["store_id"]),
                "qc_status": line["qc_status"],
                "delta": str(line["delta"]),
                "expected": str(line["expected"]),
            }
            for line in await _lines(session, row)
        ],
    }
    values = {"approved_by": principal.user_id, "approved_at": datetime.now(UTC)}
    row = await docs.request_posting(
        session, principal, DOC, row, action="post", transaction=transaction, status="posting", values=values
    )
    return await _respond(session, response, row)


@router.post("/corrections/{correction_id}/reject", summary="Reject a submitted correction")
async def reject_correction(
    correction_id: UUID,
    body: RejectIn,
    principal: Approver,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> CorrectionOut:
    row = await _visible(session, principal, correction_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "submitted")
    values = {
        "status": "rejected",
        "rejected_by": principal.user_id,
        "rejected_at": datetime.now(UTC),
        "review_note": body.note,
    }
    row = await docs.update(session, DOC, row, principal.user_id, values)
    return await _respond(session, response, row)


@router.post("/corrections/{correction_id}/cancel", summary="Cancel a correction that was not approved")
async def cancel_correction(
    correction_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> CorrectionOut:
    row = await _visible(session, principal, correction_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft", "submitted")
    row = await docs.update(session, DOC, row, principal.user_id, {"status": "cancelled"})
    return await _respond(session, response, row)


# --- inventory's answers -----------------------------------------------------------------------------


async def on_posted(
    session: AsyncSession, row: Row, event_type: str, payload: dict[str, Any], actor: str
) -> None:
    if row["status"] == "posting" and event_type == "inventory.adjusted":
        at = datetime.fromisoformat(payload["occurred_at"])
        await docs.update(
            session, DOC, row, actor, {"status": "posted", "pending_key": None, "posted_at": at}
        )


async def on_rejected(session: AsyncSession, row: Row, problem: dict[str, Any], actor: str) -> None:
    if row["status"] == "posting":
        values = {"status": "submitted", "pending_key": None, "last_error": problem, "approved_by": None,
                  "approved_at": None}  # fmt: skip
        await docs.update(session, DOC, row, actor, values)
