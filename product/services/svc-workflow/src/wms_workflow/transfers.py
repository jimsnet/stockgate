"""Transfers (P2-F04): move stock to another store and/or facility along a transfer route.

draft → (approve, when the route asks for it) approved → (ship) shipping → in_transit → (receive)
receiving → received. Shipping takes the stock out of the source position (inventory keeps it in transit);
receiving puts it into the destination, back into QC when the route says so (an inspection opens). The kind
follows from what changes: relocation (facility), custody (store) or both. Taking stock out of a store
that is not allocatable (archive, quarantine…) needs a reason and a supervisor. Nobody approves their own
transfer unless the tenant allows it.

Scanning: at the source, scanned stock items are added to a draft; at the destination, scanning confirms
what physically arrived, and receiving may take only the confirmed stock (the rest stays in transit).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import Conflict, Forbidden, ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.patching import IfMatch, check_version, set_etag

from . import documents as docs
from . import inspections, notify, tenant_settings
from .common import (
    ADMIN_ROLES,
    APPROVE_ROLES,
    Approver,
    Body,
    Catalog,
    FacilityQuery,
    LimitQuery,
    OffsetQuery,
    Operator,
    Page,
    Qty,
    Quantity,
    Reader,
    Row,
    ShortText,
    StockCode,
    check_precision,
    facilities_sql,
    like_pattern,
    require_active,
    scope_sql,
)
from .documents import ProblemOut
from .transfer_routes import End, match

router = APIRouter(tags=["transfers"])
DOC = "transfer"
Status = Literal["draft", "approved", "shipping", "in_transit", "receiving", "received", "cancelled"]
Kind = Literal["relocation", "custody", "relocation_custody"]
QcStatus = Literal["pending", "passed", "failed"]

# --- models ----------------------------------------------------------------------------------------


class TransferLineIn(Body):
    """A quantity of a SKU (FEFO from free stock at the source), or of one chosen stock item."""

    sku_id: UUID
    stock_item_id: UUID | None = None
    code: StockCode | None = None  # the chosen stock item's code, for display
    qc_status: QcStatus = "passed"
    quantity: Quantity


class TransferIn(Body):
    from_facility_id: UUID
    from_store_id: UUID
    to_facility_id: UUID
    to_store_id: UUID
    reason: ShortText | None = None
    lines: list[TransferLineIn] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def _moves(self) -> TransferIn:
        if self.from_facility_id == self.to_facility_id and self.from_store_id == self.to_store_id:
            raise ValueError("a transfer must change the facility, the store, or both")
        return self


class ReceiveIn(Body):
    only_confirmed: bool = False  # receive only what was confirmed by scanning; the rest stays in transit


class TransferLineOut(BaseModel):
    line_no: int
    sku_id: UUID
    sku_code: str
    stock_item_id: UUID | None
    code: str | None
    qc_status: QcStatus
    quantity: Qty


class TransitOut(BaseModel):
    id: UUID
    stock_item_id: UUID
    code: str
    sku_id: UUID
    qc_status: QcStatus
    quantity: Qty
    status: Literal["in_transit", "received"]
    expiry_date: date | None
    confirmed_by: str | None
    confirmed_at: datetime | None


class TransferSummary(BaseModel):
    id: UUID
    number: str
    status: Status
    kind: Kind
    route_id: UUID
    route_code: str
    from_facility_id: UUID
    from_store_id: UUID
    to_facility_id: UUID
    to_store_id: UUID
    reason: str | None
    re_qc: bool
    requires_approval_role: str | None
    last_error: ProblemOut | None
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    approved_by: str | None
    approved_at: datetime | None
    shipped_at: datetime | None
    received_at: datetime | None


class TransferOut(TransferSummary):
    lines: list[TransferLineOut]
    transit: list[TransitOut]
    inspection_id: UUID | None


# --- helpers -------------------------------------------------------------------------------------------


def _kind(body: TransferIn) -> Kind:
    if body.from_facility_id == body.to_facility_id:
        return "custody"
    return "relocation" if body.from_store_id == body.to_store_id else "relocation_custody"


async def _check(session: AsyncSession, principal: Principal, body: TransferIn) -> dict[str, Any]:
    """Validate a draft and pick its route; returns the derived columns."""
    catalog = Catalog(session, principal.tenant_id)
    src = End(await catalog.facility(body.from_facility_id), await catalog.store(body.from_store_id))
    dst = End(await catalog.facility(body.to_facility_id), await catalog.store(body.to_store_id))
    principal.require_facility(src.facility.path)
    require_active("facility", dst.facility.status, "FACILITY_INACTIVE")
    require_active("store", dst.store.status, "STORE_INACTIVE")
    if not src.store.allocatable:
        if body.reason is None:
            raise ProblemError(
                "Moving stock out of a non-allocatable store needs a reason",
                status=422,
                code="REASON_REQUIRED",
            )
        if not principal.has_any_role(*APPROVE_ROLES):
            raise Forbidden(
                "Only a supervisor can move stock out of a non-allocatable store", code="ROLE_NOT_ALLOWED"
            )
    for n, line in enumerate(body.lines, start=1):
        check_precision(await catalog.sku(line.sku_id), line.quantity, f"lines[{n}].quantity")
    found = await match(session, principal.tenant_id, principal.user_id, src, dst)
    return {
        "kind": _kind(body),
        "route_id": found.route["id"],
        "re_qc": found.route["re_qc"],
        "requires_approval_role": found.route["requires_approval_role"],
    }


async def _write_lines(
    session: AsyncSession, tenant_id: UUID, transfer_id: UUID, lines: list[TransferLineIn]
) -> None:
    await session.execute(
        text("DELETE FROM workflow.transfer_lines WHERE tenant_id = :t AND transfer_id = :i"),
        {"t": tenant_id, "i": transfer_id},
    )
    for n, line in enumerate(lines, start=1):
        await session.execute(
            text(
                "INSERT INTO workflow.transfer_lines (tenant_id, transfer_id, line_no, sku_id, "
                "stock_item_id, code, qc_status, quantity) VALUES (:t, :i, :n, :sku, :item, :code, :qc, :q)"
            ),
            {
                "t": tenant_id,
                "code": line.code if line.stock_item_id is not None else None,
                "i": transfer_id,
                "n": n,
                "sku": line.sku_id,
                "item": line.stock_item_id,
                "qc": line.qc_status,
                "q": line.quantity,
            },
        )


async def _lines(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT l.*, coalesce(s.sku_code, '?') AS sku_code FROM workflow.transfer_lines l "
            "LEFT JOIN workflow.skus s ON s.tenant_id = l.tenant_id AND s.id = l.sku_id "
            "WHERE l.tenant_id = :t AND l.transfer_id = :i ORDER BY l.line_no"
        ),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    return list(result.mappings().all())


async def _transit(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT * FROM workflow.transfer_transit WHERE tenant_id = :t AND transfer_id = :i "
            "ORDER BY sku_id, expiry_date NULLS LAST, code"
        ),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    return list(result.mappings().all())


_SUMMARY = (
    "id", "number", "status", "kind", "route_id", "from_facility_id", "from_store_id", "to_facility_id",
    "to_store_id", "reason", "re_qc", "requires_approval_role", "version", "created_by", "created_at",
    "updated_at", "approved_by", "approved_at", "shipped_at", "received_at",
)  # fmt: skip


def _summary_fields(row: Row, route_code: str | None) -> dict[str, Any]:
    return {
        **{k: row[k] for k in _SUMMARY},
        "route_code": route_code or "?",
        "last_error": docs.last_error(row),
    }


async def _out(session: AsyncSession, row: Row) -> TransferOut:
    route_code = (
        await session.execute(
            text("SELECT code FROM workflow.transfer_routes WHERE tenant_id = :t AND id = :i"),
            {"t": row["tenant_id"], "i": row["route_id"]},
        )
    ).scalar_one_or_none()
    inspection_id = (
        await session.execute(
            text(
                "SELECT id FROM workflow.inspections WHERE tenant_id = :t AND source_id = :i "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"t": row["tenant_id"], "i": row["id"]},
        )
    ).scalar_one_or_none()
    return TransferOut(
        **_summary_fields(row, route_code),
        lines=[TransferLineOut.model_validate(dict(line)) for line in await _lines(session, row)],
        transit=[TransitOut.model_validate(dict(t)) for t in await _transit(session, row)],
        inspection_id=inspection_id,
    )


async def visible(
    session: AsyncSession, principal: Principal, transfer_id: UUID, *, lock: bool = False
) -> Row:
    """Either end in the caller's scope makes a transfer visible."""
    row = await docs.load(session, DOC, principal.tenant_id, transfer_id, lock=lock)
    catalog = Catalog(session, principal.tenant_id)
    source = await catalog.facility(row["from_facility_id"])
    if not principal.can_access_facility(source.path):
        principal.require_facility((await catalog.facility(row["to_facility_id"])).path)
    return row


