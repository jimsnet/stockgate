"""Inbound receipts (P2-F01): draft → post → posted, posted by inventory as one ``receipt`` transaction.

Stock that needs QC arrives as ``pending``; when the receipt is posted, a QC inspection with one line per
pending stock item is opened automatically (``inspections.open_for``).
"""

from __future__ import annotations

from datetime import date, datetime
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
from . import inspections
from .common import (
    Body,
    Catalog,
    FacilityQuery,
    LimitQuery,
    LongText,
    LotCode,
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
    require_active,
    scope_sql,
)
from .documents import ProblemOut

router = APIRouter(tags=["receipts"])
DOC = "inbound_receipt"
Status = Literal["draft", "posting", "posted", "cancelled"]
UnitCount = Annotated[int, Field(ge=1, le=10000)]

# --- models ----------------------------------------------------------------------------------------


class GroupIn(Body):
    quantity: Quantity
    expiry_date: date | None = None


class ReceiptLineIn(Body):
    """Same meaning as an inventory receipt line; the position comes from the receipt header."""

    sku_id: UUID
    quantity: Quantity
    lot_code: LotCode | None = None
    expiry_date: date | None = None
    block_size: UnitCount | None = None
    groups: list[GroupIn] | None = Field(default=None, min_length=1, max_length=100)
    unit_expiry: list[date | None] | None = Field(default=None, min_length=1, max_length=10000)


class ReceiptIn(Body):
    facility_id: UUID
    store_id: UUID | None = None  # None = the tenant's default store
    source_ref: ShortText | None = None  # purchase order, delivery note…
    notes: LongText | None = None
    lines: list[ReceiptLineIn] = Field(default_factory=list, max_length=500)


class GroupOut(BaseModel):
    quantity: Qty
    expiry_date: date | None


class ReceiptLineOut(BaseModel):
    line_no: int
    sku_id: UUID
    sku_code: str
    quantity: Qty
    lot_code: str | None
    expiry_date: date | None
    block_size: int | None
    groups: list[GroupOut] | None
    unit_expiry: list[date | None] | None


class ReceivedPack(BaseModel):
    id: UUID
    code: str


class ReceivedItem(BaseModel):
    id: UUID
    kind: str
    code: str
    pack_id: UUID | None
    expiry_date: date | None


class ReceiptResult(BaseModel):
    """What inventory created (codes for labels)."""

    packs: list[ReceivedPack]
    stock_items: list[ReceivedItem]


class ReceiptSummary(BaseModel):
    id: UUID
    number: str
    status: Status
    facility_id: UUID
    facility_code: str
    store_id: UUID | None
    source_ref: str | None
    line_count: int
    last_error: ProblemOut | None
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    posted_at: datetime | None


class ReceiptOut(ReceiptSummary):
    notes: str | None
    lines: list[ReceiptLineOut]
    transaction_id: UUID | None
    result: ReceiptResult | None
    inspection_id: UUID | None


class Note(Body):
    """Optional body of a status action."""

    note: LongText | None = None


# --- validation --------------------------------------------------------------------------------------


async def _check_lines(catalog: Catalog, lines: list[ReceiptLineIn]) -> None:
    for n, line in enumerate(lines, start=1):
        sku = await catalog.sku(line.sku_id)
        check_precision(sku, line.quantity, f"lines[{n}].quantity")
        mode = sku.tracking_mode
        demand = mode == "serialized_item" and sku.serialize_on == "demand"
        applicable = {
            "lot_code": mode == "lot_quantity",
            "block_size": mode != "lot_quantity",
            "groups": mode == "expiry_group" or demand,
            "unit_expiry": mode == "serialized_item" and not demand,
        }
        for field, ok in applicable.items():
            if getattr(line, field) is not None and not ok:
                raise ProblemError(
                    f"lines[{n}].{field} does not apply to SKU {sku.sku_code} ({mode})",
                    status=422,
                    code="FIELD_NOT_APPLICABLE",
                    extras={"line": n, "field": field},
                )


async def _position(principal: Principal, catalog: Catalog, body: ReceiptIn) -> None:
    facility = await catalog.facility(body.facility_id)
    principal.require_facility(facility.path)
    if body.store_id is not None:
        await catalog.store(body.store_id)


# --- persistence -------------------------------------------------------------------------------------


async def _write_lines(
    session: AsyncSession, tenant_id: UUID, receipt_id: UUID, lines: list[ReceiptLineIn]
) -> None:
    await session.execute(
        text("DELETE FROM workflow.receipt_lines WHERE tenant_id = :t AND receipt_id = :r"),
        {"t": tenant_id, "r": receipt_id},
    )
    for n, line in enumerate(lines, start=1):
        await session.execute(
            text(
                "INSERT INTO workflow.receipt_lines (tenant_id, receipt_id, line_no, sku_id, quantity, "
                "lot_code, expiry_date, block_size, groups, unit_expiry) VALUES (:t, :r, :n, :sku, :q, :lot, "
                ":exp, :bs, CAST(:groups AS jsonb), CAST(:units AS jsonb))"
            ),
            {
                "t": tenant_id,
                "r": receipt_id,
                "n": n,
                "sku": line.sku_id,
                "q": line.quantity,
                "lot": line.lot_code,
                "exp": line.expiry_date,
                "bs": line.block_size,
                "groups": docs.jsonable([g.model_dump(mode="json") for g in line.groups])
                if line.groups
                else None,
                "units": docs.jsonable([d.isoformat() if d else None for d in line.unit_expiry])
                if line.unit_expiry
                else None,
            },
        )


