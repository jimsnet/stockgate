"""Receiving against purchase orders: workflow's copy of commerce's orders and what it reports back.

Commerce publishes every order change (``commerce.purchase_order_changed``); receipts name the order and,
per line, the order line. Posting is refused when a line would be received beyond the ordered quantity plus
the order's over-receipt tolerance (``OVER_RECEIPT``). Each posted receipt and each completed inspection of
one reports the order lines' absolute received, accepted and rejected quantities
(``workflow.po_line_progress``).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.consumer import Envelope, Handler
from wms_common.context import Session
from wms_common.errors import Conflict, ProblemError
from wms_common.outbox import enqueue_event

from .common import Catalog, Qty, Reader, Row, scope_sql, under

router = APIRouter(tags=["purchase orders"])
COMMERCE_TOPIC = "wms.commerce.events"
CHANGED = "commerce.purchase_order_changed"
PROGRESS = "workflow.po_line_progress"
RECEIVABLE = ("approved", "sent", "partially_received")
RECEIPT = "inbound_receipt"

# --- the copy ------------------------------------------------------------------------------------------


async def on_changed(session: AsyncSession, envelope: Envelope) -> None:
    p = envelope.payload
    params = {
        "t": envelope.tenant_id,
        "i": UUID(p["id"]),
        "n": p["number"],
        "s": p["status"],
        "sup": UUID(p["supplier_id"]),
        "f": UUID(p["facility_id"]),
        "tol": Decimal(p.get("over_receipt_tolerance_pct") or "0"),
        "v": int(p["version"]),
    }
    applied = (
        await session.execute(
            text(
                "INSERT INTO workflow.purchase_orders (tenant_id, id, number, status, supplier_id, "
                "facility_id, over_receipt_tolerance_pct, version) "
                "VALUES (:t, :i, :n, :s, :sup, :f, :tol, :v) "
                "ON CONFLICT (tenant_id, id) DO UPDATE SET number = EXCLUDED.number, "
                "status = EXCLUDED.status, supplier_id = EXCLUDED.supplier_id, "
                "facility_id = EXCLUDED.facility_id, "
                "over_receipt_tolerance_pct = EXCLUDED.over_receipt_tolerance_pct, "
                "version = EXCLUDED.version, updated_at = now() "
                "WHERE workflow.purchase_orders.version < EXCLUDED.version RETURNING id"
            ),
            params,
        )
    ).scalar_one_or_none()
    if applied is None:
        return  # an older event arriving late
    await session.execute(
        text("DELETE FROM workflow.purchase_order_lines WHERE tenant_id = :t AND purchase_order_id = :i"),
        {"t": envelope.tenant_id, "i": params["i"]},
    )
    for line in p.get("lines", []):
        await session.execute(
            text(
                "INSERT INTO workflow.purchase_order_lines (tenant_id, purchase_order_id, id, line_no, "
                "sku_id, quantity, facility_id, expected_date) VALUES (:t, :p, :i, :n, :sku, :q, :f, :d)"
            ),
            {
                "t": envelope.tenant_id,
                "p": params["i"],
                "i": UUID(line["id"]),
                "n": int(line["line_no"]),
                "sku": UUID(line["sku_id"]),
                "q": Decimal(line["quantity"]),
                "f": UUID(line["facility_id"]),
                "d": date.fromisoformat(line["expected_date"]) if line.get("expected_date") else None,
            },
        )


def commerce_handlers() -> dict[str, Handler]:
    return {CHANGED: on_changed}


# --- reading -------------------------------------------------------------------------------------------


async def load(session: AsyncSession, tenant_id: UUID, order_id: UUID) -> Row:
    row = (
        (
            await session.execute(
                text("SELECT * FROM workflow.purchase_orders WHERE tenant_id = :t AND id = :i"),
                {"t": tenant_id, "i": order_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ProblemError(
            "Purchase order is not known to workflow (yet)",
            status=422,
            code="PURCHASE_ORDER_NOT_FOUND",
            extras={"id": str(order_id)},
        )
    return row


async def order_lines(session: AsyncSession, tenant_id: UUID, order_id: UUID) -> dict[UUID, Row]:
    rows = await session.execute(
        text(
            "SELECT * FROM workflow.purchase_order_lines WHERE tenant_id = :t AND purchase_order_id = :p "
            "ORDER BY line_no"
        ),
        {"t": tenant_id, "p": order_id},
    )
    return {r["id"]: r for r in rows.mappings()}


async def received(
    session: AsyncSession, tenant_id: UUID, line_ids: Sequence[UUID], *, statuses: Sequence[str] = ("posted",)
) -> dict[UUID, Row]:
    """Received, accepted and rejected so far per order line (receipts in ``statuses``)."""
    if not line_ids:
        return {}
    rows = await session.execute(
        text(
            "SELECT l.po_line_id, sum(l.quantity) AS received, "
            "coalesce(sum(l.accepted_quantity), 0) AS accepted, "
            "coalesce(sum(l.rejected_quantity), 0) AS rejected "
            "FROM workflow.receipt_lines l JOIN workflow.receipts r "
            "ON r.tenant_id = l.tenant_id AND r.id = l.receipt_id "
            "WHERE l.tenant_id = :t AND l.po_line_id = ANY(:ids) AND r.status = ANY(:s) GROUP BY l.po_line_id"
        ),
        {"t": tenant_id, "ids": list(line_ids), "s": list(statuses)},
    )
    return {r["po_line_id"]: r for r in rows.mappings()}


# --- receipts ------------------------------------------------------------------------------------------


def require_receivable(order: Row) -> None:
    if order["status"] not in RECEIVABLE:
        raise Conflict(
            f"Purchase order {order['number']} is {order['status']}: nothing can be received against it",
            code="PURCHASE_ORDER_NOT_RECEIVABLE",
            extras={"status": order["status"]},
        )


async def check_receipt(
    session: AsyncSession,
    principal: Principal,
    catalog: Catalog,
    *,
    order_id: UUID | None,
    supplier_id: UUID,
    facility_id: UUID,
    lines: Sequence[tuple[UUID, UUID | None]],
) -> None:
    """A receipt's order and order lines (sku, order line per receipt line) fit the receipt."""
    if order_id is None:
        if any(po_line for _, po_line in lines):
            raise ProblemError(
                "Order lines need the receipt's purchase order", status=422, code="PURCHASE_ORDER_REQUIRED"
            )
        return
    order = await load(session, principal.tenant_id, order_id)
    require_receivable(order)
    if order["supplier_id"] != supplier_id:
        raise ProblemError(
            f"Purchase order {order['number']} is from another supplier",
            status=422,
            code="PO_SUPPLIER_MISMATCH",
        )
    known = await order_lines(session, principal.tenant_id, order_id)
    facility = await catalog.facility(facility_id)
    for n, (sku_id, po_line_id) in enumerate(lines, start=1):
        if po_line_id is None:
            continue
        line = known.get(po_line_id)
        if line is None:
            raise ProblemError(
                f"lines[{n}] names a line that is not on {order['number']}",
                status=422,
                code="PO_LINE_NOT_FOUND",
                extras={"line": n},
            )
        if line["sku_id"] != sku_id:
            raise ProblemError(
                f"lines[{n}] is a different SKU than line {line['line_no']} of {order['number']}",
                status=422,
                code="PO_LINE_SKU_MISMATCH",
                extras={"line": n, "po_line_no": line["line_no"]},
            )
        delivery = await catalog.facility(line["facility_id"])
        if not under(facility.path, delivery.path):
            raise ProblemError(
                f"lines[{n}] is to be delivered to {delivery.code}",
                status=422,
                code="PO_LINE_FACILITY_MISMATCH",
                extras={"line": n, "facility": delivery.code},
            )


