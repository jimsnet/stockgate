"""Production insights: what each product consumed and wasted over time.

Counts issue lines that issued something, in the period the request last issued material (as the wastage
report does). A request belongs to the product its recipe makes; requests without one are grouped as "no
product". Expected wastage is the recipe's, in proportion to what was issued; actual is what the operator
recorded. Rates are per line (% of what that line issued), so they compare across materials and units;
averages are over lines, and the actual rate only over lines with a record. Quantities are per material in
its unit (one product's ``materials``), and the made and planned quantities per product in its unit.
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

_OVER = "b.actual IS NOT NULL AND b.actual > b.expected"


def _num(value: Any) -> float | None:
    return float(value) if value is not None else None


def _base(
    principal: Principal,
    span: Periods,
    params: dict[str, Any],
    facility_id: list[UUID] | None,
    product_id: UUID | None,
    no_product: bool,
) -> str:
    """``b``: the issue lines counted, one row each, with their period and rates."""
    params["t"] = principal.tenant_id
    span.params(params)
    where = [
        "l.tenant_id = :t",
        "l.fulfilled_quantity > 0",
        "c.issued_at >= :_start",
        "c.issued_at < :_end",
        scope_sql(principal, "f.path", params),
    ]
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if no_product:
        where.append("x.produce_sku_id IS NULL")
    elif product_id is not None:
        where.append("x.produce_sku_id = :product")
        params["product"] = product_id
    return (
        "WITH b AS (SELECT x.id AS issue_id, x.produce_sku_id, l.sku_id, l.fulfilled_quantity AS issued, "  # noqa: S608
        "round(l.wastage_quantity * l.fulfilled_quantity / l.quantity, 6) AS expected, "
        "l.wasted_quantity AS actual, 100.0 * l.wastage_quantity / l.quantity AS expected_rate, "
        "100.0 * l.wasted_quantity / l.fulfilled_quantity AS actual_rate, c.issued_at, "
        f"{period_sql('c.issued_at')} AS period "
        "FROM workflow.issue_lines l "
        "JOIN workflow.issues x ON x.tenant_id = l.tenant_id AND x.id = l.issue_id "
        "JOIN workflow.facilities f ON f.tenant_id = x.tenant_id AND f.id = x.facility_id "
        "JOIN (SELECT issue_id, max(last_issued_at) AS issued_at FROM workflow.issue_consumptions "
        "WHERE tenant_id = :t GROUP BY issue_id) c ON c.issue_id = x.id "
        f"WHERE {' AND '.join(where)}), "
        "r AS (SELECT DISTINCT b.issue_id, b.produce_sku_id, b.period FROM b), "
        "o AS (SELECT r.issue_id, x.produce_quantity AS planned, (SELECT sum(q.quantity) "
        "FROM workflow.issue_outputs q WHERE q.tenant_id = :t AND q.issue_id = r.issue_id) AS made "
        "FROM r JOIN workflow.issues x ON x.tenant_id = :t AND x.id = r.issue_id) "
    )


_FIGURES = (
    "count(DISTINCT b.issue_id) AS requests, count(*) AS lines, count(b.actual) AS recorded, "
    f"count(*) FILTER (WHERE {_OVER}) AS over_expected, "
    "round(avg(b.expected_rate), 2) AS expected_rate, round(avg(b.actual_rate), 2) AS actual_rate"
)


# --- summary --------------------------------------------------------------------------------------------


class ProductionTotals(BaseModel):
    requests: int
    products: int
    materials: int
    lines: int
    recorded: int  # lines with actual wastage recorded
    over_expected: int  # recorded lines that wasted more than the recipe expects
    expected_rate: float | None  # average over lines, % of what each line issued
    actual_rate: float | None  # average over recorded lines


class ProductionPeriod(BaseModel):
    period: date
    requests: int
    lines: int
    recorded: int
    over_expected: int
    expected_rate: float | None
    actual_rate: float | None


class MaterialWaste(BaseModel):
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom: str
    requests: int
    lines: int
    recorded: int
    over_expected: int
    issued: Qty
    expected: Qty
    actual: Qty | None  # over the recorded lines
    expected_rate: float | None
    actual_rate: float | None
    gap: float | None  # actual minus expected rate, percentage points


class ProductRef(BaseModel):
    sku_id: UUID | None
    sku_code: str | None
    sku_name: str | None
    uom: str | None
    planned: Qty | None
    made: Qty | None


class ProductionSummary(BaseModel):
    bucket: str
    first: date
    last: date
    totals: ProductionTotals
    trend: list[ProductionPeriod]
    over_plan: list[MaterialWaste]  # materials wasted most above their recipes, at most 8
    materials: list[MaterialWaste] | None  # every material of one product
    product: ProductRef | None


_MATERIALS = (
    "SELECT b.sku_id, coalesce(m.sku_code, '?') AS sku_code, coalesce(m.name, '') AS sku_name, "  # noqa: S608
    f"coalesce(m.base_uom_code, '') AS uom, {_FIGURES}, sum(b.issued) AS issued, "
    "sum(b.expected) AS expected, sum(b.actual) AS actual, "
    "round(avg(b.actual_rate) - avg(b.expected_rate) FILTER (WHERE b.actual IS NOT NULL), 2) AS gap "
    "FROM b LEFT JOIN workflow.skus m ON m.tenant_id = :t AND m.id = b.sku_id "
    "GROUP BY b.sku_id, m.sku_code, m.name, m.base_uom_code"
)


def _material(r: Any) -> MaterialWaste:
    return MaterialWaste.model_validate(
        {
            **r,
            "expected_rate": _num(r["expected_rate"]),
            "actual_rate": _num(r["actual_rate"]),
            "gap": _num(r["gap"]),
        }
    )


@router.get("/insights/production/summary", summary="Consumption and wastage of materials over time")
async def production_summary(
    principal: Reader,
    session: Session,
    bucket: BucketQuery = "week",
    date_from: FromQuery = None,
    date_to: ToQuery = None,
    facility_id: FacilityQuery = None,
    product_id: UUID | None = None,
    no_product: bool = False,
) -> ProductionSummary:
    span = periods(date_from, date_to, bucket)
    params: dict[str, Any] = {}
    ctes = _base(principal, span, params, facility_id, product_id, no_product)

    async def rows(select: str) -> list[dict[str, Any]]:
        return [dict(r) for r in (await session.execute(text(ctes + select), params)).mappings()]

    [totals] = await rows(
        f"SELECT {_FIGURES}, count(DISTINCT b.produce_sku_id) AS products, "  # noqa: S608
        "count(DISTINCT b.sku_id) AS materials FROM b"
    )
    per_period = {
        r["period"]: r
        for r in await rows(f"SELECT b.period, {_FIGURES} FROM b GROUP BY b.period")  # noqa: S608
    }
    trend = []
    for start in span.starts:
        got = per_period.get(start, {})
        trend.append(
            ProductionPeriod(
                period=start,
                requests=int(got.get("requests", 0)),
                lines=int(got.get("lines", 0)),
                recorded=int(got.get("recorded", 0)),
                over_expected=int(got.get("over_expected", 0)),
                expected_rate=_num(got.get("expected_rate")),
                actual_rate=_num(got.get("actual_rate")),
            )
        )
    over_plan = [
        _material(r)
        for r in await rows(
            f"SELECT * FROM ({_MATERIALS}) g WHERE g.gap > 0 ORDER BY g.gap DESC, g.sku_code LIMIT 8"  # noqa: S608
        )
    ]
    materials, product = None, None
    if product_id is not None or no_product:
        materials = [
            _material(r)
            for r in await rows(f"SELECT * FROM ({_MATERIALS}) g ORDER BY g.sku_code")  # noqa: S608
        ]
        [made] = await rows("SELECT sum(o.planned) AS planned, sum(o.made) AS made FROM o")
        ref: dict[str, Any] = {"sku_id": None, "sku_code": None, "sku_name": None, "uom": None}
        if product_id is not None:
            found = (
                (
                    await session.execute(
                        text(
                            "SELECT id AS sku_id, sku_code, name AS sku_name, base_uom_code AS uom "
                            "FROM workflow.skus WHERE tenant_id = :t AND id = :product"
                        ),
                        params,
                    )
                )
                .mappings()
                .one_or_none()
            )
            ref = dict(found) if found is not None else {**ref, "sku_id": product_id}
        product = ProductRef.model_validate({**ref, **made})
    return ProductionSummary(
        bucket=bucket,
        first=span.first,
        last=span.last,
        totals=ProductionTotals.model_validate(
            {
                **totals,
                "expected_rate": _num(totals["expected_rate"]),
                "actual_rate": _num(totals["actual_rate"]),
            }
        ),
        trend=trend,
        over_plan=over_plan,
        materials=materials,
        product=product,
    )


# --- ranking: one row per product -----------------------------------------------------------------------


class ProductInsightRow(BaseModel):
    product_id: UUID | None  # None: requests without a recipe product
    sku_code: str | None
    sku_name: str | None
    uom: str | None
    requests: int
    planned: Qty | None
    made: Qty | None
    materials: int
    lines: int
    recorded: int
    over_expected: int
    expected_rate: float | None
    actual_rate: float | None
    gap: float | None
    last_issued: datetime
    trend: list[int]  # requests per period


_RANKING = (
    "SELECT g.*, p.sku_code, p.name AS sku_name, p.base_uom_code AS uom, m.planned, m.made "  # noqa: S608
    f"FROM (SELECT b.produce_sku_id AS product_id, {_FIGURES}, count(DISTINCT b.sku_id) AS materials, "
    "round(avg(b.actual_rate) - avg(b.expected_rate) FILTER (WHERE b.actual IS NOT NULL), 2) AS gap, "
    "max(b.issued_at) AS last_issued FROM b GROUP BY b.produce_sku_id) g "
    "LEFT JOIN workflow.skus p ON p.tenant_id = :t AND p.id = g.product_id "
    "LEFT JOIN (SELECT r.produce_sku_id, sum(o.planned) AS planned, sum(o.made) AS made "
    "FROM r JOIN o ON o.issue_id = r.issue_id GROUP BY r.produce_sku_id) m "
    "ON m.produce_sku_id IS NOT DISTINCT FROM g.product_id"
)
_RANKING_COLUMNS = {
    "product": Col("concat_ws(' ', x.sku_code, x.sku_name)"),
    "requests": Col("x.requests", "number"),
    "planned": Col("x.planned", "number"),
    "made": Col("x.made", "number"),
    "materials": Col("x.materials", "number"),
    "lines": Col("x.lines", "number"),
    "recorded": Col("x.recorded", "number"),
    "over_expected": Col("x.over_expected", "number"),
    "expected_rate": Col("x.expected_rate", "number"),
    "actual_rate": Col("x.actual_rate", "number"),
    "gap": Col("x.gap", "number"),
    "last_issued": Col("x.last_issued", "date"),
}


@router.get("/insights/production", summary="Products ranked by what they consumed and wasted")
async def production_ranking(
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
) -> Page[ProductInsightRow]:
    span = periods(date_from, date_to, bucket)
    params: dict[str, Any] = {}
    ctes = _base(principal, span, params, facility_id, None, False)
    where = ["TRUE", *filters_sql(_RANKING_COLUMNS, filters, params)]
    body = f"{ctes}SELECT x.* FROM ({_RANKING}) x WHERE {' AND '.join(where)}"  # noqa: S608
    total = (await session.execute(text(f"SELECT count(*) FROM ({body}) n"), params)).scalar_one()  # noqa: S608
    order = order_sql(_RANKING_COLUMNS, sort, "x.requests DESC, x.sku_code NULLS LAST")
    found = await session.execute(
        text(f"{body} ORDER BY {order} LIMIT :_l OFFSET :_o"), {**params, "_l": limit, "_o": offset}
    )
    rows = [dict(r) for r in found.mappings()]
    trends: dict[Any, dict[date, int]] = {r["product_id"]: {} for r in rows}
    if rows:
        per = await session.execute(
            text(f"{ctes}SELECT produce_sku_id, period, count(*) AS requests FROM r GROUP BY 1, 2"),  # noqa: S608
            params,
        )
        for r in per.mappings():
            if r["produce_sku_id"] in trends:
                trends[r["produce_sku_id"]][r["period"]] = int(r["requests"])
    items = [
        ProductInsightRow.model_validate(
            {
                **r,
                "planned": r["planned"] if r["product_id"] is not None else None,
                "made": r["made"] if r["made"] is not None else (Decimal(0) if r["product_id"] else None),
                "expected_rate": _num(r["expected_rate"]),
                "actual_rate": _num(r["actual_rate"]),
                "gap": _num(r["gap"]),
                "trend": span.series(trends[r["product_id"]], 0),
            }
        )
        for r in rows
    ]
    return Page[ProductInsightRow](items=items, total=int(total), limit=limit, offset=offset)
