"""Quality inspections (P2-F02): the QC queue and its decisions.

An inspection is opened automatically for stock that arrives ``pending`` (a posted receipt, or a transfer
received with re-QC), one line per stock item and position. The inspector records how much of each line
passed and failed (partial decisions are fine: a sample of a lot can fail), by form, by scanning, or for
all remaining lines at once, then completes it; inventory posts one ``qc`` transaction for the whole
inspection.

Controls: with the tenant setting ``qc_by_other_user`` (default on) the person who posted the stock cannot
decide on it; a failure needs a reason from a fixed list (``other`` also needs notes); every decision is
kept (who, when, how) even when it is later changed; a bulk decision names how many lines it expects to
decide, so a stale screen cannot decide lines its user never saw.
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
from wms_common.errors import Conflict, Forbidden, ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.patching import IfMatch, check_version, set_etag

from . import documents as docs
from . import people, purchase_orders, tenant_settings
from .common import (
    Body,
    Catalog,
    FacilityQuery,
    Inspector,
    LimitQuery,
    LongText,
    NonNegative,
    OffsetQuery,
    Page,
    Qty,
    Quantity,
    Reader,
    Row,
    check_precision,
    facilities_sql,
    like_pattern,
    scope_sql,
)
from .documents import ProblemOut

router = APIRouter(tags=["quality"])
DOC = "quality_inspection"
Status = Literal["open", "posting", "completed", "cancelled"]
QcReason = Literal[
    "damaged", "expired", "wrong_item", "contaminated", "quantity_mismatch", "documentation", "other"
]
Via = Literal["form", "bulk", "scan"]
DETAIL_LINES = 500  # the detail shows the first lines; /lines pages through all of them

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
    decided_by: str | None
    decided_at: datetime | None


class InspectionSummary(BaseModel):
    id: UUID
    number: str
    status: Status
    facility_id: UUID
    facility_code: str
    source_type: str
    source_id: UUID
    source_number: str
    source_actor: str | None
    line_count: int
    decided_count: int
    last_error: ProblemOut | None
    version: int
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    completed_by: str | None


class InspectionOut(InspectionSummary):
    lines: list[InspectionLineOut]  # the first DETAIL_LINES; see /lines for the rest


class DecisionRecord(BaseModel):
    line_no: int
    passed_quantity: Qty
    failed_quantity: Qty
    reason_code: str | None
    notes: str | None
    via: Via
    decided_by: str
    decided_at: datetime


class _Reasoned(Body):
    reason_code: QcReason | None = None
    notes: LongText | None = None

    def check_reason(self, failed: bool) -> None:
        if failed and self.reason_code is None:
            raise ValueError("a failed quantity needs a reason_code")
        if self.reason_code == "other" and self.notes is None:
            raise ValueError("reason 'other' needs notes")


class Decision(_Reasoned):
    """How much of a line passed and failed; the two must add up to the line quantity."""

    line_no: int = Field(ge=1)
    passed_quantity: NonNegative
    failed_quantity: NonNegative

    @model_validator(mode="after")
    def _reason(self) -> Self:
        self.check_reason(self.failed_quantity > 0)
        return self


class Decisions(Body):
    lines: list[Decision] = Field(min_length=1, max_length=10000)


class DecideRemaining(_Reasoned):
    """Decide every undecided line in full. ``expected_count`` must match how many are undecided now."""

    decision: Literal["pass", "fail"]
    expected_count: int = Field(ge=1)

    @model_validator(mode="after")
    def _reason(self) -> Self:
        self.check_reason(self.decision == "fail")
        return self


class ScanDecision(_Reasoned):
    """A scanned code: a unit, lot or group code, or a pack code (every line of that pack)."""

    decision: Literal["pass", "fail"]
    quantity: Quantity | None = None  # fail only part of a line; the rest passes

    @model_validator(mode="after")
    def _reason(self) -> Self:
        self.check_reason(self.decision == "fail")
        if self.quantity is not None and self.decision != "fail":
            raise ValueError("quantity is only for a partial failure")
        return self


# --- opening -------------------------------------------------------------------------------------------


async def open_for(
    session: AsyncSession, source: Row, source_type: str, movements: Sequence[dict[str, Any]], actor: str
) -> UUID | None:
    """Open an inspection for what arrived pending (movements of an inventory transaction).

    ``actor`` posted the stock; with ``qc_by_other_user`` they may not decide on it.
    """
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
                    "source_type, source_id, source_number, source_actor, created_by, updated_by) "
                    "VALUES (:t, :id, :n, 'open', :f, :st, :si, :sn, :a, :a, :a) RETURNING *"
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

_LINES = (
    "SELECT l.*, coalesce(s.sku_code, '?') AS sku_code FROM workflow.inspection_lines l "
    "LEFT JOIN workflow.skus s ON s.tenant_id = l.tenant_id AND s.id = l.sku_id "
    "WHERE l.tenant_id = :t AND l.inspection_id = :i"
)


async def _lines(session: AsyncSession, row: Row, *, limit: int | None = None) -> list[Row]:
    statement = _LINES + " ORDER BY l.line_no" + (" LIMIT :l" if limit else "")
    params: dict[str, Any] = {"t": row["tenant_id"], "i": row["id"], "l": limit}
    return list((await session.execute(text(statement), params)).mappings().all())


async def _counts(session: AsyncSession, row: Row) -> tuple[int, int]:
    total, decided = (
        await session.execute(
            text(
                "SELECT count(*), count(passed_quantity) FROM workflow.inspection_lines "
                "WHERE tenant_id = :t AND inspection_id = :i"
            ),
            {"t": row["tenant_id"], "i": row["id"]},
        )
    ).one()
    return int(total), int(decided)


_SUMMARY = (
    "id", "number", "status", "facility_id", "source_type", "source_id", "source_number", "source_actor",
    "version", "created_at", "updated_at", "completed_at", "completed_by",
)  # fmt: skip


def _summary_fields(row: Row, facility_code: str | None, line_count: int, decided: int) -> dict[str, Any]:
    return {
        **{k: row[k] for k in _SUMMARY},
        "facility_code": facility_code or "?",
        "line_count": line_count,
        "decided_count": decided,
        "last_error": docs.last_error(row),
    }


async def _out(session: AsyncSession, row: Row) -> InspectionOut:
    facility = await Catalog(session, row["tenant_id"]).facility(row["facility_id"])
    total, decided = await _counts(session, row)
    return InspectionOut(
        **_summary_fields(row, facility.code, total, decided),
        lines=[
            InspectionLineOut.model_validate(dict(line))
            for line in await _lines(session, row, limit=DETAIL_LINES)
        ],
    )


async def visible(
    session: AsyncSession, principal: Principal, inspection_id: UUID, *, lock: bool = False
) -> Row:
    row = await docs.load(session, DOC, principal.tenant_id, inspection_id, lock=lock)
    facility = await Catalog(session, principal.tenant_id).facility(row["facility_id"])
    principal.require_facility(facility.path)
    return row


async def _require_decider(session: AsyncSession, principal: Principal, row: Row) -> None:
    if (
        row["source_actor"] == principal.user_id
        and (await tenant_settings.load(session, principal.tenant_id)).qc_by_other_user
    ):
        raise Forbidden(
            "Someone other than the person who posted this stock must decide on it", code="QC_BY_OTHER_USER"
        )


def _respond(response: Response, out: InspectionOut) -> InspectionOut:
    set_etag(response, out.version)
    return out


async def _decide(
    session: AsyncSession,
    row: Row,
    line: Row,
    passed: Decimal,
    failed: Decimal,
    reason: str | None,
    notes: str | None,
    via: Via,
    actor: str,
) -> None:
    params = {
        "p": passed,
        "f": failed,
        "r": reason if failed > 0 else None,
        "n": notes,
        "a": actor,
        "t": row["tenant_id"],
        "i": row["id"],
        "l": line["line_no"],
    }
    await session.execute(
        text(
            "UPDATE workflow.inspection_lines SET passed_quantity = :p, failed_quantity = :f, "
            "reason_code = :r, notes = :n, decided_by = :a, decided_at = now() "
            "WHERE tenant_id = :t AND inspection_id = :i AND line_no = :l"
        ),
        params,
    )
    await session.execute(
        text(
            "INSERT INTO workflow.inspection_decisions (tenant_id, id, inspection_id, line_no, "
            "passed_quantity, failed_quantity, reason_code, notes, via, decided_by) "
            "VALUES (:t, :id, :i, :l, :p, :f, :r, :n, :v, :a)"
        ),
        {**params, "id": uuid4(), "v": via},
    )


# --- endpoints ---------------------------------------------------------------------------------------


_LINE_COUNT = (
    "(SELECT count(*) FROM workflow.inspection_lines l "
    "WHERE l.tenant_id = x.tenant_id AND l.inspection_id = x.id)"
)
_DECIDED_COUNT = (
    "(SELECT count(*) FROM workflow.inspection_lines l WHERE l.tenant_id = x.tenant_id "
    "AND l.inspection_id = x.id AND l.passed_quantity IS NOT NULL)"
)
_COLUMNS = {
    "number": Col("x.number"),
    "status": Col("x.status", "exact"),
    "source": Col("x.source_number"),
    "facility": Col("f.code"),
    # lines decided so far
    "progress": Col(_DECIDED_COUNT, "number"),
    "created": Col("x.created_at", "date"),
}


@router.get("/inspections", summary="QC inspections; status=open is the QC queue")
async def list_inspections(
    principal: Reader,
    session: Session,
    status: Status | None = None,
    facility_id: FacilityQuery = None,
    source_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=100, description="Inspection or source number")] = None,
    code: Annotated[
        str | None, Query(max_length=100, description="Stock code on a line (a pack code finds its units)")
    ] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[InspectionSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["x.tenant_id = :t", scope_sql(principal, "f.path", params)]
    where += filters_sql(_COLUMNS, filters, params)
    for column, value in (("status", status), ("source_id", source_id)):
        if value is not None:
            where.append(f"x.{column} = :{column}")
            params[column] = value
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if q:
        where.append("(x.number ILIKE :q ESCAPE '\\' OR x.source_number ILIKE :q ESCAPE '\\')")
        params["q"] = like_pattern(q)
    if code:
        where.append(
            "EXISTS (SELECT 1 FROM workflow.inspection_lines l WHERE l.tenant_id = x.tenant_id "
            "AND l.inspection_id = x.id AND l.code ILIKE :code ESCAPE '\\')"
        )
        params["code"] = like_pattern(code)
    body = (
        "FROM workflow.inspections x "
        "JOIN workflow.facilities f ON f.tenant_id = x.tenant_id AND f.id = x.facility_id "
        f"WHERE {' AND '.join(where)}"
    )
    total = (await session.execute(text(f"SELECT count(*) {body}"), params)).scalar_one()  # noqa: S608
    rows = (
        await session.execute(
            text(
                f"SELECT x.*, f.code AS facility_code, {_LINE_COUNT} AS line_count, "  # noqa: S608
                f"{_DECIDED_COUNT} AS decided_count "
                f"{body} ORDER BY {order_sql(_COLUMNS, sort, 'x.created_at, x.number')} LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [
        InspectionSummary(**_summary_fields(r, r["facility_code"], r["line_count"], r["decided_count"]))
        for r in rows
    ]
    return Page[InspectionSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/inspections/{inspection_id}", summary="An inspection with its first lines")
async def get_inspection(
    inspection_id: UUID, principal: Reader, session: Session, response: Response
) -> InspectionOut:
    return _respond(response, await _out(session, await visible(session, principal, inspection_id)))


_LINE_COLUMNS = {
    "line": Col("l.line_no", "number"),
    "code": Col("l.code"),
    "sku": Col("s.sku_code"),
    "quantity": Col("l.quantity", "number"),
    "passed": Col("l.passed_quantity", "number"),
    "failed": Col("l.failed_quantity", "number"),
    "result": Col(
        "CASE WHEN l.passed_quantity IS NULL THEN 'pending' WHEN l.failed_quantity = 0 THEN 'passed' "
        "WHEN l.passed_quantity = 0 THEN 'failed' ELSE 'partial' END",
        "exact",
    ),
}


@router.get("/inspections/{inspection_id}/lines", summary="Page through an inspection's lines")
async def list_lines(
    inspection_id: UUID,
    principal: Reader,
    session: Session,
    decided: Annotated[bool | None, Query(description="true = decided only, false = still to decide")] = None,
    q: Annotated[str | None, Query(max_length=100, description="Stock code")] = None,
    stock_item_id: Annotated[
        list[UUID] | None, Query(max_length=200, description="Only the lines of these stock items")
    ] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> Page[InspectionLineOut]:
    row = await visible(session, principal, inspection_id)
    params: dict[str, Any] = {"t": row["tenant_id"], "i": row["id"]}
    where = "".join(f" AND {c}" for c in filters_sql(_LINE_COLUMNS, filters, params))
    if decided is not None:
        where += " AND l.passed_quantity IS " + ("NOT NULL" if decided else "NULL")
    if q:
        where += " AND l.code ILIKE :q ESCAPE '\\'"
        params["q"] = like_pattern(q)
    if stock_item_id:
        where += " AND l.stock_item_id = ANY(CAST(:items AS uuid[]))"
        params["items"] = [str(i) for i in stock_item_id]
    total = (
        await session.execute(
            text(
                f"SELECT count(*) FROM ({_LINES}{where}) q"  # noqa: S608
            ),
            params,
        )
    ).scalar_one()
    rows = await session.execute(
        text(
            f"{_LINES}{where} "  # noqa: S608
            f"ORDER BY {order_sql(_LINE_COLUMNS, sort, 'l.line_no')} LIMIT :_l OFFSET :_o"
        ),
        {**params, "_l": limit, "_o": offset},
    )
    items = [InspectionLineOut.model_validate(dict(r)) for r in rows.mappings()]
    return Page[InspectionLineOut](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/inspections/{inspection_id}/decisions", summary="Every decision recorded, oldest first (audit)")
async def list_decisions(inspection_id: UUID, principal: Reader, session: Session) -> list[DecisionRecord]:
    row = await visible(session, principal, inspection_id)
    rows = await session.execute(
        text(
            "SELECT * FROM workflow.inspection_decisions WHERE tenant_id = :t AND inspection_id = :i "
            "ORDER BY decided_at, line_no"
        ),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    return [DecisionRecord.model_validate(dict(r)) for r in rows.mappings()]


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
    row = await visible(session, principal, inspection_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "open")
    await _require_decider(session, principal, row)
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
        await _decide(
            session,
            row,
            line,
            decision.passed_quantity,
            decision.failed_quantity,
            decision.reason_code,
            decision.notes,
            "form",
            principal.user_id,
        )
    await people.remember(session, principal)
    row = await docs.update(session, DOC, row, principal.user_id, {"last_error": None})
    return _respond(response, await _out(session, row))


@router.post("/inspections/{inspection_id}/decide-remaining", summary="Pass (or fail) every undecided line")
async def decide_remaining(
    inspection_id: UUID,
    body: DecideRemaining,
    principal: Inspector,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> InspectionOut:
    row = await visible(session, principal, inspection_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "open")
    await _require_decider(session, principal, row)
    undecided = [line for line in await _lines(session, row) if line["passed_quantity"] is None]
    if len(undecided) != body.expected_count:
        raise Conflict(
            "The number of lines still to decide has changed; reload and check them",
            code="UNDECIDED_COUNT_CHANGED",
            extras={"undecided": len(undecided), "expected": body.expected_count},
        )
    for line in undecided:
        quantity = Decimal(line["quantity"])
        passed, failed = (quantity, Decimal(0)) if body.decision == "pass" else (Decimal(0), quantity)
        await _decide(
            session, row, line, passed, failed, body.reason_code, body.notes, "bulk", principal.user_id
        )
    await people.remember(session, principal)
    row = await docs.update(session, DOC, row, principal.user_id, {"last_error": None})
    return _respond(response, await _out(session, row))


@router.post("/inspections/{inspection_id}/complete", status_code=202, summary="Complete: inventory posts QC")
async def complete_inspection(
    inspection_id: UUID, principal: Inspector, session: Session, response: Response, if_match: IfMatch = None
) -> InspectionOut:
    row = await visible(session, principal, inspection_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "open")
    await _require_decider(session, principal, row)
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
    row = await visible(session, principal, inspection_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "open")
    row = await docs.update(session, DOC, row, principal.user_id, {"status": "cancelled"})
    return _respond(response, await _out(session, row))


# --- scanning --------------------------------------------------------------------------------------------


async def scan_decide(
    session: AsyncSession, principal: Principal, code: str, body: ScanDecision, inspection_id: UUID | None
) -> tuple[Row, list[int]]:
    """Decide the open-inspection lines a scanned code stands for; returns the inspection and line numbers.

    A unit, lot or group code matches its own line; a pack code matches every line of the pack. Without an
    ``inspection_id`` the oldest open inspection in the caller's scope that holds the code is used.
    """
    escaped = code.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    params: dict[str, Any] = {"t": principal.tenant_id, "c": code, "p": escaped + "-%"}
    scope = scope_sql(principal, "f.path", params)
    where = "x.tenant_id = :t AND x.status = 'open' AND (l.code = :c OR l.code LIKE :p ESCAPE '\\')"
    if inspection_id is not None:
        where += " AND x.id = :i"
        params["i"] = inspection_id
    found = (
        await session.execute(
            text(
                "SELECT x.id FROM workflow.inspections x "  # noqa: S608
                "JOIN workflow.inspection_lines l ON l.tenant_id = x.tenant_id AND l.inspection_id = x.id "
                "JOIN workflow.facilities f ON f.tenant_id = x.tenant_id AND f.id = x.facility_id "
                f"WHERE {where} AND {scope} ORDER BY x.created_at LIMIT 1"
            ),
            params,
        )
    ).scalar_one_or_none()
    if found is None:
        raise ProblemError(
            "This code is not waiting for QC", status=404, code="NOT_IN_QC", extras={"code": code}
        )
    row = await docs.load(session, DOC, principal.tenant_id, found, lock=True)
    await _require_decider(session, principal, row)
    lines = [
        line
        for line in await _lines(session, row)
        if line["code"] == code or line["code"].startswith(code + "-")
    ]
    if body.quantity is not None and len(lines) != 1:
        raise ProblemError(
            "A partial failure needs the code of one stock item", status=422, code="SCAN_TOO_BROAD"
        )
    catalog = Catalog(session, principal.tenant_id)
    for line in lines:
        quantity = Decimal(line["quantity"])
        if body.decision == "pass":
            passed, failed = quantity, Decimal(0)
        else:
            failed = body.quantity if body.quantity is not None else quantity
            if failed > quantity:
                raise ProblemError(
                    "More than the line holds", status=422, code="QUANTITY_TOO_LARGE",
                    extras={"quantity": str(quantity)},
                )  # fmt: skip
            check_precision(await catalog.sku(line["sku_id"]), failed, "quantity")
            passed = quantity - failed
        await _decide(
            session, row, line, passed, failed, body.reason_code, body.notes, "scan", principal.user_id
        )
    await people.remember(session, principal)
    row = await docs.update(session, DOC, row, principal.user_id, {"last_error": None})
    return row, [line["line_no"] for line in lines]


# --- inventory's answers -----------------------------------------------------------------------------


async def on_posted(
    session: AsyncSession, row: Row, event_type: str, payload: dict[str, Any], actor: str
) -> None:
    # A QC transaction with both decisions answers twice (qc_passed, qc_failed); the first one settles it.
    if event_type not in ("inventory.qc_passed", "inventory.qc_failed") or row["status"] != "posting":
        return
    row = await docs.update(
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
    await purchase_orders.on_inspection_completed(session, row, actor)


async def on_rejected(session: AsyncSession, row: Row, problem: dict[str, Any], actor: str) -> None:
    if row["status"] == "posting":
        await docs.update(
            session, DOC, row, actor, {"status": "open", "pending_key": None, "last_error": problem}
        )
