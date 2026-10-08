"""Facility insights: what each facility holds and how busy it is, over time. From the ledger and holdings.

Facilities form a tree; a facility's figures include everything below it. The ranking lists one level at a
time: the top-level facilities, or the children of ``parent_id``. Movements are ledger transactions of the
kinds counted by SKU insights (receipts and production, consumption, QC rejections, transfers in and out,
adjustments); a transfer within one facility counts as one out and one in. Holdings are counted in SKUs and
stock items (lots, groups, units), never summed across SKUs. All limited to the caller's facilities.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.context import Session
from wms_common.errors import NotFound
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.periods import BucketQuery, FromQuery, ToQuery, period_sql, periods

from .common import LimitQuery, OffsetQuery, Page, Reader, scope_sql
from .insights import _CONSUMED, _MOVED_IN, _MOVED_OUT, _RECEIVED, _REJECTED, _scope
from .stock import FacilityQuery

router = APIRouter(tags=["insights"])

_ADJUSTED = "e.kind = 'adjustment'"
_MOVES = (
    f"(({_RECEIVED}) OR ({_CONSUMED}) OR ({_REJECTED}) OR ({_MOVED_IN}) OR ({_MOVED_OUT}) OR {_ADJUSTED})"
)
_COUNTS = (
    f"count(DISTINCT e.transaction_id) FILTER (WHERE {_RECEIVED}) AS receipts, "
    f"count(DISTINCT e.transaction_id) FILTER (WHERE {_CONSUMED}) AS consumptions, "
    f"count(DISTINCT e.transaction_id) FILTER (WHERE {_REJECTED}) AS rejections, "
    f"count(DISTINCT e.transaction_id) FILTER (WHERE {_MOVED_IN}) AS transfers_in, "
    f"count(DISTINCT e.transaction_id) FILTER (WHERE {_MOVED_OUT}) AS transfers_out, "
    f"count(DISTINCT e.transaction_id) FILTER (WHERE {_ADJUSTED}) AS adjustments, "
    f"count(DISTINCT e.transaction_id) FILTER (WHERE {_MOVES}) AS movements"
)
_HELD = (
    "count(DISTINCT h.sku_id) AS skus, count(DISTINCT h.stock_item_id) AS items, "
    "count(DISTINCT h.stock_item_id) FILTER (WHERE h.qc_status = 'pending') AS pending_items, "
    "count(DISTINCT h.stock_item_id) FILTER (WHERE h.qc_status = 'failed') AS failed_items, "
    "count(DISTINCT h.stock_item_id) FILTER (WHERE i.expiry_date >= :_today AND i.expiry_date <= :_soon) "
    "AS expiring_soon, count(DISTINCT h.stock_item_id) FILTER (WHERE i.expiry_date < :_today) AS expired"
)
_COUNT_KEYS = ("receipts", "consumptions", "rejections", "transfers_in", "transfers_out", "adjustments")
_HELD_KEYS = ("skus", "items", "pending_items", "failed_items", "expiring_soon", "expired")
# rows of ``c`` (one level of facilities) own the rows whose facility ``f`` is them or below them
_UNDER = "JOIN c ON (f.path = c.path OR left(f.path, length(c.path) + 1) = c.path || '.') "


def _holdings(scope: str, per_level: bool = False) -> str:
    return (
        "FROM inventory.holdings h JOIN inventory.facilities f "  # noqa: S608
        "ON f.tenant_id = h.tenant_id AND f.id = h.facility_id "
        f"{_UNDER if per_level else ''}"
        "JOIN inventory.stock_items i ON i.tenant_id = h.tenant_id AND i.id = h.stock_item_id "
        f"WHERE h.tenant_id = :t AND h.quantity > 0 AND {scope} "
    )


def _entries(scope: str, per_level: bool = False, in_range: bool = True) -> str:
    when = "AND e.occurred_at >= :_start AND e.occurred_at < :_end " if in_range else ""
    return (
        "FROM inventory.ledger_entries e JOIN inventory.facilities f "  # noqa: S608
        f"ON f.tenant_id = e.tenant_id AND f.id = e.facility_id {_UNDER if per_level else ''}"
        f"WHERE e.tenant_id = :t AND {scope} {when}"
    )


def _level(params: dict[str, Any], parent: dict[str, Any] | None) -> str:
    """``c``: the top-level facilities, or the children of ``parent``."""
    if parent is None:
        cond = "strpos(c.path, '.') = 0"
    else:
        params["_ppath"] = parent["path"]
        cond = (
            "left(c.path, length(:_ppath) + 1) = :_ppath || '.' "
            "AND strpos(substr(c.path, length(:_ppath) + 2), '.') = 0"
        )
    return (
        "WITH c AS (SELECT c.id, c.code, c.name, c.type, c.path FROM inventory.facilities c "  # noqa: S608
        f"WHERE c.tenant_id = :t AND {cond}) "
    )


async def _facility(session: AsyncSession, tenant: Any, facility_id: UUID) -> dict[str, Any]:
    row = (
        (
            await session.execute(
                text(
                    "SELECT id AS facility_id, code, name, type, path FROM inventory.facilities "
                    "WHERE tenant_id = :t AND id = :f"
                ),
                {"t": tenant, "f": facility_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise NotFound("No such facility", code="FACILITY_NOT_FOUND")
    return dict(row)


def _dates(params: dict[str, Any]) -> None:
    today = datetime.now(UTC).date()
    params.update(_today=today, _soon=today + timedelta(days=30))


class FacilityRef(BaseModel):
    facility_id: UUID
    code: str
    name: str
    type: str


# --- summary --------------------------------------------------------------------------------------------


class FacilityTotals(BaseModel):
    skus: int  # SKUs held
    items: int  # stock items (lots, groups, units) held
    pending_items: int
    failed_items: int
    expiring_soon: int  # within 30 days
    expired: int
    receipts: int
    consumptions: int
    rejections: int
    transfers_in: int
    transfers_out: int
    adjustments: int
    movements: int


class FacilityPeriod(BaseModel):
    period: date
    receipts: int
    consumptions: int
    rejections: int
    transfers_in: int
    transfers_out: int
    adjustments: int


class FacilitySeries(BaseModel):
    facility_id: UUID
    code: str
    name: str
    movements: list[int]  # per period


class FacilitySummary(BaseModel):
    bucket: str
    first: date
    last: date
    totals: FacilityTotals
    trend: list[FacilityPeriod]
    busiest: list[FacilitySeries]  # the level below the focus with the most movements, at most 6
    focus: FacilityRef | None
    trail: list[FacilityRef]  # the focus's ancestors, top first


@router.get("/insights/facilities/summary", summary="Holdings and movements of facilities over time")
async def facility_summary(
    principal: Reader,
    session: Session,
    bucket: BucketQuery = "week",
    date_from: FromQuery = None,
    date_to: ToQuery = None,
    facility_id: FacilityQuery = None,
    focus_id: UUID | None = None,
) -> FacilitySummary:
    span = periods(date_from, date_to, bucket)
    params: dict[str, Any] = {}
    scope = _scope(principal, params, facility_id)
    span.params(params)
    _dates(params)
    focus = await _facility(session, principal.tenant_id, focus_id) if focus_id is not None else None
    if focus is not None:
        params["_fpath"] = focus["path"]
        scope += " AND (f.path = :_fpath OR left(f.path, length(:_fpath) + 1) = :_fpath || '.')"

    async def rows(sql: str) -> list[dict[str, Any]]:
        return [dict(r) for r in (await session.execute(text(sql), params)).mappings()]

    [held] = await rows(f"SELECT {_HELD} {_holdings(scope)}")
    [moved] = await rows(f"SELECT {_COUNTS} {_entries(scope)}")
    per_period = {
        r["period"]: r
        for r in await rows(
            f"SELECT {period_sql('e.occurred_at')} AS period, {_COUNTS} {_entries(scope)}GROUP BY 1"
        )
    }
    trend = [
        FacilityPeriod(period=start, **{k: int(per_period.get(start, {}).get(k, 0)) for k in _COUNT_KEYS})
        for start in span.starts
    ]
    series: dict[Any, dict[str, Any]] = {}
    for r in await rows(
        f"{_level(params, focus)}SELECT c.id, c.code, c.name, {period_sql('e.occurred_at')} AS period, "
        f"count(DISTINCT e.transaction_id) AS movements {_entries(scope, per_level=True)}AND {_MOVES} "
        "GROUP BY c.id, c.code, c.name, 4"
    ):
        s = series.setdefault(
            r["id"], {"facility_id": r["id"], "code": r["code"], "name": r["name"], "by": {}}
        )
        s["by"][r["period"]] = int(r["movements"])
    busiest = sorted(series.values(), key=lambda s: (-sum(s["by"].values()), s["code"]))[:6]
    trail: list[FacilityRef] = []
    if focus is not None:
        codes = focus["path"].split(".")[:-1]
        params["_paths"] = [".".join(codes[: n + 1]) for n in range(len(codes))]
        trail = [
            FacilityRef.model_validate(r)
            for r in await rows(
                "SELECT id AS facility_id, code, name, type FROM inventory.facilities "
                "WHERE tenant_id = :t AND path = ANY(CAST(:_paths AS text[])) ORDER BY length(path)"
            )
        ]
    return FacilitySummary(
        bucket=bucket,
        first=span.first,
        last=span.last,
        totals=FacilityTotals.model_validate({**held, **moved}),
        trend=trend,
        busiest=[
            FacilitySeries(
                facility_id=s["facility_id"],
                code=s["code"],
                name=s["name"],
                movements=span.series(s["by"], 0),
            )
            for s in busiest
        ],
        focus=FacilityRef.model_validate(focus) if focus is not None else None,
        trail=trail,
    )


# --- ranking: one level of the tree ---------------------------------------------------------------------


class FacilityInsightRow(BaseModel):
    facility_id: UUID
    code: str
    name: str
    type: str
    children: int  # facilities directly below
    skus: int
    items: int
    pending_items: int
    failed_items: int
    expiring_soon: int
    expired: int
    receipts: int
    consumptions: int
    rejections: int
    transfers_in: int
    transfers_out: int
    adjustments: int
    movements: int
    share: float | None  # of the movements of this level, %
    last_movement: datetime | None
    trend: list[int]  # movements per period


_RANKING_COLUMNS = {
    "facility": Col("concat_ws(' ', x.code, x.name)"),
    "type": Col("x.type", "exact"),
    **{k: Col(f"x.{k}", "number") for k in (*_HELD_KEYS, *_COUNT_KEYS, "movements", "share")},
    "last_movement": Col("x.last_movement", "date"),
}


@router.get("/insights/facilities", summary="One level of facilities with their holdings and movements")
async def facility_ranking(
    principal: Reader,
    session: Session,
    bucket: BucketQuery = "week",
    date_from: FromQuery = None,
    date_to: ToQuery = None,
    facility_id: FacilityQuery = None,
    parent_id: UUID | None = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[FacilityInsightRow]:
    span = periods(date_from, date_to, bucket)
    params: dict[str, Any] = {}
    scope = _scope(principal, params, facility_id)
    span.params(params)
    _dates(params)
    parent = await _facility(session, principal.tenant_id, parent_id) if parent_id is not None else None
    level = _level(params, parent)
    held_cols = ", ".join(f"coalesce(h.{k}, 0) AS {k}" for k in _HELD_KEYS)
    move_cols = ", ".join(f"coalesce(m.{k}, 0) AS {k}" for k in (*_COUNT_KEYS, "movements"))
    inner = (
        f"SELECT c.id AS facility_id, c.code, c.name, c.type, {held_cols}, {move_cols}, "  # noqa: S608
        "round(100.0 * m.movements / nullif(sum(m.movements) OVER (), 0), 2) AS share, a.last_movement, "
        "(SELECT count(*) FROM inventory.facilities k WHERE k.tenant_id = :t "
        "AND left(k.path, length(c.path) + 1) = c.path || '.' "
        "AND strpos(substr(k.path, length(c.path) + 2), '.') = 0) AS children "
        "FROM c "
        f"LEFT JOIN (SELECT c.id, {_HELD} {_holdings(scope, per_level=True)}GROUP BY c.id) h ON h.id = c.id "
        f"LEFT JOIN (SELECT c.id, {_COUNTS} {_entries(scope, per_level=True)}GROUP BY c.id) m ON m.id = c.id "
        "LEFT JOIN (SELECT c.id, max(e.occurred_at) AS last_movement "
        f"{_entries(scope, per_level=True, in_range=False)}GROUP BY c.id) a ON a.id = c.id "
        f"WHERE ({scope_sql(principal, 'c.path', params)}) OR h.items > 0 OR m.movements > 0"
    )
    where = ["TRUE", *filters_sql(_RANKING_COLUMNS, filters, params)]
    body = f"{level}SELECT x.* FROM ({inner}) x WHERE {' AND '.join(where)}"  # noqa: S608
    total = (await session.execute(text(f"SELECT count(*) FROM ({body}) n"), params)).scalar_one()  # noqa: S608
    order = order_sql(_RANKING_COLUMNS, sort, "x.movements DESC, x.items DESC, x.code")
    found = await session.execute(
        text(f"{body} ORDER BY {order} LIMIT :_l OFFSET :_o"), {**params, "_l": limit, "_o": offset}
    )
    page = [dict(r) for r in found.mappings()]
    trends: dict[Any, dict[date, int]] = {r["facility_id"]: {} for r in page}
    if page:
        params["_ids"] = list(trends)
        per = await session.execute(
            text(
                f"{level}SELECT c.id, {period_sql('e.occurred_at')} AS period, "  # noqa: S608
                f"count(DISTINCT e.transaction_id) AS movements {_entries(scope, per_level=True)}"
                f"AND {_MOVES} AND c.id = ANY(CAST(:_ids AS uuid[])) GROUP BY 1, 2"
            ),
            params,
        )
        for r in per.mappings():
            trends[r["id"]][r["period"]] = int(r["movements"])
    items = [
        FacilityInsightRow.model_validate(
            {
                **r,
                "share": float(r["share"]) if r["share"] is not None else None,
                "trend": span.series(trends[r["facility_id"]], 0),
            }
        )
        for r in page
    ]
    return Page[FacilityInsightRow](items=items, total=int(total), limit=limit, offset=offset)
