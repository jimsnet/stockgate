"""CSV exports for the accountant: invoices, bills and payments for a date range, and a GSTR-1-style summary.

Amounts are in the document currency, except the GSTR-1 summary, which is in the base currency (the
return is filed in rupees). Text that a spreadsheet would read as a formula is prefixed with a quote.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from sqlalchemy import text
from wms_common.context import Session
from wms_common.errors import ProblemError

from .common import Accountant, as_json, money, scope_sql
from .payments import Direction

router = APIRouter(prefix="/exports", tags=["exports"])

From = Annotated[
    date | None, Query(alias="from", description="First day; the 1st of this month when left out")
]
To = Annotated[date | None, Query(alias="to", description="Last day; today when left out")]
MAX_DAYS = 366
_FORMULA = ("=", "+", "-", "@", "\t", "\r")
ISSUED = ("issued", "partially_paid", "paid")


def _range(start: date | None, end: date | None) -> tuple[date, date]:
    today = datetime.now(UTC).date()
    first, last = start or today.replace(day=1), end or today
    if last < first:
        raise ProblemError("The range ends before it starts", status=422, code="INVALID_RANGE")
    if (last - first).days >= MAX_DAYS:
        raise ProblemError(f"Export at most {MAX_DAYS} days at a time", status=422, code="RANGE_TOO_LONG")
    return first, last


def _cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, str) and value.startswith(_FORMULA):
        return "'" + value
    return value


def _csv(
    name: str, first: date, last: date, header: Sequence[str], rows: Iterable[Sequence[Any]]
) -> Response:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([_cell(v) for v in row])
    filename = f"{name}_{first.isoformat()}_{last.isoformat()}.csv"
    return Response(
        content="\ufeff" + buffer.getvalue(),  # the BOM makes Excel read UTF-8
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


def _parts(taxes: list[dict[str, str]]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    for part in taxes:
        out[part["code"]] += Decimal(part["amount"])
    return out


@router.get("/invoices.csv", summary="Sales invoices issued in a date range")
async def invoices_csv(
    principal: Accountant, session: Session, start: From = None, end: To = None
) -> Response:
    first, last = _range(start, end)
    params: dict[str, Any] = {"t": principal.tenant_id, "a": first, "b": last}
    rows = (
        await session.execute(
            text(
                "SELECT i.* FROM commerce.sales_invoices i JOIN commerce.facilities f "  # noqa: S608
                "ON f.tenant_id = i.tenant_id AND f.id = i.facility_id WHERE i.tenant_id = :t "
                "AND i.number IS NOT NULL AND i.invoice_date BETWEEN :a AND :b "
                f"AND {scope_sql(principal, 'f.path', params)} ORDER BY i.invoice_date, i.number"
            ),
            params,
        )
    ).mappings()
    header = [
        "number", "date", "status", "customer_code", "customer_name", "customer_gstin", "facility",
        "place_of_supply", "currency", "exchange_rate", "taxable_value", "cgst", "sgst", "igst", "other_tax",
        "round_off", "total", "paid", "outstanding", "due_date", "irn", "orders",
    ]  # fmt: skip

    def lines() -> Iterable[list[Any]]:
        for r in rows:
            customer, facility = as_json(r["customer"]), as_json(r["facility"])
            parts = _parts(as_json(r["taxes"]))
            other = sum((v for k, v in parts.items() if k not in ("CGST", "SGST", "IGST")), Decimal(0))
            yield [
                r["number"], r["invoice_date"], r["status"], customer["code"], customer["name"],
                customer.get("tax_id"), facility["code"], r["supply_region"], r["currency"],
                r["exchange_rate"], r["subtotal"], parts.get("CGST", 0), parts.get("SGST", 0),
                parts.get("IGST", 0), other,
                r["round_off"], r["total"], r["paid_amount"], Decimal(r["total"]) - Decimal(r["paid_amount"]),
                r["due_date"], r["irn"], " ".join(o["number"] for o in as_json(r["orders"])),
            ]  # fmt: skip

    return _csv("invoices", first, last, header, lines())


@router.get("/bills.csv", summary="Supplier bills by their invoice date")
async def bills_csv(principal: Accountant, session: Session, start: From = None, end: To = None) -> Response:
    first, last = _range(start, end)
    params: dict[str, Any] = {"t": principal.tenant_id, "a": first, "b": last}
    rows = (
        await session.execute(
            text(
                "SELECT b.* FROM commerce.supplier_bills b JOIN commerce.facilities f "  # noqa: S608
                "ON f.tenant_id = b.tenant_id AND f.id = b.facility_id WHERE b.tenant_id = :t "
                f"AND b.supplier_invoice_date BETWEEN :a AND :b AND {scope_sql(principal, 'f.path', params)} "
                "ORDER BY b.supplier_invoice_date, b.number"
            ),
            params,
        )
    ).mappings()
    header = [
        "number", "status", "supplier_code", "supplier_name", "supplier_gstin", "supplier_invoice_no",
        "supplier_invoice_date", "purchase_order", "facility", "currency", "taxable_value", "cgst", "sgst",
        "igst", "other_tax", "total", "paid", "outstanding", "due_date",
    ]  # fmt: skip

    def lines() -> Iterable[list[Any]]:
        for r in rows:
            supplier, facility = as_json(r["supplier"]), as_json(r["facility"])
            parts = _parts(as_json(r["taxes"]))
            other = sum((v for k, v in parts.items() if k not in ("CGST", "SGST", "IGST")), Decimal(0))
            yield [
                r["number"], r["status"], supplier["code"], supplier["name"], supplier.get("tax_id"),
                r["supplier_invoice_no"], r["supplier_invoice_date"], r["purchase_order_number"],
                facility["code"], r["currency"], r["subtotal"], parts.get("CGST", 0), parts.get("SGST", 0),
                parts.get("IGST", 0), other, r["total"], r["paid_amount"],
                Decimal(r["total"]) - Decimal(r["paid_amount"]), r["due_date"],
            ]  # fmt: skip

    return _csv("bills", first, last, header, lines())


@router.get("/payments.csv", summary="Payments made or received in a date range, one row per allocation")
async def payments_csv(
    principal: Accountant,
    session: Session,
    start: From = None,
    end: To = None,
    direction: Direction | None = None,
) -> Response:
    first, last = _range(start, end)
    params: dict[str, Any] = {"t": principal.tenant_id, "a": first, "b": last, "d": direction}
    rows = (
        await session.execute(
            text(
                "SELECT p.*, a.document_type, a.document_number, a.amount AS allocated_amount "
                "FROM commerce.payments p LEFT JOIN commerce.payment_allocations a "
                "ON a.tenant_id = p.tenant_id AND a.payment_id = p.id WHERE p.tenant_id = :t "
                "AND p.payment_date BETWEEN :a AND :b AND (CAST(:d AS text) IS NULL OR p.direction = :d) "
                "ORDER BY p.payment_date, p.number, a.id"
            ),
            params,
        )
    ).mappings()
    header = [
        "number", "direction", "status", "date", "party_code", "party_name", "method", "reference",
        "currency", "amount", "unallocated", "document_type", "document", "allocated",
    ]  # fmt: skip

    def lines() -> Iterable[list[Any]]:
        for r in rows:
            party = as_json(r["party"])
            yield [
                r["number"], r["direction"], r["status"], r["payment_date"], party["code"], party["name"],
                r["method"], r["reference"], r["currency"], r["amount"],
                Decimal(r["amount"]) - Decimal(r["allocated"]), r["document_type"], r["document_number"],
                r["allocated_amount"],
            ]  # fmt: skip

    return _csv("payments", first, last, header, lines())


@router.get(
    "/gstr1.csv",
    summary="GSTR-1-style summary: B2B invoices by rate, B2C totals by place of supply and rate, HSN summary",
)
async def gstr1_csv(principal: Accountant, session: Session, start: From = None, end: To = None) -> Response:
    first, last = _range(start, end)
    params: dict[str, Any] = {"t": principal.tenant_id, "a": first, "b": last, "s": list(ISSUED)}
    rows = (
        (
            await session.execute(
                text(
                    "SELECT i.number, i.invoice_date, i.total, i.exchange_rate, i.customer, i.facility, "  # noqa: S608
                    "i.supply_region, l.hsn_code, l.uom_code, l.quantity, l.tax_rate, l.net_amount, l.taxes "
                    "FROM commerce.sales_invoices i JOIN commerce.sales_invoice_lines l "
                    "ON l.tenant_id = i.tenant_id AND l.invoice_id = i.id "
                    "JOIN commerce.facilities f ON f.tenant_id = i.tenant_id AND f.id = i.facility_id "
                    "WHERE i.tenant_id = :t AND i.status = ANY(:s) AND i.invoice_date BETWEEN :a AND :b "
                    f"AND {scope_sql(principal, 'f.path', params)} "
                    "ORDER BY i.invoice_date, i.number, l.line_no"
                ),
                params,
            )
        )
        .mappings()
        .all()
    )
    zero = Decimal(0)
    b2b: dict[tuple[Any, ...], list[Decimal]] = {}
    b2c: dict[tuple[Any, ...], list[Decimal]] = {}
    hsn: dict[tuple[Any, ...], list[Decimal]] = {}
    for r in rows:
        rate = Decimal(r["exchange_rate"])
        customer, facility = as_json(r["customer"]), as_json(r["facility"])
        parts = _parts(as_json(r["taxes"]))
        amounts = [
            Decimal(r["net_amount"]) * rate,
            parts.get("IGST", zero) * rate,
            parts.get("CGST", zero) * rate,
            parts.get("SGST", zero) * rate,
            sum((v for k, v in parts.items() if k not in ("CGST", "SGST", "IGST")), zero) * rate,
        ]
        tax_rate = Decimal(r["tax_rate"]).normalize()
        if customer.get("tax_id"):
            key: tuple[Any, ...] = (
                facility.get("tax_id"), customer["tax_id"], customer["name"], r["number"], r["invoice_date"],
                money(Decimal(r["total"]) * rate), r["supply_region"], tax_rate,
            )  # fmt: skip
            target = b2b
        else:
            key = (facility.get("tax_id"), r["supply_region"], tax_rate)
            target = b2c
        target.setdefault(key, [zero] * 5)
        target[key] = [a + b for a, b in zip(target[key], amounts, strict=True)]
        hsn_key = (facility.get("tax_id"), r["hsn_code"] or "", r["uom_code"], tax_rate)
        hsn.setdefault(hsn_key, [zero] * 6)
        hsn[hsn_key] = [a + b for a, b in zip(hsn[hsn_key], [Decimal(r["quantity"]), *amounts], strict=True)]
    header = [
        "section", "supplier_gstin", "receiver_gstin", "receiver_name", "invoice_number", "invoice_date",
        "invoice_value", "place_of_supply", "reverse_charge", "hsn", "uqc", "quantity", "rate",
        "taxable_value", "igst", "cgst", "sgst", "cess",
    ]  # fmt: skip

    def lines() -> Iterable[list[Any]]:
        for (supplier, gstin, name, number, on, value, region, rate), a in b2b.items():
            yield ["b2b", supplier, gstin, name, number, on, value, region, "N", "", "", "", rate,
                   *(money(x) for x in a)]  # fmt: skip
        for (supplier, region, rate), a in sorted(b2c.items(), key=lambda kv: (str(kv[0][1]), kv[0][2])):
            yield [
                "b2cs",
                supplier,
                "",
                "",
                "",
                "",
                "",
                region,
                "N",
                "",
                "",
                "",
                rate,
                *(money(x) for x in a),
            ]
        for (supplier, code, uom, rate), a in sorted(hsn.items(), key=lambda kv: (kv[0][1], kv[0][3])):
            yield ["hsn", supplier, "", "", "", "", "", "", "", code, uom, a[0].normalize(), rate,
                   *(money(x) for x in a[1:])]  # fmt: skip

    return _csv("gstr1", first, last, header, lines())