async def _require_end(session: AsyncSession, principal: Principal, facility_id: UUID) -> None:
    principal.require_facility((await Catalog(session, principal.tenant_id).facility(facility_id)).path)


def _respond(response: Response, out: TransferOut) -> TransferOut:
    set_etag(response, out.version)
    return out


# --- endpoints ---------------------------------------------------------------------------------------


@router.post("/transfers", status_code=201, summary="Create a draft transfer (the route is chosen here)")
async def create_transfer(
    body: TransferIn, principal: Operator, session: Session, request: Request, response: Response
) -> TransferOut:
    derived = await _check(session, principal, body)
    transfer_id = uuid4()
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO workflow.transfers (tenant_id, id, number, status, kind, route_id, "
                    "from_facility_id, from_store_id, to_facility_id, to_store_id, reason, re_qc, "
                    "requires_approval_role, created_by, updated_by) VALUES (:t, :id, :n, 'draft', :kind, "
                    ":route, :ff, :fs, :tf, :ts, :reason, :re_qc, :role, :a, :a) RETURNING *"
                ),
                {
                    "t": principal.tenant_id,
                    "id": transfer_id,
                    "n": await docs.next_number(session, principal.tenant_id, DOC),
                    "kind": derived["kind"],
                    "route": derived["route_id"],
                    "ff": body.from_facility_id,
                    "fs": body.from_store_id,
                    "tf": body.to_facility_id,
                    "ts": body.to_store_id,
                    "reason": body.reason,
                    "re_qc": derived["re_qc"],
                    "role": derived["requires_approval_role"],
                    "a": principal.user_id,
                },
            )
        )
        .mappings()
        .one()
    )
    await _write_lines(session, principal.tenant_id, transfer_id, body.lines)
    await docs.status_changed(session, DOC, row, principal.user_id, previous=None)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{transfer_id}"
    return _respond(response, await _out(session, row))


