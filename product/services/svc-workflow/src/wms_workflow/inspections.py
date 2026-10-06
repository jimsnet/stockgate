"""Quality inspections (P2-F02): the QC queue and its decisions.

An inspection is opened automatically for stock that arrives ``pending`` (a posted receipt, or a transfer
received with re-QC), one line per stock item and position. The inspector records how much of each line
passed and failed (partial decisions are fine: a sample of a lot can fail), then completes it; inventory
posts one ``qc`` transaction for the whole inspection.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import ProblemError
from wms_common.patching import IfMatch, check_version, set_etag

from . import documents as docs
from .common import (
    Body,
    Catalog,
    Inspector,
    LimitQuery,
    LongText,
    NonNegative,
    OffsetQuery,
    Page,
    Qty,
    Reader,
    ReasonCode,
    Row,
    check_precision,
    like_pattern,
    scope_sql,
)
from .documents import ProblemOut

router = APIRouter(tags=["quality"])
DOC = "quality_inspection"
Status = Literal["open", "posting", "completed", "cancelled"]

# --- models ----------------------------------------------------------------------------------------


class InspectionLineOut(BaseModel):
    line_no: int
    stock_item_id: UUID
    code: str
    sku_id: UUID
    sku_code: str
    facility_id: UUID
    store_id: UUID
    quantity: Qty
    passed_quantity: Qty | None
    failed_quantity: Qty | None
    reason_code: str | None
    notes: str | None


class InspectionSummary(BaseModel):
    id: UUID
    number: str
    status: Status
    facility_id: UUID
    facility_code: str
    source_type: str
    source_id: UUID
    source_number: str
    line_count: int
    decided_count: int
    last_error: ProblemOut | None
    version: int
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    completed_by: str | None


class InspectionOut(InspectionSummary):
    lines: list[InspectionLineOut]


class Decision(Body):
    """How much of a line passed and failed; the two must add up to the line quantity."""

    line_no: int = Field(ge=1)
    passed_quantity: NonNegative
    failed_quantity: NonNegative
    reason_code: ReasonCode | None = None  # why it failed
    notes: LongText | None = None

    @model_validator(mode="after")
    def _reason(self) -> Self:
        if self.failed_quantity > 0 and self.reason_code is None:
            raise ValueError("a failed quantity needs a reason_code")
        return self


class Decisions(Body):
    lines: list[Decision] = Field(min_length=1, max_length=10000)


# --- opening -------------------------------------------------------------------------------------------


async def open_for(
    session: AsyncSession, source: Row, source_type: str, movements: Sequence[dict[str, Any]], actor: str
) -> UUID | None:
    """Open an inspection for what arrived pending (movements of an inventory transaction)."""
    arrived: dict[tuple[str, str, str], dict[str, Any]] = {}
    for m in movements:
        if m.get("to_status") != "pending" or m.get("from_status") is not None:
            continue
        place = (m["stock_item_id"], m["facility_id"], m["store_id"])
        if place in arrived:
            arrived[place]["quantity"] += Decimal(m["quantity"])
        else:
            arrived[place] = {**m, "quantity": Decimal(m["quantity"])}
    if not arrived:
        return None
    lines = list(arrived.values())
    inspection_id = uuid4()
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO workflow.inspections (tenant_id, id, number, status, facility_id, "
                    "source_type, source_id, source_number, created_by, updated_by) "
                    "VALUES (:t, :id, :n, 'open', :f, :st, :si, :sn, :a, :a) RETURNING *"
                ),
                {
                    "t": source["tenant_id"],
                    "id": inspection_id,
                    "n": await docs.next_number(session, source["tenant_id"], DOC),
                    "f": lines[0]["facility_id"],
                    "st": source_type,
                    "si": source["id"],
                    "sn": source["number"],
                    "a": actor,
                },
            )
        )
        .mappings()
        .one()
    )
    for n, line in enumerate(lines, start=1):
        await session.execute(
            text(
                "INSERT INTO workflow.inspection_lines (tenant_id, inspection_id, line_no, stock_item_id, "
                "code, sku_id, facility_id, store_id, quantity) "
                "VALUES (:t, :i, :n, :item, :code, :sku, :f, :s, :q)"
            ),
            {
                "t": source["tenant_id"],
                "i": inspection_id,
                "n": n,
                "item": line["stock_item_id"],
                "code": line["code"],
                "sku": line["sku_id"],
                "f": line["facility_id"],
                "s": line["store_id"],
                "q": line["quantity"],
            },
        )
    await docs.status_changed(session, DOC, row, actor, previous=None)
    return inspection_id


# --- reading -----------------------------------------------------------------------------------------


async def _lines(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT l.*, coalesce(s.sku_code, '?') AS sku_code FROM workflow.inspection_lines l "
            "LEFT JOIN workflow.skus s ON s.tenant_id = l.tenant_id AND s.id = l.sku_id "
            "WHERE l.tenant_id = :t AND l.inspection_id = :i ORDER BY l.line_no"
        ),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    return list(result.mappings().all())


def _summary_fields(row: Row, facility_code: str | None, line_count: int, decided: int) -> dict[str, Any]:
    return {
        "id": row["id"],
        "number": row["number"],
        "status": row["status"],
        "facility_id": row["facility_id"],
        "facility_code": facility_code or "?",
        "source_type": row["source_type"],
        "source_id": row["source_id"],
        "source_number": row["source_number"],
        "line_count": line_count,
        "decided_count": decided,
        "last_error": docs.last_error(row),
        "version": row["version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "completed_at": row["completed_at"],
        "completed_by": row["completed_by"],
    }


async def _out(session: AsyncSession, row: Row) -> InspectionOut:
    lines = await _lines(session, row)
    facility = await Catalog(session, row["tenant_id"]).facility(row["facility_id"])
    decided = sum(1 for line in lines if line["passed_quantity"] is not None)
    return InspectionOut(
        **_summary_fields(row, facility.code, len(lines), decided),
        lines=[InspectionLineOut.model_validate(dict(line)) for line in lines],
    )


async def _visible(
    session: AsyncSession, principal: Principal, inspection_id: UUID, *, lock: bool = False
) -> Row:
    row = await docs.load(session, DOC, principal.tenant_id, inspection_id, lock=lock)
    facility = await Catalog(session, principal.tenant_id).facility(row["facility_id"])
    principal.require_facility(facility.path)
    return row


def _respond(response: Response, out: InspectionOut) -> InspectionOut:
    set_etag(response, out.version)
    return out


# --- endpoints ---------------------------------------------------------------------------------------


@router.get("/inspections", summary="QC inspections; status=open is the QC queue")
async def list_inspections(
    principal: Reader,
    session: Session,
    status: Status | None = None,
    facility_id: UUID | None = None,
    source_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=100, description="Inspection or source number")] = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[InspectionSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["x.tenant_id = :t", scope_sql(principal, "f.path", params)]
    for column, value in (("status", status), ("facility_id", facility_id), ("source_id", source_id)):
        if value is not None:
            where.append(f"x.{column} = :{column}")
            params[column] = value
    if q:
        where.append("(x.number ILIKE :q ESCAPE '\\' OR x.source_number ILIKE :q ESCAPE '\\')")
        params["q"] = like_pattern(q)
    body = (
        "FROM workflow.inspections x "
        "JOIN workflow.facilities f ON f.tenant_id = x.tenant_id AND f.id = x.facility_id "
        f"WHERE {' AND '.join(where)}"
    )
    total = (await session.execute(text(f"SELECT count(*) {body}"), params)).scalar_one()  # noqa: S608
    rows = (
        await session.execute(
            text(
                "SELECT x.*, f.code AS facility_code, "  # noqa: S608
                "(SELECT count(*) FROM workflow.inspection_lines l WHERE l.tenant_id = x.tenant_id "
                "AND l.inspection_id = x.id) AS line_count, "
                "(SELECT count(*) FROM workflow.inspection_lines l WHERE l.tenant_id = x.tenant_id "
                "AND l.inspection_id = x.id AND l.passed_quantity IS NOT NULL) AS decided_count "
                f"{body} ORDER BY x.created_at, x.number LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [
        InspectionSummary(**_summary_fields(r, r["facility_code"], r["line_count"], r["decided_count"]))
        for r in rows
    ]
    return Page[InspectionSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/inspections/{inspection_id}", summary="An inspection with its lines")
async def get_inspection(
    inspection_id: UUID, principal: Reader, session: Session, response: Response
) -> InspectionOut:
    return _respond(response, await _out(session, await _visible(session, principal, inspection_id)))


@router.put(
    "/inspections/{inspection_id}/decisions", summary="Record pass/fail quantities (some or all lines)"
)
async def record_decisions(
    inspection_id: UUID,
    body: Decisions,
    principal: Inspector,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> InspectionOut:
    row = await _visible(session, principal, inspection_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "open")
    lines = {line["line_no"]: line for line in await _lines(session, row)}
    catalog = Catalog(session, principal.tenant_id)
    for decision in body.lines:
        line = lines.get(decision.line_no)
        if line is None:
            raise ProblemError(
                "No such line", status=422, code="LINE_NOT_FOUND", extras={"line_no": decision.line_no}
            )
        quantity = Decimal(line["quantity"])
        if decision.passed_quantity + decision.failed_quantity != quantity:
            raise ProblemError(
                "Passed and failed quantities must add up to the line quantity",
                status=422,
                code="DECISION_TOTAL_MISMATCH",
                extras={"line_no": decision.line_no, "quantity": str(quantity)},
            )
        sku = await catalog.sku(line["sku_id"])
        check_precision(sku, decision.passed_quantity, "passed_quantity")
        check_precision(sku, decision.failed_quantity, "failed_quantity")
        await session.execute(
            text(
                "UPDATE workflow.inspection_lines SET passed_quantity = :p, failed_quantity = :f, "
                "reason_code = :r, notes = :n WHERE tenant_id = :t AND inspection_id = :i AND line_no = :l"
            ),
            {
                "p": decision.passed_quantity,
                "f": decision.failed_quantity,
                "r": decision.reason_code,
                "n": decision.notes,
                "t": principal.tenant_id,
                "i": inspection_id,
                "l": decision.line_no,
            },
        )
    row = await docs.update(session, DOC, row, principal.user_id, {"last_error": None})
    return _respond(response, await _out(session, row))


@router.post("/inspections/{inspection_id}/complete", status_code=202, summary="Complete: inventory posts QC")
async def complete_inspection(
    inspection_id: UUID, principal: Inspector, session: Session, response: Response, if_match: IfMatch = None
) -> InspectionOut:
    row = await _visible(session, principal, inspection_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "open")
    lines = await _lines(session, row)
    undecided = [line["line_no"] for line in lines if line["passed_quantity"] is None]
    if undecided:
        raise ProblemError(
            "Every line needs a decision first",
            status=422,
            code="UNDECIDED_LINES",
            extras={"line_nos": undecided[:50], "count": len(undecided)},
        )
    qc_lines: list[dict[str, Any]] = []
    for line in lines:
        position = {
            "stock_item_id": str(line["stock_item_id"]),
            "facility_id": str(line["facility_id"]),
            "store_id": str(line["store_id"]),
        }
        if Decimal(line["passed_quantity"]) > 0:
            qc_lines.append({**position, "quantity": str(line["passed_quantity"]), "decision": "pass"})
        if Decimal(line["failed_quantity"]) > 0:
            qc_lines.append(
                {
                    **position,
                    "quantity": str(line["failed_quantity"]),
                    "decision": "fail",
                    "reason_code": line["reason_code"],
                }
            )
    row = await docs.request_posting(
        session,
        principal,
        DOC,
        row,
        action="complete",
        transaction={"kind": "qc", "lines": qc_lines},
        status="posting",
    )
    return _respond(response, await _out(session, row))


@router.post("/inspections/{inspection_id}/cancel", summary="Cancel an open inspection (stock stays pending)")
async def cancel_inspection(
    inspection_id: UUID, principal: Inspector, session: Session, response: Response, if_match: IfMatch = None
) -> InspectionOut:
    row = await _visible(session, principal, inspection_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "open")
    row = await docs.update(session, DOC, row, principal.user_id, {"status": "cancelled"})
    return _respond(response, await _out(session, row))


# --- inventory's answers -----------------------------------------------------------------------------


async def on_posted(
    session: AsyncSession, row: Row, event_type: str, payload: dict[str, Any], actor: str
) -> None:
    # A QC transaction with both decisions answers twice (qc_passed, qc_failed); the first one settles it.
    if event_type not in ("inventory.qc_passed", "inventory.qc_failed") or row["status"] != "posting":
        return
    await docs.update(
        session,
        DOC,
        row,
        actor,
        {
            "status": "completed",
            "pending_key": None,
            "completed_at": datetime.fromisoformat(payload["occurred_at"]),
            "completed_by": actor,
        },
    )


async def on_rejected(session: AsyncSession, row: Row, problem: dict[str, Any], actor: str) -> None:
    if row["status"] == "posting":
        await docs.update(
            session, DOC, row, actor, {"status": "open", "pending_key": None, "last_error": problem}
        )