async def check_over_receipt(session: AsyncSession, receipt: Row, lines: Sequence[Row]) -> None:
    """Refuse posting beyond ordered × (1 + tolerance); receipts being posted count as received."""
    if receipt["purchase_order_id"] is None:
        return
    order = await load(session, receipt["tenant_id"], receipt["purchase_order_id"])
    require_receivable(order)
    ordered = await order_lines(session, receipt["tenant_id"], order["id"])
    now: dict[UUID, Decimal] = defaultdict(Decimal)
    for line in lines:
        if line["po_line_id"] is not None:
            now[line["po_line_id"]] += Decimal(line["quantity"])
    before = await received(session, receipt["tenant_id"], list(now), statuses=("posted", "posting"))
    factor = 1 + Decimal(order["over_receipt_tolerance_pct"]) / 100
    for line_id, quantity in now.items():
        po_line = ordered.get(line_id)
        if po_line is None:
            continue
        so_far = Decimal(before[line_id]["received"]) if line_id in before else Decimal(0)
        allowed = Decimal(po_line["quantity"]) * factor
        if so_far + quantity > allowed:
            raise ProblemError(
                f"Line {po_line['line_no']} of {order['number']} would be received beyond what was ordered",
                status=422,
                code="OVER_RECEIPT",
                extras={
                    "po_line_no": po_line["line_no"],
                    "ordered": str(po_line["quantity"]),
                    "received": str(so_far),
                    "receiving": str(quantity),
                    "allowed": str(allowed.normalize()),
                },
            )


