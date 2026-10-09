"""Payments made to suppliers and received from customers, allocated to their bills or invoices.

A payment is posted when it is recorded. Its amount is allocated to open documents of the same party and
currency (never more than a document still owes); what is not allocated stays on account and can be
allocated later. Cancelling a payment releases its allocations. Ageing groups what is still owed by how
long it is past due.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import Conflict, ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.patching import IfMatch, check_version, set_etag

from . import documents as docs
from .common import (
    Accountant,
    Amount,
    Body,
    Catalog,
    CurrencyCode,
    ExchangeRate,
    LimitQuery,
    LongText,
    Money,
    OffsetQuery,
    Page,
    Party,
    Rate,
    Reader,
    Row,
    ShortText,
    as_json,
    like_pattern,
)
from .numbering import next_number
from .pricing import currency_and_rate
from .sales_invoices import settle_orders
from .tenant_settings import profile as load_profile

router = APIRouter(tags=["payments"])
DOC = "payment"

Direction = Literal["out", "in"]
Method = Literal["bank_transfer", "cheque", "cash", "upi", "card", "other"]
Status = Literal["posted", "cancelled"]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


@dataclass(frozen=True)
class Side:
    """What a payment direction pays: whose documents, in which table, open in which statuses."""

    document_type: str
    party_column: str
    open_statuses: tuple[str, ...]
    date_column: str
    party_kind: str


SIDES: dict[str, Side] = {
    "out": Side("supplier_bill", "supplier", ("approved", "partially_paid"), "due_date", "supplier"),
    "in": Side("sales_invoice", "customer", ("issued", "partially_paid"), "due_date", "customer"),
}


async def _settled(session: AsyncSession, document_type: str, document: Row, actor: str) -> None:
    """A paid (or no longer paid) invoice may close (or reopen) its customer orders."""
    if document_type == "sales_invoice":
        await settle_orders(session, document, actor)


def side(direction: str) -> Side:
    if direction not in SIDES:
        raise ProblemError(
            f"Payments {direction} are not available yet", status=422, code="DIRECTION_NOT_SUPPORTED"
        )
    return SIDES[direction]


# --- models ------------------------------------------------------------------------------------------


class AllocationIn(Body):
    document_id: UUID
    amount: Amount


class PaymentIn(Body):
    direction: Direction
    party_id: UUID = Field(description="The supplier (out) or customer (in)")
    payment_date: date | None = Field(default=None, description="Today when left out")
    method: Method
    reference: ShortText | None = Field(default=None, description="Bank reference, cheque or UTR number")
    currency: CurrencyCode | None = None
    exchange_rate: ExchangeRate | None = None
    amount: Amount
    notes: LongText | None = None
    allocations: list[AllocationIn] = Field(default_factory=list, max_length=100)


class AllocateIn(Body):
    allocations: list[AllocationIn] = Field(min_length=1, max_length=100)


class ReasonIn(Body):
    reason: Reason


class AllocationOut(BaseModel):
    document_type: str
    document_id: UUID
    document_number: str
    amount: Money
    created_by: str
    created_at: datetime


class PaymentSummary(BaseModel):
    id: UUID
    number: str
    direction: Direction
    status: Status
    party_id: UUID
    party_code: str
    party_name: str
    payment_date: date
    method: Method
    reference: str | None
    currency: str
    amount: Money
    allocated: Money
    unallocated: Money
    version: int
    created_by: str
    created_at: datetime


class PaymentOut(PaymentSummary):
    party: dict[str, Any]
    exchange_rate: Rate
    notes: str | None
    review_note: str | None
    allocations: list[AllocationOut]
    history: list[docs.HistoryOut]


# --- reading -----------------------------------------------------------------------------------------


def _summary_fields(row: Row) -> dict[str, Any]:
    party = as_json(row["party"])
    return {
        "id": row["id"],
        "number": row["number"],
        "direction": row["direction"],
        "status": row["status"],
        "party_id": row["party_id"],
        "party_code": party["code"],
        "party_name": party["name"],
        "payment_date": row["payment_date"],
        "method": row["method"],
        "reference": row["reference"],
        "currency": row["currency"],
        "amount": row["amount"],
        "allocated": row["allocated"],
        "unallocated": Decimal(row["amount"]) - Decimal(row["allocated"]),
        "version": row["version"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }


async def out(session: AsyncSession, row: Row) -> PaymentOut:
    result = await session.execute(
        text(
            "SELECT document_type, document_id, document_number, amount, created_by, created_at "
            "FROM commerce.payment_allocations WHERE tenant_id = :t AND payment_id = :p ORDER BY id"
        ),
        {"t": row["tenant_id"], "p": row["id"]},
    )
    return PaymentOut(
        **_summary_fields(row),
        party=as_json(row["party"]),
        exchange_rate=row["exchange_rate"],
        notes=row["notes"],
        review_note=row["review_note"],
        allocations=[AllocationOut.model_validate(dict(r)) for r in result.mappings()],
        history=await docs.history(session, DOC, row),
    )


def _respond(response: Response, result: PaymentOut) -> PaymentOut:
    set_etag(response, result.version)
    return result


async def _party(session: AsyncSession, tenant_id: UUID, direction: str, party_id: UUID) -> Party:
    catalog = Catalog(session, tenant_id)
    return await (
        catalog.supplier(party_id) if side(direction).party_kind == "supplier" else catalog.customer(party_id)
    )


# --- allocating --------------------------------------------------------------------------------------


async def _allocate(
    session: AsyncSession, principal: Principal, payment: Row, allocations: list[AllocationIn]
) -> Row:
    """Apply allocations to open documents of the payment's party and currency; returns the payment."""
    spec = side(payment["direction"])
    available = Decimal(payment["amount"]) - Decimal(payment["allocated"])
    wanted = sum((a.amount for a in allocations), Decimal(0))
    if wanted > available:
        raise ProblemError(
            "The allocations are more than the payment has left",
            status=422,
            code="OVER_ALLOCATED",
            extras={"available": str(available), "allocations": str(wanted)},
        )
    seen: set[UUID] = set()
    for n, allocation in enumerate(allocations, start=1):
        if allocation.document_id in seen:
            raise ProblemError(f"allocations[{n}] repeats a document", status=422, code="ALLOCATION_REPEATED")
        seen.add(allocation.document_id)
        document = await docs.load(
            session, spec.document_type, principal.tenant_id, allocation.document_id, lock=True
        )
        if document[f"{spec.party_column}_id"] != payment["party_id"]:
            raise ProblemError(
                f"{document['number']} belongs to another party",
                status=422,
                code="ALLOCATION_PARTY_MISMATCH",
                extras={"document": document["number"]},
            )
        if document["currency"] != payment["currency"]:
            raise ProblemError(
                f"{document['number']} is in {document['currency']}, the payment in {payment['currency']}",
                status=422,
                code="ALLOCATION_CURRENCY_MISMATCH",
                extras={"document": document["number"]},
            )
        if document["status"] not in spec.open_statuses:
            raise Conflict(
                f"{document['number']} is {document['status']}: it cannot take a payment",
                code="DOCUMENT_NOT_PAYABLE",
                extras={"document": document["number"], "status": document["status"]},
            )
        owed = Decimal(document["total"]) - Decimal(document["paid_amount"])
        if allocation.amount > owed:
            raise ProblemError(
                f"{document['number']} owes only {owed}",
                status=422,
                code="ALLOCATION_EXCEEDS_BALANCE",
                extras={"document": document["number"], "outstanding": str(owed)},
            )
        await session.execute(
            text(
                "INSERT INTO commerce.payment_allocations (tenant_id, payment_id, document_type, "
                "document_id, document_number, amount, created_by) VALUES (:t, :p, :dt, :d, :n, :a, :actor)"
            ),
            {
                "t": principal.tenant_id,
                "p": payment["id"],
                "dt": spec.document_type,
                "d": document["id"],
                "n": document["number"],
                "a": allocation.amount,
                "actor": principal.user_id,
            },
        )
        paid = Decimal(document["paid_amount"]) + allocation.amount
        status = "paid" if paid >= Decimal(document["total"]) else "partially_paid"
        updated = await docs.update(
            session,
            spec.document_type,
            document,
            principal.user_id,
            {"paid_amount": paid, "status": status},
            action="payment",
            note=payment["number"],
        )
        await _settled(session, spec.document_type, updated, principal.user_id)
    return await docs.update(
        session, DOC, payment, principal.user_id, {"allocated": payment["allocated"] + wanted}
    )


