"""Date ranges split into periods (day, week, month) for the services' trend endpoints.

``from`` and ``to`` are inclusive days; ``to`` defaults to today and ``from`` to ``DEFAULT_DAYS`` before it.
Weeks start on Monday, as Postgres' ``date_trunc('week', ...)`` does, so SQL can group by
``period_sql(column)`` and the rows land on ``Periods.starts``. Days are UTC days.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal, TypeVar

from fastapi import Query

from .errors import ProblemError

Bucket = Literal["day", "week", "month"]

DEFAULT_DAYS = 90
MAX_PERIODS = 400

BucketQuery = Annotated[Bucket, Query(description="Length of each period in the trend")]
FromQuery = Annotated[date | None, Query(alias="from", description="First day (inclusive)")]
ToQuery = Annotated[date | None, Query(alias="to", description="Last day (inclusive); today by default")]

V = TypeVar("V")


def _start_of(day: date, bucket: Bucket) -> date:
    if bucket == "week":
        return day - timedelta(days=day.weekday())
    if bucket == "month":
        return day.replace(day=1)
    return day


def _after(start: date, bucket: Bucket) -> date:
    if bucket == "week":
        return start + timedelta(days=7)
    if bucket == "month":
        return (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start + timedelta(days=1)


@dataclass(frozen=True)
class Periods:
    bucket: Bucket
    first: date
    last: date
    starts: tuple[date, ...]

    @property
    def days(self) -> int:
        return (self.last - self.first).days + 1

    def params(self, params: dict[str, Any]) -> None:
        """Bind ``:_bucket``, ``:_start`` and ``:_end`` (exclusive) for ``period_sql`` and range filters."""
        params["_bucket"] = self.bucket
        params["_start"] = datetime.combine(self.first, datetime.min.time(), UTC)
        params["_end"] = datetime.combine(self.last + timedelta(days=1), datetime.min.time(), UTC)

    def series(self, values: Mapping[date, V], empty: V) -> list[V]:
        """One value per period, ``empty`` where there is none."""
        return [values.get(start, empty) for start in self.starts]

    def running(self, opening: Any, changes: Mapping[date, Any]) -> list[Any]:
        """Level at the end of each period: ``opening`` plus the changes so far."""
        level, out = opening, []
        for start in self.starts:
            level = level + changes.get(start, 0)
            out.append(level)
        return out


def period_sql(column: str) -> str:
    """SQL: the first day of the period ``column`` (a timestamptz) falls in. Needs ``Periods.params``."""
    return f"CAST(date_trunc(:_bucket, {column} AT TIME ZONE 'UTC') AS date)"


def periods(
    date_from: date | None, date_to: date | None, bucket: Bucket, today: date | None = None
) -> Periods:
    last = date_to or today or datetime.now(UTC).date()
    first = date_from or last - timedelta(days=DEFAULT_DAYS - 1)
    if first > last:
        raise ProblemError(
            "The first day is after the last", status=422, code="RANGE_INVALID", title="Validation failed"
        )
    starts: list[date] = []
    start = _start_of(first, bucket)
    while start <= last:
        starts.append(start)
        if len(starts) > MAX_PERIODS:
            raise ProblemError(
                f"At most {MAX_PERIODS} periods; choose a longer period or a shorter range",
                status=422,
                code="RANGE_TOO_LONG",
                title="Validation failed",
                extras={"max": MAX_PERIODS},
            )
        start = _after(start, bucket)
    return Periods(bucket, first, last, tuple(starts))