# --- what is reported back -----------------------------------------------------------------------------


async def _set_outcome(session: AsyncSession, line: Row, accepted: Decimal, rejected: Decimal) -> None:
    await session.execute(
        text(
            "UPDATE workflow.receipt_lines SET accepted_quantity = :a, rejected_quantity = :x "
            "WHERE tenant_id = :t AND receipt_id = :r AND line_no = :n"
        ),
        {"t": line["tenant_id"], "r": line["receipt_id"], "n": line["line_no"], "a": accepted, "x": rejected},
    )


async def _receipt_lines(session: AsyncSession, receipt: Row) -> list[Row]:
    rows = await session.execute(
        text(
            "SELECT * FROM workflow.receipt_lines WHERE tenant_id = :t AND receipt_id = :r ORDER BY line_no"
        ),
        {"t": receipt["tenant_id"], "r": receipt["id"]},
    )
    return list(rows.mappings().all())


async def on_receipt_posted(
    session: AsyncSession, receipt: Row, movements: Sequence[dict[str, Any]], actor: str
) -> None:
    """Stock that arrived without QC is accepted at once; the rest waits for its inspection."""
    if receipt["purchase_order_id"] is None:
        return
    pending = {str(m["sku_id"]) for m in movements if m.get("to_status") == "pending"}
    for line in await _receipt_lines(session, receipt):
        if str(line["sku_id"]) not in pending:
            await _set_outcome(session, line, Decimal(line["quantity"]), Decimal(0))
    await report(session, receipt, actor)


async def on_inspection_completed(session: AsyncSession, inspection: Row, actor: str) -> None:
    """Passed and failed quantities per SKU are spread over the receipt's undecided lines in line order."""
    if inspection["source_type"] != RECEIPT:
        return
    receipt = (
        (
            await session.execute(
                text("SELECT * FROM workflow.receipts WHERE tenant_id = :t AND id = :i"),
                {"t": inspection["tenant_id"], "i": inspection["source_id"]},
            )
        )
        .mappings()
        .one_or_none()
    )
    if receipt is None or receipt["purchase_order_id"] is None:
        return
    decided = await session.execute(
        text(
            "SELECT sku_id, sum(passed_quantity) AS passed, sum(failed_quantity) AS failed "
            "FROM workflow.inspection_lines WHERE tenant_id = :t AND inspection_id = :i GROUP BY sku_id"
        ),
        {"t": inspection["tenant_id"], "i": inspection["id"]},
    )
    left = {r["sku_id"]: [Decimal(r["passed"] or 0), Decimal(r["failed"] or 0)] for r in decided.mappings()}
    for line in await _receipt_lines(session, receipt):
        if line["accepted_quantity"] is not None or line["sku_id"] not in left:
            continue
        passed, failed = left[line["sku_id"]]
        quantity = Decimal(line["quantity"])
        rejected = min(quantity, failed)
        accepted = min(quantity - rejected, passed)
        left[line["sku_id"]] = [passed - accepted, failed - rejected]
        await _set_outcome(session, line, accepted, rejected)
    await report(session, receipt, actor)


