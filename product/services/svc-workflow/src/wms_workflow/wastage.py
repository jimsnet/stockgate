"""Wastage report: what recipes expected to be wasted against what was really wasted.

Only issue lines that issued something count. A line's expected wastage is its recipe wastage in proportion
to what was issued (half issued → half the expected wastage). Actual wastage is what the operator recorded
afterwards (``PUT /issues/{id}/wastage``); lines without a record are counted as ``unrecorded`` and left
out of the variance and the actual rate, so a missing record does not look like zero waste.

Three views: one row per material, per product and material, or per issue line. Quantities are in the
material's base unit; nothing is summed across materials.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import text
from wms_common.context import Session
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql

from .common import FacilityQuery, LimitQuery, OffsetQuery, Page, Qty, Reader, facilities_sql, scope_sql

router = APIRouter(tags=["reports"])
Group = Literal["material", "product", "line"]

# When the line's material was last issued: the period filter and the line view's date.
_ISSUED_AT = (
    "(SELECT max(c.last_issued_at) FROM workflow.issue_consumptions c "
    "WHERE c.tenant_id = x.tenant_id AND c.issue_id = x.id)"
)
_BASE = (
    "SELECT l.sku_id, coalesce(m.sku_code, '?') AS material, coalesce(m.name, '') AS material_name, "  # noqa: S608
    "coalesce(m.base_uom_code, '') AS uom, x.id AS issue_id, x.number, x.produce_sku_id, "
    "p.sku_code AS product, l.line_no, f.code AS facility, "
    f"{_ISSUED_AT} AS issued_at, l.fulfilled_quantity AS issued, "
    "round(CASE WHEN l.quantity > 0 THEN l.wastage_quantity * l.fulfilled_quantity / l.quantity "
    "ELSE 0 END, 6) AS expected, l.wasted_quantity AS actual, l.wastage_notes AS notes, "
    "l.wastage_recorded_by AS recorded_by, l.wastage_recorded_at AS recorded_at "
    "FROM workflow.issue_lines l "
    "JOIN workflow.issues x ON x.tenant_id = l.tenant_id AND x.id = l.issue_id "
    "JOIN workflow.facilities f ON f.tenant_id = x.tenant_id AND f.id = x.facility_id "
    "LEFT JOIN workflow.skus m ON m.tenant_id = l.tenant_id AND m.id = l.sku_id "
    "LEFT JOIN workflow.skus p ON p.tenant_id = x.tenant_id AND p.id = x.produce_sku_id "
)
_TOTALS = (
    "count(DISTINCT b.issue_id) AS requests, sum(b.issued) AS issued, sum(b.expected) AS expected, "
    "sum(b.actual) AS actual, "
    "sum(b.actual) - sum(b.expected) FILTER (WHERE b.actual IS NOT NULL) AS variance, "
    "round(100 * sum(b.expected) / nullif(sum(b.issued), 0), 2) AS expected_rate, "
    "round(100 * sum(b.actual) / nullif(sum(b.issued) FILTER (WHERE b.actual IS NOT NULL), 0), 2) AS rate, "
    "count(*) FILTER (WHERE b.actual IS NULL) AS unrecorded"
)
_GROUPS: dict[str, str] = {
    "material": "b.sku_id, b.material, b.material_name, b.uom",
    "product": "b.produce_sku_id, b.product, b.sku_id, b.material, b.material_name, b.uom",
}
_LINE = (
    "b.*, 1 AS requests, b.actual - b.expected AS variance, "
    "round(100 * b.expected / nullif(b.issued, 0), 2) AS expected_rate, "
    "round(100 * b.actual / nullif(b.issued, 0), 2) AS rate, "
    "CASE WHEN b.actual IS NULL THEN 1 ELSE 0 END AS unrecorded"
)

_FIGURES = {
    "material": Col("q.material"),
    "uom": Col("q.uom"),
    "issued": Col("q.issued", "number"),
    "expected": Col("q.expected", "number"),
    "actual": Col("q.actual", "number"),
    "variance": Col("q.variance", "number"),
    "expected_rate": Col("q.expected_rate", "number"),
    "rate": Col("q.rate", "number"),
    "unrecorded": Col("q.unrecorded", "number"),
}
_COLUMNS: dict[str, dict[str, Col]] = {
    "material": {**_FIGURES, "requests": Col("q.requests", "number")},
    "product": {"product": Col("q.product"), **_FIGURES, "requests": Col("q.requests", "number")},
    "line": {
        "number": Col("q.number"),
        "product": Col("q.product"),
        "facility": Col("q.facility"),
        "issued_at": Col("q.issued_at", "date"),
        **_FIGURES,
        "notes": Col("q.notes"),
    },
}
_DEFAULT_ORDER = {
    "material": "q.material",
    "product": "q.product NULLS LAST, q.material",
    "line": "q.issued_at DESC NULLS LAST, q.number DESC, q.line_no",
}


class WastageRow(BaseModel):
    material_sku_id: UUID
    material: str
    material_name: str
    uom: str
    product_sku_id: UUID | None = None  # product and line views; None = a request without a product
    product: str | None = None
    issue_id: UUID | None = None  # line view
    number: str | None = None
    line_no: int | None = None
    facility: str | None = None
    issued_at: datetime | None = None
    notes: str | None = None
    recorded_by: str | None = None
    recorded_at: datetime | None = None
    requests: int
    issued: Qty
    expected: Qty  # recipe wastage in proportion to what was issued
    actual: Qty | None  # recorded wastage; None when nothing is recorded yet
    variance: Qty | None  # actual minus expected, over the lines with a record
    expected_rate: float | None  # expected, % of issued
    rate: float | None  # actual, % of what the recorded lines issued
    unrecorded: int  # lines that issued material but have no wastage record


@router.get("/reports/wastage", summary="Expected and actual wastage of issued materials")
async def wastage_report(
    principal: Reader,
    session: Session,
    group: Group = "material",
    facility_id: FacilityQuery = None,
    date_from: Annotated[date | None, Query(alias="from", description="Issued on or after this day")] = None,
    date_to: Annotated[date | None, Query(alias="to", description="Issued on or before this day")] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[WastageRow]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["l.tenant_id = :t", "l.fulfilled_quantity > 0", scope_sql(principal, "f.path", params)]
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    if date_from is not None:
        where.append(f"CAST({_ISSUED_AT} AS date) >= :from")
        params["from"] = date_from
    if date_to is not None:
        where.append(f"CAST({_ISSUED_AT} AS date) <= :to")
        params["to"] = date_to
    base = f"{_BASE}WHERE {' AND '.join(where)}"
    if group == "line":
        inner = f"SELECT {_LINE} FROM ({base}) b"  # noqa: S608
    else:
        keys = _GROUPS[group]
        inner = f"SELECT {keys}, {_TOTALS} FROM ({base}) b GROUP BY {keys}"  # noqa: S608
    columns = _COLUMNS[group]
    outer = ["TRUE", *filters_sql(columns, filters, params)]
    body = f"FROM ({inner}) q WHERE {' AND '.join(outer)}"
    total = (await session.execute(text(f"SELECT count(*) {body}"), params)).scalar_one()  # noqa: S608
    rows = (
        await session.execute(
            text(
                f"SELECT q.* {body} ORDER BY {order_sql(columns, sort, _DEFAULT_ORDER[group])} "  # noqa: S608
                "LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [
        WastageRow.model_validate(
            {
                **{k: v for k, v in r.items() if k in WastageRow.model_fields},
                "material_sku_id": r["sku_id"],
                "product_sku_id": r.get("produce_sku_id"),
                "expected_rate": float(r["expected_rate"]) if r["expected_rate"] is not None else None,
                "rate": float(r["rate"]) if r["rate"] is not None else None,
            }
        )
        for r in rows
    ]
    return Page[WastageRow](items=items, total=int(total), limit=limit, offset=offset)
