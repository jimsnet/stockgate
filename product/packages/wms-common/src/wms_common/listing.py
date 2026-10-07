"""Column sorting and filtering for the services' list endpoints (tables in the web app).

``sort`` names a column, ``-column`` for descending. ``filter`` is repeated, one ``column:value`` each:

* text columns match part of the text, ignoring case;
* ``exact`` columns match the whole value (statuses, kinds);
* number columns take ``12``, ``>12``, ``>=12``, ``<12``, ``<=12`` or ``=12``;
* date columns take a day (``2026-10-07``) or a range (``2026-10-01..2026-10-07``, either end may be empty).

Each endpoint lists its columns with the SQL they stand for; anything else is refused, so request input never
becomes SQL.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import Query

from .errors import ProblemError

Kind = Literal["text", "exact", "number", "date"]

MAX_FILTERS = 12
MAX_VALUE = 100

_NUMBER = re.compile(r"^(<=|>=|<|>|=)?\s*(-?\d{1,12}(?:\.\d{1,6})?)$")
_DATES = re.compile(r"^(\d{4}-\d{2}-\d{2})?(?:\.\.(\d{4}-\d{2}-\d{2})?)?$")

SortQuery = Annotated[
    str | None,
    Query(
        max_length=40,
        pattern=r"^-?[a-z][a-z_]{0,29}$",
        description="Column to sort by; -column for descending",
    ),
]
FilterQuery = Annotated[
    list[str] | None,
    Query(alias="filter", max_length=MAX_FILTERS, description="column:value, repeat for more columns"),
]


@dataclass(frozen=True)
class Col:
    """A table column: the SQL expression it shows (fixed by our code) and how it is filtered."""

    sql: str
    kind: Kind = "text"
    sortable: bool = True


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _invalid(what: str, column: str, detail: str) -> ProblemError:
    return ProblemError(
        detail, status=422, code=f"{what}_INVALID", title="Validation failed", extras={"column": column}
    )


def _day(text: str | None, column: str) -> date | None:
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _invalid("FILTER", column, f"{text} is not a date") from None


def filters_sql(
    columns: Mapping[str, Col], filters: list[str] | None, params: dict[str, Any], prefix: str = "_f"
) -> list[str]:
    """SQL conditions (ANDed with the endpoint's own) for ``column:value`` filters; values in ``params``."""
    where: list[str] = []
    for n, raw in enumerate(filters or []):
        key, sep, value = raw.partition(":")
        value = value.strip()
        col = columns.get(key)
        if not sep or col is None:
            raise _invalid("FILTER", key, f"Cannot filter on {key!r}")
        if not value:
            continue
        if len(value) > MAX_VALUE:
            raise _invalid("FILTER", key, f"A filter is at most {MAX_VALUE} characters")
        name = f"{prefix}{n}"
        if col.kind == "text":
            where.append(f"CAST({col.sql} AS text) ILIKE :{name} ESCAPE '\\'")
            params[name] = _like(value)
        elif col.kind == "exact":
            where.append(f"CAST({col.sql} AS text) = :{name}")
            params[name] = value
        elif col.kind == "number":
            match = _NUMBER.match(value)
            if match is None:
                raise _invalid("FILTER", key, f"{value} is not a number or comparison")
            where.append(f"{col.sql} {match.group(1) or '='} :{name}")
            params[name] = Decimal(match.group(2))
        else:
            match = _DATES.match(value)
            if match is None or (match.group(1) is None and match.group(2) is None):
                raise _invalid("FILTER", key, f"{value} is not a date or date range")
            start = _day(match.group(1), key)
            end = start if ".." not in value else _day(match.group(2), key)
            if start is not None:
                where.append(f"CAST({col.sql} AS date) >= :{name}a")
                params[f"{name}a"] = start
            if end is not None:
                where.append(f"CAST({col.sql} AS date) <= :{name}b")
                params[f"{name}b"] = end
    return where


def order_sql(columns: Mapping[str, Col], sort: str | None, default: str) -> str:
    """ORDER BY body: the chosen column first (empty values last), then ``default`` to keep paging stable."""
    if not sort:
        return default
    descending = sort.startswith("-")
    key = sort.removeprefix("-")
    col = columns.get(key)
    if col is None or not col.sortable:
        raise _invalid("SORT", key, f"Cannot sort by {key!r}")
    return f"{col.sql} {'DESC' if descending else 'ASC'} NULLS LAST, {default}"