async def report(session: AsyncSession, receipt: Row, actor: str) -> None:
    order_id = receipt["purchase_order_id"]
    tenant_id = receipt["tenant_id"]
    line_ids = list(await order_lines(session, tenant_id, order_id))
    totals = await received(session, tenant_id, line_ids)
    zero = Decimal(0)
    await enqueue_event(
        session,
        domain="workflow",
        tenant_id=tenant_id,
        event_type=PROGRESS,
        aggregate_type="purchase_order",
        aggregate_id=str(order_id),
        payload={
            "purchase_order_id": str(order_id),
            "receipt_id": str(receipt["id"]),
            "lines": [
                {
                    "po_line_id": str(line_id),
                    "received": str(totals[line_id]["received"] if line_id in totals else zero),
                    "accepted": str(totals[line_id]["accepted"] if line_id in totals else zero),
                    "rejected": str(totals[line_id]["rejected"] if line_id in totals else zero),
                }
                for line_id in line_ids
            ],
        },
        actor=actor,
    )


# --- the receipt form's picker -------------------------------------------------------------------------


class OpenLine(BaseModel):
    id: UUID
    line_no: int
    sku_id: UUID
    sku_code: str
    quantity: Qty
    received: Qty
    open: Qty
    facility_id: UUID
    expected_date: date | None


class OpenOrder(BaseModel):
    id: UUID
    number: str
    status: str
    supplier_id: UUID
    facility_id: UUID
    over_receipt_tolerance_pct: Decimal
    lines: list[OpenLine]


@router.get("/purchase-orders/open", summary="Orders that can still be received, with their open lines")
async def open_orders(
    principal: Reader, session: Session, supplier_id: UUID | None = None
) -> list[OpenOrder]:
    params: dict[str, Any] = {"t": principal.tenant_id, "s": list(RECEIVABLE)}
    where = ["o.tenant_id = :t", "o.status = ANY(:s)", scope_sql(principal, "f.path", params)]
    if supplier_id is not None:
        where.append("o.supplier_id = :sup")
        params["sup"] = supplier_id
    orders = (
        (
            await session.execute(
                text(
                    "SELECT o.* FROM workflow.purchase_orders o JOIN workflow.facilities f "  # noqa: S608
                    f"ON f.tenant_id = o.tenant_id AND f.id = o.facility_id WHERE {' AND '.join(where)} "
                    "ORDER BY o.number DESC LIMIT 100"
                ),
                params,
            )
        )
        .mappings()
        .all()
    )
    result: list[OpenOrder] = []
    for order in orders:
        lines = await session.execute(
            text(
                "SELECT l.*, coalesce(s.sku_code, '?') AS sku_code FROM workflow.purchase_order_lines l "
                "LEFT JOIN workflow.skus s ON s.tenant_id = l.tenant_id AND s.id = l.sku_id "
                "WHERE l.tenant_id = :t AND l.purchase_order_id = :p ORDER BY l.line_no"
            ),
            {"t": principal.tenant_id, "p": order["id"]},
        )
        rows = list(lines.mappings())
        done = await received(
            session, principal.tenant_id, [r["id"] for r in rows], statuses=("posted", "posting")
        )
        result.append(
            OpenOrder(
                id=order["id"],
                number=order["number"],
                status=order["status"],
                supplier_id=order["supplier_id"],
                facility_id=order["facility_id"],
                over_receipt_tolerance_pct=order["over_receipt_tolerance_pct"],
                lines=[_open_line(r, done) for r in rows],
            )
        )
    return result


def _open_line(row: Row, done: dict[UUID, Row]) -> OpenLine:
    got = Decimal(done[row["id"]]["received"]) if row["id"] in done else Decimal(0)
    return OpenLine(
        id=row["id"],
        line_no=row["line_no"],
        sku_id=row["sku_id"],
        sku_code=row["sku_code"],
        quantity=row["quantity"],
        received=got,
        open=max(Decimal(row["quantity"]) - got, Decimal(0)),
        facility_id=row["facility_id"],
        expected_date=row["expected_date"],
    )