_COLUMNS = {
    "number": Col("x.number"),
    "status": Col("x.status", "exact"),
    "kind": Col("x.kind", "exact"),
    "from": Col("concat_ws(' / ', ff.code, fs.code)"),
    "to": Col("concat_ws(' / ', tf.code, ts.code)"),
    "route": Col("r.code"),
    "created": Col("x.created_at", "date"),
}


@router.get("/transfers", summary="Transfers, newest first (either end in your scope)")
async def list_transfers(
    principal: Reader,
    session: Session,
    status: Status | None = None,
    awaiting_approval: Annotated[
        bool, Query(description="Only drafts whose route needs an approval before shipping")
    ] = False,
    facility_id: FacilityQuery = None,
    q: Annotated[str | None, Query(max_length=100, description="Transfer number")] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[TransferSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    source = scope_sql(principal, "ff.path", params, "_src")
    destination = scope_sql(principal, "tf.path", params, "_dst")
    where = ["x.tenant_id = :t", f"({source} OR {destination})"]
    where += filters_sql(_COLUMNS, filters, params)
    if status is not None:
        where.append("x.status = :status")
        params["status"] = status
    if awaiting_approval:
        where.append("x.status = 'draft' AND x.requires_approval_role IS NOT NULL")
    if facility_id:
        source_in = facilities_sql("ff.path", params, facility_id)
        where.append(f"({source_in} OR {facilities_sql('tf.path', params, facility_id)})")
    if q:
        where.append("x.number ILIKE :q ESCAPE '\\'")
        params["q"] = like_pattern(q)
    body = (
        "FROM workflow.transfers x "
        "JOIN workflow.facilities ff ON ff.tenant_id = x.tenant_id AND ff.id = x.from_facility_id "
        "JOIN workflow.facilities tf ON tf.tenant_id = x.tenant_id AND tf.id = x.to_facility_id "
        "LEFT JOIN workflow.stores fs ON fs.tenant_id = x.tenant_id AND fs.id = x.from_store_id "
        "LEFT JOIN workflow.stores ts ON ts.tenant_id = x.tenant_id AND ts.id = x.to_store_id "
        "LEFT JOIN workflow.transfer_routes r ON r.tenant_id = x.tenant_id AND r.id = x.route_id "
        f"WHERE {' AND '.join(where)}"
    )
    total = (await session.execute(text(f"SELECT count(*) {body}"), params)).scalar_one()  # noqa: S608
    rows = (
        await session.execute(
            text(
                f"SELECT x.*, r.code AS route_code {body} "  # noqa: S608
                f"ORDER BY {order_sql(_COLUMNS, sort, 'x.created_at DESC, x.number DESC')} "
                "LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [TransferSummary(**_summary_fields(r, r["route_code"])) for r in rows]
    return Page[TransferSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/transfers/{transfer_id}", summary="A transfer with its lines and what is in transit")
async def get_transfer(
    transfer_id: UUID, principal: Reader, session: Session, response: Response
) -> TransferOut:
    return _respond(response, await _out(session, await visible(session, principal, transfer_id)))


@router.put("/transfers/{transfer_id}", summary="Replace a draft transfer (the route is chosen again)")
async def replace_transfer(
    transfer_id: UUID,
    body: TransferIn,
    principal: Operator,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> TransferOut:
    row = await visible(session, principal, transfer_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    derived = await _check(session, principal, body)
    await _write_lines(session, principal.tenant_id, transfer_id, body.lines)
    needed_before = row["requires_approval_role"]
    row = await docs.update(
        session,
        DOC,
        row,
        principal.user_id,
        {
            **derived,
            "from_facility_id": body.from_facility_id,
            "from_store_id": body.from_store_id,
            "to_facility_id": body.to_facility_id,
            "to_store_id": body.to_store_id,
            "reason": body.reason,
            "last_error": None,
        },
    )
    if row["requires_approval_role"] and not needed_before:
        await notify.approval_needed(session, DOC, row, principal.user_id)
    return _respond(response, await _out(session, row))


@router.post("/transfers/{transfer_id}/approve", summary="Approve a transfer whose route requires it")
async def approve_transfer(
    transfer_id: UUID, principal: Approver, session: Session, response: Response, if_match: IfMatch = None
) -> TransferOut:
    row = await visible(session, principal, transfer_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft")
    role = row["requires_approval_role"]
    if role is None:
        raise Conflict("This transfer's route needs no approval", code="APPROVAL_NOT_REQUIRED")
    if role == "tenant_admin" and not principal.has_any_role(*ADMIN_ROLES):
        raise Forbidden("This route needs a tenant admin's approval", code="ROLE_NOT_ALLOWED")
    await tenant_settings.require_not_own(session, principal, row, "transfer")
    values = {"status": "approved", "approved_by": principal.user_id, "approved_at": datetime.now(UTC)}
    row = await docs.update(session, DOC, row, principal.user_id, values)
    return _respond(response, await _out(session, row))


@router.post("/transfers/{transfer_id}/ship", status_code=202, summary="Ship: inventory takes the stock out")
async def ship_transfer(
    transfer_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> TransferOut:
    row = await visible(session, principal, transfer_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft", "approved")
    if row["status"] == "draft" and row["requires_approval_role"] is not None:
        raise Conflict(
            "This transfer must be approved first",
            code="APPROVAL_REQUIRED",
            extras={"role": row["requires_approval_role"]},
        )
    await _require_end(session, principal, row["from_facility_id"])
    lines = await _lines(session, row)
    if not lines:
        raise ProblemError("A transfer needs at least one line", status=422, code="NO_LINES")
    position = {
        "facility_id": str(row["from_facility_id"]),
        "store_id": str(row["from_store_id"]),
        "to_facility_id": str(row["to_facility_id"]),
        "to_store_id": str(row["to_store_id"]),
    }
    out_lines = [
        {
            **position,
            **(
                {"stock_item_id": str(line["stock_item_id"])}
                if line["stock_item_id"] is not None
                else {"sku_id": str(line["sku_id"])}
            ),
            "qc_status": line["qc_status"],
            "quantity": str(line["quantity"]),
        }
        for line in lines
    ]
    transaction: dict[str, Any] = {"kind": "transfer_out", "lines": out_lines}
    if row["reason"]:
        transaction["reason"] = row["reason"]
    row = await docs.request_posting(
        session, principal, DOC, row, action="ship", transaction=transaction, status="shipping"
    )
    return _respond(response, await _out(session, row))


@router.post(
    "/transfers/{transfer_id}/receive", status_code=202, summary="Receive: stock enters the destination"
)
async def receive_transfer(
    transfer_id: UUID,
    principal: Operator,
    session: Session,
    response: Response,
    body: ReceiveIn | None = None,
    if_match: IfMatch = None,
) -> TransferOut:
    row = await visible(session, principal, transfer_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "in_transit")
    await _require_end(session, principal, row["to_facility_id"])
    only_confirmed = body is not None and body.only_confirmed
    lines = [
        {"transit_id": str(t["id"]), "re_qc": row["re_qc"]}
        for t in await _transit(session, row)
        if t["status"] == "in_transit" and (t["confirmed_at"] is not None or not only_confirmed)
    ]
    if not lines:
        raise Conflict("No arrived stock has been confirmed by scanning yet", code="NOTHING_CONFIRMED")
    row = await docs.request_posting(
        session,
        principal,
        DOC,
        row,
        action="receive",
        transaction={"kind": "transfer_in", "lines": lines},
        status="receiving",
    )
    return _respond(response, await _out(session, row))


@router.post("/transfers/{transfer_id}/cancel", summary="Cancel a transfer that has not shipped")
async def cancel_transfer(
    transfer_id: UUID, principal: Operator, session: Session, response: Response, if_match: IfMatch = None
) -> TransferOut:
    row = await visible(session, principal, transfer_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "draft", "approved")
    row = await docs.update(session, DOC, row, principal.user_id, {"status": "cancelled"})
    return _respond(response, await _out(session, row))


# --- scanning --------------------------------------------------------------------------------------------


def code_match(column: str, code: str, params: dict[str, Any]) -> str:
    """SQL matching a scanned code: the stock item itself, or every item of a pack (``<pack>-…``)."""
    params["_code"] = code
    params["_code_prefix"] = code.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "-%"
    return f"({column} = :_code OR {column} LIKE :_code_prefix ESCAPE '\\')"


async def scan_add(
    session: AsyncSession,
    principal: Principal,
    transfer_id: UUID,
    *,
    code: str,
    stock_item_id: UUID,
    sku_id: UUID,
    quantity: Quantity,
    qc_status: QcStatus,
) -> Row:
    """Add a scanned stock item to a draft (the same item again adds to its line)."""
    row = await visible(session, principal, transfer_id, lock=True)
    docs.require_status(row, "draft")
    await _require_end(session, principal, row["from_facility_id"])
    check_precision(await Catalog(session, principal.tenant_id).sku(sku_id), quantity)
    lines = await _lines(session, row)
    same = next((line for line in lines if line["stock_item_id"] == stock_item_id), None)
    if same is not None:
        await session.execute(
            text(
                "UPDATE workflow.transfer_lines SET quantity = quantity + :q "
                "WHERE tenant_id = :t AND transfer_id = :i AND line_no = :n"
            ),
            {"q": quantity, "t": row["tenant_id"], "i": row["id"], "n": same["line_no"]},
        )
    else:
        if len(lines) >= 500:
            raise ProblemError("A transfer holds at most 500 lines", status=422, code="TOO_MANY_LINES")
        await session.execute(
            text(
                "INSERT INTO workflow.transfer_lines (tenant_id, transfer_id, line_no, sku_id, "
                "stock_item_id, code, qc_status, quantity) VALUES (:t, :i, :n, :sku, :item, :code, :qc, :q)"
            ),
            {
                "t": row["tenant_id"],
                "i": row["id"],
                "n": max((line["line_no"] for line in lines), default=0) + 1,
                "sku": sku_id,
                "item": stock_item_id,
                "code": code,
                "qc": qc_status,
                "q": quantity,
            },
        )
    return await docs.update(session, DOC, row, principal.user_id, {"last_error": None})


async def scan_confirm(
    session: AsyncSession, principal: Principal, transfer_id: UUID, code: str
) -> tuple[Row, int]:
    """Confirm that scanned in-transit stock physically arrived; returns how many items the code covers."""
    row = await visible(session, principal, transfer_id, lock=True)
    docs.require_status(row, "in_transit")
    await _require_end(session, principal, row["to_facility_id"])
    params: dict[str, Any] = {"t": row["tenant_id"], "i": row["id"], "a": principal.user_id}
    where = code_match("code", code, params)
    matched = (
        await session.execute(
            text(
                "SELECT count(*) FROM workflow.transfer_transit "  # noqa: S608
                f"WHERE tenant_id = :t AND transfer_id = :i AND status = 'in_transit' AND {where}"
            ),
            params,
        )
    ).scalar_one()
    if not matched:
        raise ProblemError(
            "This code is not in transit on this transfer", status=404, code="NOT_IN_TRANSIT",
            extras={"code": code},
        )  # fmt: skip
    await session.execute(
        text(
            "UPDATE workflow.transfer_transit SET confirmed_by = :a, confirmed_at = now() "  # noqa: S608
            f"WHERE tenant_id = :t AND transfer_id = :i AND status = 'in_transit' AND confirmed_at IS NULL "
            f"AND {where}"
        ),
        params,
    )
    row = await docs.update(session, DOC, row, principal.user_id, {})
    return row, int(matched)


# --- inventory's answers -----------------------------------------------------------------------------


async def on_posted(
    session: AsyncSession, row: Row, event_type: str, payload: dict[str, Any], actor: str
) -> None:
    at = datetime.fromisoformat(payload["occurred_at"])
    if row["status"] == "shipping" and event_type == "inventory.transfer_shipped":
        for t in payload.get("transit", []):
            await session.execute(
                text(
                    "INSERT INTO workflow.transfer_transit (tenant_id, id, transfer_id, stock_item_id, code, "
                    "sku_id, qc_status, quantity, status, expiry_date) "
                    "VALUES (:t, :id, :tr, :item, :code, :sku, :qc, :q, 'in_transit', :exp) "
                    "ON CONFLICT (tenant_id, id) DO NOTHING"
                ),
                {
                    "t": row["tenant_id"],
                    "id": t["id"],
                    "tr": row["id"],
                    "item": t["stock_item_id"],
                    "code": t["code"],
                    "sku": t["sku_id"],
                    "qc": t["qc_status"],
                    "q": t["quantity"],
                    "exp": date.fromisoformat(t["expiry_date"]) if t.get("expiry_date") else None,
                },
            )
        await docs.update(
            session, DOC, row, actor, {"status": "in_transit", "pending_key": None, "shipped_at": at}
        )
    elif row["status"] == "receiving" and event_type == "inventory.transfer_received":
        received = [t["id"] for t in payload.get("transit", [])]
        await session.execute(
            text(
                "UPDATE workflow.transfer_transit SET status = 'received' "
                "WHERE tenant_id = :t AND transfer_id = :i AND CAST(id AS text) = ANY(:ids)"
            ),
            {"t": row["tenant_id"], "i": row["id"], "ids": received},
        )
        still = [t for t in await _transit(session, row) if t["status"] == "in_transit"]
        values: dict[str, Any] = {"status": "in_transit" if still else "received", "pending_key": None}
        if not still:
            values["received_at"] = at
        row = await docs.update(session, DOC, row, actor, values)
        await inspections.open_for(session, row, DOC, payload.get("movements", []), actor)


async def on_rejected(session: AsyncSession, row: Row, problem: dict[str, Any], actor: str) -> None:
    if row["status"] == "shipping":
        back = "approved" if row["approved_by"] is not None else "draft"
    elif row["status"] == "receiving":
        back = "in_transit"
    else:
        return
    await docs.update(session, DOC, row, actor, {"status": back, "pending_key": None, "last_error": problem})
