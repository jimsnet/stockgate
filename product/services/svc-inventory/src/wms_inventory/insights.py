"""SKU insights: how stock comes in, goes out and how much is left, over time. From the ledger.

Flows count ledger entries in the range: received (receipt and production in), consumed (consumption out),
rejected (into QC-failed), moved in and out (transfers) and adjusted (net). QC passes and serializing move
stock within a position and are left out. The stock level at the end of a period is the signed sum of every
entry up to then, which equals the holdings (in-transit stock is in neither).

Totals and the trend count movements (transactions), which compare across SKUs; quantities are per SKU in
its unit. All limited to the caller's facilities.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.periods import BucketQuery, FromQuery, Periods, ToQuery, period_sql, periods

from .common import LimitQuery, OffsetQuery, Page, Qty, Reader, scope_sql, subtrees_sql
from .stock import FacilityQuery

router = APIRouter(tags=["insights"])

ZERO = Decimal(0)
_SIGNED = "CASE e.direction WHEN 'in' THEN e.quantity ELSE -e.quantity END"
_RECEIVED = "e.kind IN ('receipt', 'production') AND e.direction = 'in'"
_CONSUMED = "e.kind = 'consumption' AND e.direction = 'out'"
_REJECTED = "e.kind = 'qc_fail' AND e.direction = 'in'"
_MOVED_IN = "e.kind = 'transfer_in' AND e.direction = 'in'"
_MOVED_OUT = "e.kind = 'transfer_out' AND e.direction = 'out'"
_FLOWS = (
    f"coalesce(sum(e.quantity) FILTER (WHERE {_RECEIVED}), 0) AS received, "
    f"coalesce(sum(e.quantity) FILTER (WHERE {_CONSUMED}), 0) AS consumed, "
    f"coalesce(sum(e.quantity) FILTER (WHERE {_REJECTED}), 0) AS rejected, "
    f"coalesce(sum(e.quantity) FILTER (WHERE {_MOVED_IN}), 0) AS moved_in, "
    f"coalesce(sum(e.quantity) FILTER (WHERE {_MOVED_OUT}), 0) AS moved_out, "
    f"coalesce(sum({_SIGNED}) FILTER (WHERE e.kind = 'adjustment'), 0) AS adjusted"
)
_COUNTS = (
    f"count(DISTINCT e.transaction_id) FILTER (WHERE {_RECEIVED}) AS receipts, "
    f"count(DISTINCT e.transaction_id) FILTER (WHERE {_CONSUMED}) AS consumptions, "
    f"count(DISTINCT e.transaction_id) FILTER (WHERE {_REJECTED}) AS rejections, "
    f"count(DISTINCT e.transaction_id) FILTER (WHERE {_MOVED_OUT}) AS transfers, "
    "count(DISTINCT e.transaction_id) FILTER (WHERE e.kind = 'adjustment') AS adjustments"
)


def _scope(principal: Principal, params: dict[str, Any], facility_id: list[UUID] | None) -> str:
    """Condition on ``f`` (the facility of the row). Binds ``:t``."""
    params["t"] = principal.tenant_id
    where = [scope_sql(principal, "f.path", params)]
    if facility_id:
        where.append(subtrees_sql("f.path", params, facility_id, "inventory.facilities"))
    return " AND ".join(where)


def _ledger(scope: str) -> str:
    return (
        "FROM inventory.ledger_entries e JOIN inventory.facilities f "  # noqa: S608
        f"ON f.tenant_id = e.tenant_id AND f.id = e.facility_id WHERE e.tenant_id = :t AND {scope} "
    )


async def _levels(
    session: AsyncSession, span: Periods, scope: str, params: dict[str, Any], sku_ids: list[Any]
) -> dict[Any, list[Decimal]]:
    """Stock of each SKU at the end of every period."""
    opening: dict[Any, Decimal] = {s: ZERO for s in sku_ids}
    changes: dict[Any, dict[date, Decimal]] = {s: {} for s in sku_ids}
    rows = await session.execute(
        text(
            f"SELECT e.sku_id, CASE WHEN e.occurred_at < :_start THEN NULL "  # noqa: S608
            f"ELSE {period_sql('e.occurred_at')} END AS period, sum({_SIGNED}) AS net "
            f"{_ledger(scope)}AND e.sku_id = ANY(CAST(:_skus AS uuid[])) AND e.occurred_at < :_end "
            "GROUP BY 1, 2"
        ),
        {**params, "_skus": sku_ids},
    )
    for r in rows.mappings():
        if r["period"] is None:
            opening[r["sku_id"]] = Decimal(r["net"])
        else:
            changes[r["sku_id"]][r["period"]] = Decimal(r["net"])
    return {s: span.running(opening[s], changes[s]) for s in sku_ids}


# --- summary: figures and the trend --------------------------------------------------------------------


class SkuTotals(BaseModel):
    skus_in_stock: int
    skus_moved: int  # received or consumed in the range
    idle_skus: int  # in stock, but nothing received or consumed in the range
    pending_qc_skus: int
    expiring_soon: int  # stock items with stock that expire within 30 days
    expired: int  # stock items with stock past their expiry date
    receipts: int
    consumptions: int
    rejections: int
    transfers: int
    adjustments: int


class SkuPeriod(BaseModel):
    period: date
    receipts: int
    consumptions: int
    rejections: int
    transfers: int
    adjustments: int
    # one SKU only, in its unit
    received: Qty | None = None
    consumed: Qty | None = None
    rejected: Qty | None = None
    moved_in: Qty | None = None
    moved_out: Qty | None = None
    adjusted: Qty | None = None
    on_hand: Qty | None = None


class SkuRef(BaseModel):
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom: str


class SkuSummary(BaseModel):
    bucket: str
    first: date
    last: date
    totals: SkuTotals
    trend: list[SkuPeriod]
    sku: SkuRef | None


@router.get("/insights/skus/summary", summary="Stock movements over time, for all SKUs or one")
async def sku_summary(
    principal: Reader,
    session: Session,
    bucket: BucketQuery = "week",
    date_from: FromQuery = None,
    date_to: ToQuery = None,
    facility_id: FacilityQuery = None,
    sku_id: UUID | None = None,
) -> SkuSummary:
    span = periods(date_from, date_to, bucket)
    params: dict[str, Any] = {}
    scope = _scope(principal, params, facility_id)
    span.params(params)
    today = datetime.now(UTC).date()
    params.update(_today=today, _soon=today + timedelta(days=30))
    one = ""
    if sku_id is not None:
        one = "AND e.sku_id = :sku "
        params["sku"] = sku_id
    in_range = f"{_ledger(scope)}{one}AND e.occurred_at >= :_start AND e.occurred_at < :_end"
    stock_one = "AND h.sku_id = :sku " if sku_id is not None else ""
    totals = (
        (
            await session.execute(
                text(
                    f"WITH s AS (SELECT h.sku_id, sum(h.quantity) AS on_hand, "  # noqa: S608
                    "sum(h.quantity) FILTER (WHERE h.qc_status = 'pending') AS pending "
                    "FROM inventory.holdings h JOIN inventory.facilities f ON f.tenant_id = h.tenant_id "
                    f"AND f.id = h.facility_id WHERE h.tenant_id = :t AND {scope} {stock_one}"
                    "AND h.quantity > 0 GROUP BY h.sku_id), "
                    f"m AS (SELECT DISTINCT e.sku_id {in_range} AND ({_RECEIVED} OR {_CONSUMED})), "
                    "x AS (SELECT i.expiry_date FROM inventory.holdings h "
                    "JOIN inventory.stock_items i ON i.tenant_id = h.tenant_id AND i.id = h.stock_item_id "
                    "JOIN inventory.facilities f ON f.tenant_id = h.tenant_id AND f.id = h.facility_id "
                    f"WHERE h.tenant_id = :t AND {scope} {stock_one}AND h.quantity > 0 "
                    "AND i.expiry_date IS NOT NULL GROUP BY i.id, i.expiry_date) "
                    "SELECT (SELECT count(*) FROM s) AS skus_in_stock, "
                    "(SELECT count(*) FROM m) AS skus_moved, "
                    "(SELECT count(*) FROM s WHERE s.sku_id NOT IN (SELECT sku_id FROM m)) AS idle_skus, "
                    "(SELECT count(*) FROM s WHERE s.pending > 0) AS pending_qc_skus, "
                    "(SELECT count(*) FROM x WHERE expiry_date >= :_today AND expiry_date <= :_soon) "
                    "AS expiring_soon, (SELECT count(*) FROM x WHERE expiry_date < :_today) AS expired, "
                    f"c.* FROM (SELECT {_COUNTS} {in_range}) c"
                ),
                params,
            )
        )
        .mappings()
        .one()
    )
    flows = "" if sku_id is None else f", {_FLOWS}"
    per_period = {
        r["period"]: dict(r)
        for r in (
            await session.execute(
                text(
                    f"SELECT {period_sql('e.occurred_at')} AS period, {_COUNTS}{flows} {in_range} GROUP BY 1"
                ),
                params,
            )
        ).mappings()
    }
    ref, levels = None, None
    if sku_id is not None:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT id AS sku_id, sku_code, name AS sku_name, base_uom_code AS uom "
                        "FROM inventory.skus WHERE tenant_id = :t AND id = :sku"
                    ),
                    params,
                )
            )
            .mappings()
            .one_or_none()
        )
        ref = SkuRef.model_validate(dict(row)) if row is not None else None
        levels = (await _levels(session, span, scope, params, [sku_id]))[sku_id]
    counts = ("receipts", "consumptions", "rejections", "transfers", "adjustments")
    quantities = ("received", "consumed", "rejected", "moved_in", "moved_out", "adjusted")
    trend = []
    for n, start in enumerate(span.starts):
        got = per_period.get(start, {})
        values: dict[str, Any] = {k: int(got.get(k, 0)) for k in counts}
        if levels is not None:
            values.update({k: got.get(k, ZERO) for k in quantities}, on_hand=levels[n])
        trend.append(SkuPeriod(period=start, **values))
    return SkuSummary(
        bucket=bucket,
        first=span.first,
        last=span.last,
        totals=SkuTotals.model_validate(dict(totals)),
        trend=trend,
        sku=ref,
    )


# --- ranking: one row per SKU ---------------------------------------------------------------------------


class SkuInsightRow(BaseModel):
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom: str
    on_hand: Qty
    available: Qty
    pending_qc: Qty
    received: Qty
    consumed: Qty
    rejected: Qty
    reject_rate: float | None  # rejected, % of received
    net_change: Qty  # every movement in the range, in minus out
    daily_use: Qty  # consumed per day of the range
    days_of_cover: float | None  # available stock at that rate of use
    last_movement: datetime | None
    trend: list[Qty]  # stock at the end of each period


_RANKING_COLUMNS = {
    "sku": Col("concat_ws(' ', x.sku_code, x.sku_name)"),
    "on_hand": Col("x.on_hand", "number"),
    "available": Col("x.available", "number"),
    "received": Col("x.received", "number"),
    "consumed": Col("x.consumed", "number"),
    "rejected": Col("x.rejected", "number"),
    "reject_rate": Col("x.reject_rate", "number"),
    "net_change": Col("x.net_change", "number"),
    "daily_use": Col("x.daily_use", "number"),
    "days_of_cover": Col("x.days_of_cover", "number"),
    "last_movement": Col("x.last_movement", "date"),
}


@router.get("/insights/skus", summary="SKUs with their stock, flows and rate of use")
async def sku_ranking(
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
) -> Page[SkuInsightRow]:
    span = periods(date_from, date_to, bucket)
    params: dict[str, Any] = {"_days": span.days}
    scope = _scope(principal, params, facility_id)
    span.params(params)
    inner = (
        "SELECT k.id AS sku_id, k.sku_code, k.name AS sku_name, k.base_uom_code AS uom, "  # noqa: S608
        "coalesce(b.on_hand, 0) AS on_hand, coalesce(b.available, 0) AS available, "
        "coalesce(b.pending_qc, 0) AS pending_qc, coalesce(m.received, 0) AS received, "
        "coalesce(m.consumed, 0) AS consumed, coalesce(m.rejected, 0) AS rejected, "
        "round(100 * m.rejected / nullif(m.received, 0), 2) AS reject_rate, "
        "coalesce(m.net, 0) AS net_change, round(coalesce(m.consumed, 0) / :_days, 6) AS daily_use, "
        "round(coalesce(b.available, 0) / nullif(m.consumed / :_days, 0), 1) AS days_of_cover, "
        "a.last_movement "
        "FROM inventory.skus k "
        "LEFT JOIN (SELECT b.sku_id, sum(b.on_hand) AS on_hand, sum(b.available) AS available, "
        "sum(b.pending_qc) AS pending_qc FROM inventory.balances b JOIN inventory.facilities f "
        f"ON f.tenant_id = b.tenant_id AND f.id = b.facility_id WHERE b.tenant_id = :t AND {scope} "
        "GROUP BY b.sku_id) b ON b.sku_id = k.id "
        f"LEFT JOIN (SELECT e.sku_id, {_FLOWS}, sum({_SIGNED}) AS net {_ledger(scope)}"
        "AND e.occurred_at >= :_start AND e.occurred_at < :_end GROUP BY e.sku_id) m ON m.sku_id = k.id "
        f"LEFT JOIN (SELECT e.sku_id, max(e.occurred_at) AS last_movement {_ledger(scope)}"
        "GROUP BY e.sku_id) a ON a.sku_id = k.id "
        "WHERE k.tenant_id = :t AND (b.on_hand > 0 OR m.sku_id IS NOT NULL)"
    )
    where = ["TRUE", *filters_sql(_RANKING_COLUMNS, filters, params)]
    body = f"SELECT x.* FROM ({inner}) x WHERE {' AND '.join(where)}"  # noqa: S608
    total = (await session.execute(text(f"SELECT count(*) FROM ({body}) n"), params)).scalar_one()  # noqa: S608
    order = order_sql(_RANKING_COLUMNS, sort, "x.consumed DESC, x.on_hand DESC, x.sku_code")
    found = await session.execute(
        text(f"{body} ORDER BY {order} LIMIT :_l OFFSET :_o"), {**params, "_l": limit, "_o": offset}
    )
    rows = [dict(r) for r in found.mappings()]
    levels = await _levels(session, span, scope, params, [r["sku_id"] for r in rows]) if rows else {}
    items = [
        SkuInsightRow.model_validate(
            {
                **r,
                "reject_rate": float(r["reject_rate"]) if r["reject_rate"] is not None else None,
                "days_of_cover": float(r["days_of_cover"]) if r["days_of_cover"] is not None else None,
                "trend": levels[r["sku_id"]],
            }
        )
        for r in rows
    ]
    return Page[SkuInsightRow](items=items, total=int(total), limit=limit, offset=offset)
