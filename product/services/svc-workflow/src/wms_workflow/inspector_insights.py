"""QC inspector insights: who decides on stock waiting for QC, how much they reject and how long stock waits.

Counts every decision recorded in the range (by its time), for every kind of inspection; a decision on a
line that already had one is a correction. The wait is from the inspection opening to the line's first
decision. The backlog (open inspections, items still to decide) is as of now, whatever the range. Names come
from ``workflow.people``; an inspector who has not decided anything since names were kept shows by id.
Supervisors and administrators only: it compares people.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.periods import BucketQuery, FromQuery, Periods, ToQuery, period_sql, periods

from .common import Approver, FacilityQuery, LimitQuery, OffsetQuery, Page, facilities_sql, scope_sql

router = APIRouter(tags=["insights"])


def _num(value: Any) -> float | None:
    return float(value) if value is not None else None


def _scope(principal: Principal, params: dict[str, Any], facility_id: list[UUID] | None) -> str:
    params["t"] = principal.tenant_id
    where = [scope_sql(principal, "f.path", params)]
    if facility_id:
        where.append(facilities_sql("f.path", params, facility_id))
    return " AND ".join(where)


def _decisions(scope: str, span: Periods, params: dict[str, Any], user_id: str | None) -> str:
    """``d``: the decisions counted, with their period, whether each corrects an earlier one and the wait."""
    span.params(params)
    one = ""
    if user_id is not None:
        one = "AND dd.decided_by = :user "
        params["user"] = user_id
    return (
        "WITH d AS (SELECT dd.decided_by AS user_id, dd.inspection_id, dd.via, dd.failed_quantity, "  # noqa: S608
        f"dd.reason_code, dd.decided_at, {period_sql('dd.decided_at')} AS period, "
        "EXISTS (SELECT 1 FROM workflow.inspection_decisions e WHERE e.tenant_id = dd.tenant_id "
        "AND e.inspection_id = dd.inspection_id AND e.line_no = dd.line_no "
        "AND e.decided_at < dd.decided_at) AS correction, "
        "EXTRACT(EPOCH FROM dd.decided_at - i.created_at) / 3600 AS hours "
        "FROM workflow.inspection_decisions dd "
        "JOIN workflow.inspections i ON i.tenant_id = dd.tenant_id AND i.id = dd.inspection_id "
        "JOIN workflow.facilities f ON f.tenant_id = i.tenant_id AND f.id = i.facility_id "
        f"WHERE dd.tenant_id = :t AND dd.decided_at >= :_start AND dd.decided_at < :_end AND {scope} {one}) "
    )


_INSPECTIONS = (
    "FROM workflow.inspections i JOIN workflow.facilities f ON f.tenant_id = i.tenant_id "
    "AND f.id = i.facility_id WHERE i.tenant_id = :t "
)
_FIGURES = (
    "count(*) AS decisions, count(*) FILTER (WHERE d.failed_quantity > 0) AS rejects, "
    "round(100.0 * count(*) FILTER (WHERE d.failed_quantity > 0) / nullif(count(*), 0), 2) AS reject_rate, "
    "count(*) FILTER (WHERE d.correction) AS corrections, "
    "round(100.0 * count(*) FILTER (WHERE d.via = 'scan') / nullif(count(*), 0), 2) AS scanned, "
    "round(CAST(avg(d.hours) FILTER (WHERE NOT d.correction) AS numeric), 1) AS wait_hours, "
    "count(DISTINCT d.inspection_id) AS inspections"
)


# --- summary --------------------------------------------------------------------------------------------


class InspectorTotals(BaseModel):
    inspectors: int
    decisions: int  # item decisions, corrections included
    rejects: int  # decisions that failed some of the item
    reject_rate: float | None
    corrections: int
    scanned: float | None  # % of decisions made by scanning
    wait_hours: float | None  # average, inspection opened to first decision
    inspections: int  # inspections with a decision in the range
    completed: int  # inspections completed in the range
    open_now: int
    waiting_items: int  # undecided items in open inspections
    oldest_open_hours: float | None


class InspectorPeriod(BaseModel):
    period: date
    decisions: int
    rejects: int
    corrections: int
    wait_hours: float | None


class Count(BaseModel):
    key: str | None
    decisions: int


class Person(BaseModel):
    user_id: str
    name: str | None


class InspectorSummary(BaseModel):
    bucket: str
    first: date
    last: date
    totals: InspectorTotals
    trend: list[InspectorPeriod]
    channels: list[Count]  # decisions by how they were made: form, scan, bulk
    reasons: list[Count]  # rejecting decisions by reason, at most 10
    inspector: Person | None


@router.get("/insights/inspectors/summary", summary="QC decisions, rejections and waiting time over time")
async def inspector_summary(
    principal: Approver,
    session: Session,
    bucket: BucketQuery = "week",
    date_from: FromQuery = None,
    date_to: ToQuery = None,
    facility_id: FacilityQuery = None,
    user_id: str | None = None,
) -> InspectorSummary:
    span = periods(date_from, date_to, bucket)
    params: dict[str, Any] = {}
    scope = _scope(principal, params, facility_id)
    ctes = _decisions(scope, span, params, user_id)

    async def rows(select: str) -> list[dict[str, Any]]:
        return [dict(r) for r in (await session.execute(text(ctes + select), params)).mappings()]

    by_completer = "AND i.completed_by = :user " if user_id is not None else ""
    open_items = (
        "(SELECT count(*) FROM workflow.inspection_lines l WHERE l.tenant_id = i.tenant_id "
        "AND l.inspection_id = i.id AND l.passed_quantity IS NULL)"
    )
    [totals] = await rows(
        f"SELECT {_FIGURES}, count(DISTINCT d.user_id) AS inspectors, "  # noqa: S608
        f"(SELECT count(*) {_INSPECTIONS}AND {scope} AND i.status = 'completed' "
        f"AND i.completed_at >= :_start AND i.completed_at < :_end {by_completer}) AS completed "
        "FROM d"
    )
    [backlog] = (
        (
            await session.execute(
                text(
                    f"SELECT count(*) AS open_now, coalesce(sum({open_items}), 0) AS waiting_items, "  # noqa: S608
                    "round(CAST(max(EXTRACT(EPOCH FROM now() - i.created_at)) / 3600 AS numeric), 1) "
                    f"AS oldest_open_hours {_INSPECTIONS}AND {scope} AND i.status = 'open'"
                ),
                params,
            )
        )
        .mappings()
        .all()
    )
    per_period = {
        r["period"]: r
        for r in await rows(f"SELECT d.period, {_FIGURES} FROM d GROUP BY d.period")  # noqa: S608
    }
    trend = [
        InspectorPeriod(
            period=start,
            decisions=int(per_period.get(start, {}).get("decisions", 0)),
            rejects=int(per_period.get(start, {}).get("rejects", 0)),
            corrections=int(per_period.get(start, {}).get("corrections", 0)),
            wait_hours=_num(per_period.get(start, {}).get("wait_hours")),
        )
        for start in span.starts
    ]
    channels = await rows(
        "SELECT d.via AS key, count(*) AS decisions FROM d GROUP BY d.via ORDER BY 2 DESC, 1"
    )
    reasons = await rows(
        "SELECT d.reason_code AS key, count(*) AS decisions FROM d WHERE d.failed_quantity > 0 "
        "GROUP BY d.reason_code ORDER BY 2 DESC, 1 NULLS LAST LIMIT 10"
    )
    person = None
    if user_id is not None:
        name = (
            await session.execute(
                text("SELECT name FROM workflow.people WHERE tenant_id = :t AND user_id = :user"), params
            )
        ).scalar_one_or_none()
        person = Person(user_id=user_id, name=name)
    return InspectorSummary(
        bucket=bucket,
        first=span.first,
        last=span.last,
        totals=InspectorTotals.model_validate(
            {
                **totals,
                **dict(backlog),
                "reject_rate": _num(totals["reject_rate"]),
                "scanned": _num(totals["scanned"]),
                "wait_hours": _num(totals["wait_hours"]),
                "oldest_open_hours": _num(backlog["oldest_open_hours"]),
            }
        ),
        trend=trend,
        channels=[Count.model_validate(r) for r in channels],
        reasons=[Count.model_validate(r) for r in reasons],
        inspector=person,
    )


# --- ranking: one row per inspector ---------------------------------------------------------------------


class InspectorInsightRow(BaseModel):
    user_id: str
    name: str | None
    decisions: int
    rejects: int
    reject_rate: float | None
    corrections: int
    scanned: float | None
    wait_hours: float | None
    inspections: int
    active_days: int
    last_decision: datetime
    trend: list[int]  # decisions per period


_RANKING = (
    f"SELECT g.*, p.name FROM (SELECT d.user_id, {_FIGURES}, "  # noqa: S608
    "count(DISTINCT CAST(d.decided_at AT TIME ZONE 'UTC' AS date)) AS active_days, "
    "max(d.decided_at) AS last_decision FROM d GROUP BY d.user_id) g "
    "LEFT JOIN workflow.people p ON p.tenant_id = :t AND p.user_id = g.user_id"
)
_RANKING_COLUMNS = {
    "inspector": Col("coalesce(x.name, x.user_id)"),
    "decisions": Col("x.decisions", "number"),
    "rejects": Col("x.rejects", "number"),
    "reject_rate": Col("x.reject_rate", "number"),
    "corrections": Col("x.corrections", "number"),
    "scanned": Col("x.scanned", "number"),
    "wait_hours": Col("x.wait_hours", "number"),
    "inspections": Col("x.inspections", "number"),
    "active_days": Col("x.active_days", "number"),
    "last_decision": Col("x.last_decision", "date"),
}


@router.get("/insights/inspectors", summary="QC inspectors ranked by decisions")
async def inspector_ranking(
    principal: Approver,
    session: Session,
    bucket: BucketQuery = "week",
    date_from: FromQuery = None,
    date_to: ToQuery = None,
    facility_id: FacilityQuery = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[InspectorInsightRow]:
    span = periods(date_from, date_to, bucket)
    params: dict[str, Any] = {}
    ctes = _decisions(_scope(principal, params, facility_id), span, params, None)
    where = ["TRUE", *filters_sql(_RANKING_COLUMNS, filters, params)]
    body = f"{ctes}SELECT x.* FROM ({_RANKING}) x WHERE {' AND '.join(where)}"  # noqa: S608
    total = (await session.execute(text(f"SELECT count(*) FROM ({body}) n"), params)).scalar_one()  # noqa: S608
    order = order_sql(_RANKING_COLUMNS, sort, "x.decisions DESC, x.user_id")
    found = await session.execute(
        text(f"{body} ORDER BY {order} LIMIT :_l OFFSET :_o"), {**params, "_l": limit, "_o": offset}
    )
    rows = [dict(r) for r in found.mappings()]
    trends: dict[str, dict[date, int]] = {r["user_id"]: {} for r in rows}
    if rows:
        per = await session.execute(
            text(
                f"{ctes}SELECT user_id, period, count(*) AS decisions FROM d "  # noqa: S608
                "WHERE user_id = ANY(CAST(:_ids AS text[])) GROUP BY 1, 2"
            ),
            {**params, "_ids": list(trends)},
        )
        for r in per.mappings():
            trends[r["user_id"]][r["period"]] = int(r["decisions"])
    items = [
        InspectorInsightRow.model_validate(
            {
                **r,
                "reject_rate": _num(r["reject_rate"]),
                "scanned": _num(r["scanned"]),
                "wait_hours": _num(r["wait_hours"]),
                "trend": span.series(trends[r["user_id"]], 0),
            }
        )
        for r in rows
    ]
    return Page[InspectorInsightRow](items=items, total=int(total), limit=limit, offset=offset)
