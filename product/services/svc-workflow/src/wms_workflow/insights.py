"""Supplier insights: deliveries and their quality over time.

Counts only posted receipts, by the day they were posted, and the decisions of completed inspections of
those receipts (quality is credited to the delivery's period). A line is rejected when any of it failed.
Counts (receipts, lines, inspected and rejected lines) are comparable across SKUs; quantities are only
given per SKU, in its unit (``skus`` of one supplier).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.periods import BucketQuery, FromQuery, Periods, ToQuery, period_sql, periods

from .common import FacilityQuery, LimitQuery, OffsetQuery, Page, Qty, Reader, facilities_sql, scope_sql

router = APIRouter(tags=["insights"])


def _rate(part: Any, whole: Any) -> float | None:
    return round(100 * float(part) / float(whole), 2) if whole else None


def _ctes(
    principal: Principal,
    span: Periods,
    params: dict[str, Any],
    facility_id: list[UUID] | None,
    supplier_id: UUID | None,
) -> str:
    """``r``: the receipts counted, ``l``: their lines, ``q``: their decided inspection lines."""
    params["t"] = principal.tenant_id
    span.params(params)
    where = [
        "r.tenant_id = :t",
        "r.status = 'posted'",
        "r.supplier_id IS NOT NULL",
        "r.posted_at >= :_start",
        "r.posted_at < :_end",
        scope_sql(principal, "f.path", params),
    ]
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if supplier_id is not None:
        where.append("r.supplier_id = :supplier")
        params["supplier"] = supplier_id
    return (
        f"WITH r AS (SELECT r.id, r.supplier_id, r.posted_at, {period_sql('r.posted_at')} AS period "  # noqa: S608
        "FROM workflow.receipts r JOIN workflow.facilities f ON f.tenant_id = r.tenant_id "
        f"AND f.id = r.facility_id WHERE {' AND '.join(where)}), "
        "l AS (SELECT rl.receipt_id, rl.sku_id, rl.quantity FROM workflow.receipt_lines rl "
        "JOIN r ON rl.tenant_id = :t AND rl.receipt_id = r.id), "
        "q AS (SELECT r.id AS receipt_id, r.supplier_id, r.period, il.sku_id, il.quantity, "
        "il.failed_quantity, il.reason_code FROM workflow.inspections i "
        "JOIN r ON i.tenant_id = :t AND i.source_type = 'inbound_receipt' AND i.source_id = r.id "
        "JOIN workflow.inspection_lines il ON il.tenant_id = i.tenant_id AND il.inspection_id = i.id "
        "WHERE i.status = 'completed' AND il.passed_quantity IS NOT NULL) "
    )


# --- summary: figures, trend, rejection reasons --------------------------------------------------------


class SupplierTotals(BaseModel):
    suppliers: int
    receipts: int
    lines: int
    skus: int
    inspected: int  # decided inspection lines
    rejected: int  # of which something failed
    pass_rate: float | None


class SupplierPeriod(BaseModel):
    period: date
    receipts: int
    lines: int
    inspected: int
    rejected: int
    pass_rate: float | None


class RejectReason(BaseModel):
    reason_code: str | None
    lines: int


class SupplierSku(BaseModel):
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom: str
    receipts: int
    received: Qty
    inspected: Qty
    failed: Qty
    reject_rate: float | None  # failed, % of what was inspected
    last_received: datetime


class SupplierSummary(BaseModel):
    bucket: str
    first: date
    last: date
    totals: SupplierTotals
    trend: list[SupplierPeriod]
    reasons: list[RejectReason]
    skus: list[SupplierSku] | None  # only for one supplier


@router.get("/insights/suppliers/summary", summary="Deliveries and their quality over time")
async def supplier_summary(
    principal: Reader,
    session: Session,
    bucket: BucketQuery = "week",
    date_from: FromQuery = None,
    date_to: ToQuery = None,
    facility_id: FacilityQuery = None,
    supplier_id: UUID | None = None,
) -> SupplierSummary:
    span = periods(date_from, date_to, bucket)
    params: dict[str, Any] = {}
    ctes = _ctes(principal, span, params, facility_id, supplier_id)

    async def rows(select: str) -> list[dict[str, Any]]:
        return [dict(r) for r in (await session.execute(text(ctes + select), params)).mappings()]

    [totals] = await rows(
        "SELECT (SELECT count(DISTINCT supplier_id) FROM r) AS suppliers, "
        "(SELECT count(*) FROM r) AS receipts, (SELECT count(*) FROM l) AS lines, "
        "(SELECT count(DISTINCT sku_id) FROM l) AS skus, (SELECT count(*) FROM q) AS inspected, "
        "(SELECT count(*) FROM q WHERE failed_quantity > 0) AS rejected"
    )
    received = {
        r["period"]: r
        for r in await rows(
            "SELECT r.period, count(DISTINCT r.id) AS receipts, count(l.receipt_id) AS lines "
            "FROM r LEFT JOIN l ON l.receipt_id = r.id GROUP BY r.period"
        )
    }
    decided = {
        r["period"]: r
        for r in await rows(
            "SELECT period, count(*) AS inspected, count(*) FILTER (WHERE failed_quantity > 0) AS rejected "
            "FROM q GROUP BY period"
        )
    }
    trend = []
    for start in span.starts:
        got, qc = received.get(start, {}), decided.get(start, {})
        inspected, rejected = int(qc.get("inspected", 0)), int(qc.get("rejected", 0))
        trend.append(
            SupplierPeriod(
                period=start,
                receipts=int(got.get("receipts", 0)),
                lines=int(got.get("lines", 0)),
                inspected=inspected,
                rejected=rejected,
                pass_rate=_rate(inspected - rejected, inspected),
            )
        )
    reasons = await rows(
        "SELECT reason_code, count(*) AS lines FROM q WHERE failed_quantity > 0 "
        "GROUP BY reason_code ORDER BY count(*) DESC, reason_code NULLS LAST LIMIT 10"
    )
    skus = None
    if supplier_id is not None:
        skus = [
            SupplierSku.model_validate({**r, "reject_rate": _rate(r["failed"], r["inspected"])})
            for r in await rows(
                "SELECT l.sku_id, coalesce(s.sku_code, '?') AS sku_code, coalesce(s.name, '') AS sku_name, "
                "coalesce(s.base_uom_code, '') AS uom, count(DISTINCT l.receipt_id) AS receipts, "
                "sum(l.quantity) AS received, max(r.posted_at) AS last_received, "
                "coalesce(max(d.inspected), 0) AS inspected, coalesce(max(d.failed), 0) AS failed "
                "FROM l JOIN r ON r.id = l.receipt_id "
                "LEFT JOIN workflow.skus s ON s.tenant_id = :t AND s.id = l.sku_id "
                "LEFT JOIN (SELECT sku_id, sum(quantity) AS inspected, sum(failed_quantity) AS failed "
                "FROM q GROUP BY sku_id) d ON d.sku_id = l.sku_id "
                "GROUP BY l.sku_id, s.sku_code, s.name, s.base_uom_code ORDER BY sum(l.quantity) DESC, 2"
            )
        ]
    inspected, rejected = int(totals["inspected"]), int(totals["rejected"])
    return SupplierSummary(
        bucket=bucket,
        first=span.first,
        last=span.last,
        totals=SupplierTotals(**totals, pass_rate=_rate(inspected - rejected, inspected)),
        trend=trend,
        reasons=[RejectReason.model_validate(r) for r in reasons],
        skus=skus,
    )


# --- ranking: one row per supplier ----------------------------------------------------------------------


class SupplierInsightRow(BaseModel):
    supplier_id: UUID
    code: str
    name: str
    receipts: int
    lines: int
    skus: int
    share: float  # of all receipts in the range, %
    inspected: int
    rejected: int
    pass_rate: float | None
    delivery_days: float | None  # average days between delivery days (None until two different days)
    first_received: datetime
    last_received: datetime
    trend: list[int]  # receipts per period


_RANKING = (
    "SELECT s.id AS supplier_id, s.code, s.name, d.receipts, d.lines, d.skus, d.first_received, "
    "d.last_received, round(100.0 * d.receipts / sum(d.receipts) OVER (), 2) AS share, "
    "coalesce(c.inspected, 0) AS inspected, coalesce(c.rejected, 0) AS rejected, "
    "round(100.0 * (c.inspected - c.rejected) / nullif(c.inspected, 0), 2) AS pass_rate, "
    "CASE WHEN d.days > 1 THEN round(CAST(CAST(d.last_received AT TIME ZONE 'UTC' AS date) "
    "- CAST(d.first_received AT TIME ZONE 'UTC' AS date) AS numeric) / (d.days - 1), 1) END "
    "AS delivery_days "
    "FROM (SELECT r.supplier_id, count(DISTINCT r.id) AS receipts, count(l.receipt_id) AS lines, "
    "count(DISTINCT l.sku_id) AS skus, min(r.posted_at) AS first_received, "
    "max(r.posted_at) AS last_received, "
    "count(DISTINCT CAST(r.posted_at AT TIME ZONE 'UTC' AS date)) AS days "
    "FROM r LEFT JOIN l ON l.receipt_id = r.id GROUP BY r.supplier_id) d "
    "JOIN workflow.suppliers s ON s.tenant_id = :t AND s.id = d.supplier_id "
    "LEFT JOIN (SELECT supplier_id, count(*) AS inspected, count(*) FILTER (WHERE failed_quantity > 0) "
    "AS rejected FROM q GROUP BY supplier_id) c ON c.supplier_id = d.supplier_id"
)
_RANKING_COLUMNS = {
    "supplier": Col("concat_ws(' ', x.code, x.name)"),
    "receipts": Col("x.receipts", "number"),
    "lines": Col("x.lines", "number"),
    "skus": Col("x.skus", "number"),
    "share": Col("x.share", "number"),
    "inspected": Col("x.inspected", "number"),
    "rejected": Col("x.rejected", "number"),
    "pass_rate": Col("x.pass_rate", "number"),
    "delivery_days": Col("x.delivery_days", "number"),
    "last_received": Col("x.last_received", "date"),
}


@router.get("/insights/suppliers", summary="Suppliers ranked by deliveries and quality")
async def supplier_ranking(
    principal: Reader,
    session: Session,
    bucket: BucketQuery = "week",
    date_from: FromQuery = None,
    date_to: ToQuery = None,
    facility_id: FacilityQuery = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[SupplierInsightRow]:
    span = periods(date_from, date_to, bucket)
    params: dict[str, Any] = {}
    ctes = _ctes(principal, span, params, facility_id, None)
    where = ["TRUE", *filters_sql(_RANKING_COLUMNS, filters, params)]
    body = f"{ctes}SELECT x.* FROM ({_RANKING}) x WHERE {' AND '.join(where)}"  # noqa: S608
    total = (await session.execute(text(f"SELECT count(*) FROM ({body}) n"), params)).scalar_one()  # noqa: S608
    order = order_sql(_RANKING_COLUMNS, sort, "x.receipts DESC, x.code")
    found = (
        await session.execute(
            text(f"{body} ORDER BY {order} LIMIT :_l OFFSET :_o"), {**params, "_l": limit, "_o": offset}
        )
    ).mappings()
    rows = [dict(r) for r in found]
    trends: dict[Any, dict[date, int]] = {r["supplier_id"]: {} for r in rows}
    if rows:
        for r in (
            await session.execute(
                text(
                    f"{ctes}SELECT supplier_id, period, count(*) AS receipts FROM r "  # noqa: S608
                    "WHERE supplier_id = ANY(CAST(:_ids AS uuid[])) GROUP BY supplier_id, period"
                ),
                {**params, "_ids": list(trends)},
            )
        ).mappings():
            trends[r["supplier_id"]][r["period"]] = int(r["receipts"])
    items = [
        SupplierInsightRow.model_validate(
            {
                **r,
                "share": float(r["share"] or Decimal(0)),
                "pass_rate": float(r["pass_rate"]) if r["pass_rate"] is not None else None,
                "delivery_days": float(r["delivery_days"]) if r["delivery_days"] is not None else None,
                "trend": span.series(trends[r["supplier_id"]], 0),
            }
        )
        for r in rows
    ]
    return Page[SupplierInsightRow](items=items, total=int(total), limit=limit, offset=offset)