async def _release(session: AsyncSession, principal: Principal, payment: Row) -> None:
    """Undo every allocation of a payment being cancelled."""
    spec = side(payment["direction"])
    result = await session.execute(
        text(
            "SELECT document_id, sum(amount) AS amount FROM commerce.payment_allocations "
            "WHERE tenant_id = :t AND payment_id = :p GROUP BY document_id"
        ),
        {"t": principal.tenant_id, "p": payment["id"]},
    )
    for allocation in result.mappings().all():
        document = await docs.load(
            session, spec.document_type, principal.tenant_id, allocation["document_id"], lock=True
        )
        paid = Decimal(document["paid_amount"]) - Decimal(allocation["amount"])
        status = "partially_paid" if paid > 0 else spec.open_statuses[0]
        updated = await docs.update(
            session,
            spec.document_type,
            document,
            principal.user_id,
            {"paid_amount": paid, "status": status},
            action="payment_cancelled",
            note=payment["number"],
        )
        await _settled(session, spec.document_type, updated, principal.user_id)


# --- endpoints ---------------------------------------------------------------------------------------


@router.post("/payments", status_code=201, summary="Record a payment and allocate it")
async def create_payment(
    body: PaymentIn, principal: Accountant, session: Session, request: Request, response: Response
) -> PaymentOut:
    side(body.direction)
    party = await _party(session, principal.tenant_id, body.direction, body.party_id)
    tenant = await load_profile(session, principal.tenant_id)
    currency, rate = currency_and_rate(tenant, body.currency, body.exchange_rate, party.currency)
    payment_id = uuid4()
    kind: Literal["payment_out", "payment_in"] = "payment_out" if body.direction == "out" else "payment_in"
    columns = {
        "id": payment_id,
        "number": await next_number(session, principal.tenant_id, kind),
        "direction": body.direction,
        "status": "posted",
        "party_id": party.id,
        "party": party.snapshot(),
        "payment_date": body.payment_date or datetime.now(UTC).date(),
        "method": body.method,
        "reference": body.reference,
        "currency": currency,
        "exchange_rate": rate,
        "amount": body.amount,
        "notes": body.notes,
    }
    row = await docs.insert(session, DOC, principal, columns)
    if body.allocations:
        row = await _allocate(session, principal, row, body.allocations)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{payment_id}"
    return _respond(response, await out(session, row))