async def _lines(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT l.*, coalesce(s.sku_code, '?') AS sku_code FROM workflow.receipt_lines l "
            "LEFT JOIN workflow.skus s ON s.tenant_id = l.tenant_id AND s.id = l.sku_id "
            "WHERE l.tenant_id = :t AND l.receipt_id = :r ORDER BY l.line_no"
        ),
        {"t": row["tenant_id"], "r": row["id"]},
    )
    return list(result.mappings().all())


async def _out(session: AsyncSession, row: Row) -> ReceiptOut:
    lines = await _lines(session, row)
    facility_code = (
        await session.execute(
            text("SELECT code FROM workflow.facilities WHERE tenant_id = :t AND id = :i"),
            {"t": row["tenant_id"], "i": row["facility_id"]},
        )
    ).scalar_one_or_none()
    inspection_id = (
        await session.execute(
            text(
                "SELECT id FROM workflow.inspections WHERE tenant_id = :t AND source_type = :s "
                "AND source_id = :i ORDER BY created_at DESC LIMIT 1"
            ),
            {"t": row["tenant_id"], "s": DOC, "i": row["id"]},
        )
    ).scalar_one_or_none()
    return ReceiptOut(
        **_summary_fields(row, facility_code, len(lines)),
        notes=row["notes"],
        lines=[ReceiptLineOut.model_validate(dict(line)) for line in lines],
        transaction_id=row["transaction_id"],
        result=ReceiptResult.model_validate(row["result"]) if row["result"] else None,
        inspection_id=inspection_id,
    )


def _summary_fields(row: Row, facility_code: str | None, line_count: int) -> dict[str, Any]:
    return {
        "id": row["id"],
        "number": row["number"],
        "status": row["status"],
        "facility_id": row["facility_id"],
        "facility_code": facility_code or "?",
        "store_id": row["store_id"],
        "source_ref": row["source_ref"],
        "line_count": line_count,
        "last_error": docs.last_error(row),
        "version": row["version"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "posted_at": row["posted_at"],
    }


async def visible(
    session: AsyncSession, principal: Principal, receipt_id: UUID, *, lock: bool = False
) -> Row:
    row = await docs.load(session, DOC, principal.tenant_id, receipt_id, lock=lock)
    facility = await Catalog(session, principal.tenant_id).facility(row["facility_id"])
    principal.require_facility(facility.path)
    return row


def _respond(response: Response, out: ReceiptOut) -> ReceiptOut:
    set_etag(response, out.version)
    return out


# --- endpoints ---------------------------------------------------------------------------------------


@router.post("/receipts", status_code=201, summary="Create a draft inbound receipt")
async def create_receipt(
    body: ReceiptIn, principal: Operator, session: Session, request: Request, response: Response
) -> ReceiptOut:
    catalog = Catalog(session, principal.tenant_id)
    await _position(principal, catalog, body)
    await _check_lines(catalog, body.lines)
    receipt_id = uuid4()
    number = await docs.next_number(session, principal.tenant_id, DOC)
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO workflow.receipts (tenant_id, id, number, status, facility_id, store_id, "
                    "source_ref, notes, created_by, updated_by) VALUES (:t, :id, :n, 'draft', :f, :s, :ref, "
                    ":notes, :a, :a) RETURNING *"
                ),
                {
                    "t": principal.tenant_id,
                    "id": receipt_id,
                    "n": number,
                    "f": body.facility_id,
                    "s": body.store_id,
                    "ref": body.source_ref,
                    "notes": body.notes,
                    "a": principal.user_id,
                },
            )
        )
        .mappings()
        .one()
    )
    await _write_lines(session, principal.tenant_id, receipt_id, body.lines)
    await docs.status_changed(session, DOC, row, principal.user_id, previous=None)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{receipt_id}"
    return _respond(response, await _out(session, row))