_COLUMNS = {
    "number": Col("p.number"),
    "status": Col("p.status", "exact"),
    "party": Col("concat_ws(' ', p.party ->> 'code', p.party ->> 'name')"),
    "method": Col("p.method", "exact"),
    "reference": Col("p.reference"),
    "amount": Col("p.amount", "number"),
    "unallocated": Col("(p.amount - p.allocated)", "number"),
    "payment_date": Col("p.payment_date", "date"),
    "created": Col("p.created_at", "date"),
}


@router.get("/payments", summary="Payments, newest first")
async def list_payments(
    principal: Reader,
    session: Session,
    direction: Direction | None = None,
    status: Annotated[list[Status] | None, Query()] = None,
    party_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=100, description="Number, party or reference")] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[PaymentSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["p.tenant_id = :t", *filters_sql(_COLUMNS, filters, params)]
    if direction is not None:
        where.append("p.direction = :direction")
        params["direction"] = direction
    if status:
        where.append("p.status = ANY(:status)")
        params["status"] = list(status)
    if party_id is not None:
        where.append("p.party_id = :party")
        params["party"] = party_id
    if q:
        where.append(
            "(p.number ILIKE :q ESCAPE '\\' OR p.reference ILIKE :q ESCAPE '\\' "
            "OR p.party ->> 'code' ILIKE :q ESCAPE '\\' OR p.party ->> 'name' ILIKE :q ESCAPE '\\')"
        )
        params["q"] = like_pattern(q)
    body = f"FROM commerce.payments p WHERE {' AND '.join(where)}"
    total = (await session.execute(text(f"SELECT count(*) {body}"), params)).scalar_one()  # noqa: S608
    rows = (
        await session.execute(
            text(
                f"SELECT p.* {body} "  # noqa: S608
                f"ORDER BY {order_sql(_COLUMNS, sort, 'p.payment_date DESC, p.number DESC')} "
                "LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [PaymentSummary(**_summary_fields(r)) for r in rows]
    return Page[PaymentSummary](items=items, total=int(total), limit=limit, offset=offset)


class AgeingRow(BaseModel):
    party_id: UUID
    party_code: str
    party_name: str
    currency: str
    not_due: Money
    days_1_30: Money
    days_31_60: Money
    days_61_90: Money
    over_90: Money
    total: Money
    on_account: Money


class AgeingOut(BaseModel):
    direction: Direction
    as_of: date
    rows: list[AgeingRow]


@router.get("/payments/ageing", summary="What is still owed per party, by days past due")
async def ageing(
    principal: Reader,
    session: Session,
    direction: Direction,
    as_of: date | None = None,
) -> AgeingOut:
    spec = side(direction)
    table = docs.DOCUMENTS[spec.document_type][0]
    on = as_of or datetime.now(UTC).date()
    party = spec.party_column
    params: dict[str, Any] = {
        "t": principal.tenant_id,
        "on": on,
        "open": list(spec.open_statuses),
        "dir": direction,
    }
    late = f"(CAST(:on AS date) - d.{spec.date_column})"
    owed = "(d.total - d.paid_amount)"
    rows = await session.execute(
        text(
            f"WITH owed AS (SELECT d.{party}_id AS party_id, d.{party} ->> 'code' AS code, "  # noqa: S608
            f"d.{party} ->> 'name' AS name, d.currency, "
            f"sum(CASE WHEN {late} <= 0 THEN {owed} ELSE 0 END) AS not_due, "
            f"sum(CASE WHEN {late} BETWEEN 1 AND 30 THEN {owed} ELSE 0 END) AS days_1_30, "
            f"sum(CASE WHEN {late} BETWEEN 31 AND 60 THEN {owed} ELSE 0 END) AS days_31_60, "
            f"sum(CASE WHEN {late} BETWEEN 61 AND 90 THEN {owed} ELSE 0 END) AS days_61_90, "
            f"sum(CASE WHEN {late} > 90 THEN {owed} ELSE 0 END) AS over_90, sum({owed}) AS total "
            f"FROM commerce.{table} d WHERE d.tenant_id = :t AND d.status = ANY(:open) "
            f"GROUP BY 1, 2, 3, 4), "
            "credit AS (SELECT party_id, currency, party ->> 'code' AS code, party ->> 'name' AS name, "
            "sum(amount - allocated) AS on_account FROM commerce.payments WHERE tenant_id = :t "
            "AND direction = :dir AND status = 'posted' AND amount > allocated GROUP BY 1, 2, 3, 4) "
            "SELECT coalesce(o.party_id, c.party_id) AS party_id, coalesce(o.code, c.code) AS party_code, "
            "coalesce(o.name, c.name) AS party_name, coalesce(o.currency, c.currency) AS currency, "
            "coalesce(o.not_due, 0) AS not_due, coalesce(o.days_1_30, 0) AS days_1_30, "
            "coalesce(o.days_31_60, 0) AS days_31_60, coalesce(o.days_61_90, 0) AS days_61_90, "
            "coalesce(o.over_90, 0) AS over_90, coalesce(o.total, 0) AS total, "
            "coalesce(c.on_account, 0) AS on_account "
            "FROM owed o FULL JOIN credit c ON c.party_id = o.party_id AND c.currency = o.currency "
            "ORDER BY 10 DESC, 2"
        ),
        params,
    )
    return AgeingOut(
        direction=direction, as_of=on, rows=[AgeingRow.model_validate(dict(r)) for r in rows.mappings()]
    )


@router.get("/payments/{payment_id}", summary="A payment with its allocations and history")
async def get_payment(
    payment_id: UUID, principal: Reader, session: Session, response: Response
) -> PaymentOut:
    row = await docs.load(session, DOC, principal.tenant_id, payment_id)
    return _respond(response, await out(session, row))


@router.post("/payments/{payment_id}/allocate", summary="Allocate what is left of a payment")
async def allocate_payment(
    payment_id: UUID,
    body: AllocateIn,
    principal: Accountant,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> PaymentOut:
    row = await docs.load(session, DOC, principal.tenant_id, payment_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "posted")
    row = await _allocate(session, principal, row, body.allocations)
    return _respond(response, await out(session, row))


@router.post("/payments/{payment_id}/cancel", summary="Cancel a payment and release its allocations")
async def cancel_payment(
    payment_id: UUID,
    body: ReasonIn,
    principal: Accountant,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> PaymentOut:
    row = await docs.load(session, DOC, principal.tenant_id, payment_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, "posted")
    await _release(session, principal, row)
    values = {"status": "cancelled", "review_note": body.reason}
    row = await docs.update(session, DOC, row, principal.user_id, values, action="cancel", note=body.reason)
    return _respond(response, await out(session, row))