@router.get("/receipts", summary="Inbound receipts, newest first")
async def list_receipts(
    principal: Reader,
    session: Session,
    status: Status | None = None,
    facility_id: FacilityQuery = None,
    q: Annotated[str | None, Query(max_length=100, description="Number or source reference")] = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[ReceiptSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["r.tenant_id = :t", scope_sql(principal, "f.path", params)]
    if status is not None:
        where.append("r.status = :status")
        params["status"] = status
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if q:
        where.append("(r.number ILIKE :q ESCAPE '\\' OR r.source_ref ILIKE :q ESCAPE '\\')")
        params["q"] = like_pattern(q)
    body = (
        "FROM workflow.receipts r "
        "JOIN workflow.facilities f ON f.tenant_id = r.tenant_id AND f.id = r.facility_id "
        f"WHERE {' AND '.join(where)}"
    )
    total = (await session.execute(text(f"SELECT count(*) {body}"), params)).scalar_one()  # noqa: S608
    rows = (
        await session.execute(
            text(
                "SELECT r.*, f.code AS facility_code, (SELECT count(*) FROM workflow.receipt_lines l "  # noqa: S608
                "WHERE l.tenant_id = r.tenant_id AND l.receipt_id = r.id) AS line_count "
                f"{body} ORDER BY r.created_at DESC, r.number DESC LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [ReceiptSummary(**_summary_fields(r, r["facility_code"], r["line_count"])) for r in rows]
    return Page[ReceiptSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/receipts/{receipt_id}", summary="A receipt with its lines and what inventory created")
async def get_receipt(
    receipt_id: UUID, principal: Reader, session: Session, response: Response
) -> ReceiptOut:
    return _respond(response, await _out(session, await visible(session, principal, receipt_id)))


@router.put("/receipts/{receipt_id}", summary="Replace a draft receipt (header and lines)")
async def replace_receipt(
    receipt_id: UUID,
    body: ReceiptIn,
    principal: Operator,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> ReceiptOut:
    row = await visible(session, principal, receipt_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    catalog = Catalog(session, principal.tenant_id)
    await _position(principal, catalog, body)
    await _check_lines(catalog, body.lines)
    await _write_lines(session, principal.tenant_id, receipt_id, body.lines)
    row = await docs.update(
        session,
        DOC,
        row,
        principal.user_id,
        {
            "facility_id": body.facility_id,
            "store_id": body.store_id,
            "source_ref": body.source_ref,
            "notes": body.notes,
            "last_error": None,
        },
    )
    return _respond(response, await _out(session, row))


@router.post("/receipts/{receipt_id}/post", status_code=202, summary="Post: inventory receives the stock")
async def post_receipt(
    receipt_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> ReceiptOut:
    row = await visible(session, principal, receipt_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    lines = await _lines(session, row)
    if not lines:
        raise ProblemError("A receipt needs at least one line", status=422, code="NO_LINES")
    catalog = Catalog(session, principal.tenant_id)
    facility = await catalog.facility(row["facility_id"])
    require_active("facility", facility.status, "FACILITY_INACTIVE")
    for line in lines:
        sku = await catalog.sku(line["sku_id"])
        require_active("SKU", sku.status, "SKU_INACTIVE")
    transaction = {
        "kind": "receipt",
        "lines": [_inventory_line(row, line) for line in lines],
    }
    row = await docs.request_posting(
        session, principal, DOC, row, action="post", transaction=transaction, status="posting"
    )
    return _respond(response, await _out(session, row))


@router.post("/receipts/{receipt_id}/cancel", summary="Cancel a draft receipt")
async def cancel_receipt(
    receipt_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> ReceiptOut:
    row = await visible(session, principal, receipt_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    row = await docs.update(session, DOC, row, principal.user_id, {"status": "cancelled"})
    return _respond(response, await _out(session, row))


def _inventory_line(row: Row, line: Row) -> dict[str, Any]:
    out: dict[str, Any] = {
        "sku_id": str(line["sku_id"]),
        "facility_id": str(row["facility_id"]),
        "quantity": str(line["quantity"]),
    }
    if row["store_id"] is not None:
        out["store_id"] = str(row["store_id"])
    for field in ("lot_code", "block_size", "groups", "unit_expiry"):
        if line[field] is not None:
            out[field] = line[field]
    if line["expiry_date"] is not None:
        out["expiry_date"] = line["expiry_date"].isoformat()
    return out


# --- inventory's answers -----------------------------------------------------------------------------


async def on_posted(
    session: AsyncSession, row: Row, event_type: str, payload: dict[str, Any], actor: str
) -> None:
    if event_type != "inventory.stock_received" or row["status"] != "posting":
        return
    result = {
        "packs": [{"id": p["id"], "code": p["code"]} for p in payload.get("packs", [])],
        "stock_items": [
            {
                "id": i["id"],
                "kind": i["kind"],
                "code": i["code"],
                "pack_id": i["pack_id"],
                "expiry_date": i["expiry_date"],
            }
            for i in payload.get("stock_items", [])
        ],
    }
    row = await docs.update(
        session,
        DOC,
        row,
        actor,
        {
            "status": "posted",
            "pending_key": None,
            "transaction_id": payload["id"],
            "result": result,
            "posted_at": datetime.fromisoformat(payload["occurred_at"]),
        },
    )
    await inspections.open_for(session, row, DOC, payload.get("movements", []), actor)


async def on_rejected(session: AsyncSession, row: Row, problem: dict[str, Any], actor: str) -> None:
    if row["status"] == "posting":
        await docs.update(
            session, DOC, row, actor, {"status": "draft", "pending_key": None, "last_error": problem}
        )
