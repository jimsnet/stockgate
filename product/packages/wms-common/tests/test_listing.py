"""Column filters and sorting: only declared columns, values bound as parameters."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from wms_common.errors import ProblemError
from wms_common.listing import Col, filters_sql, order_sql

COLUMNS = {
    "number": Col("r.number"),
    "status": Col("r.status", "exact"),
    "qty": Col("r.quantity", "number"),
    "created": Col("r.created_at", "date"),
    "notes": Col("r.notes", sortable=False),
}


def test_each_kind_becomes_a_bound_condition() -> None:
    params: dict[str, Any] = {}
    where = filters_sql(
        COLUMNS,
        ["number:rc_0%", "status:posted", "qty:>= 12.5", "created:2026-10-01..2026-10-07", "notes:  "],
        params,
    )
    assert where == [
        "CAST(r.number AS text) ILIKE :_f0 ESCAPE '\\'",
        "CAST(r.status AS text) = :_f1",
        "r.quantity >= :_f2",
        "CAST(r.created_at AS date) >= :_f3a",
        "CAST(r.created_at AS date) <= :_f3b",
    ]
    assert params == {
        "_f0": "%rc\\_0\\%%",
        "_f1": "posted",
        "_f2": Decimal("12.5"),
        "_f3a": date(2026, 10, 1),
        "_f3b": date(2026, 10, 7),
    }


def test_a_day_and_open_ranges() -> None:
    params: dict[str, Any] = {}
    assert filters_sql(COLUMNS, ["created:2026-10-07"], params) == [
        "CAST(r.created_at AS date) >= :_f0a",
        "CAST(r.created_at AS date) <= :_f0b",
    ]
    assert filters_sql(COLUMNS, ["created:..2026-10-07"], {}, prefix="_g") == [
        "CAST(r.created_at AS date) <= :_g0b"
    ]
    assert filters_sql(COLUMNS, ["qty:7"], params := {}) == ["r.quantity = :_f0"]
    assert params == {"_f0": Decimal(7)}


@pytest.mark.parametrize(
    "bad",
    [
        "secret:x",
        "number",
        "qty:lots",
        "qty:>=; DROP TABLE x",
        "created:yesterday",
        "created:2026-13-01",
        "created:..",
    ],
)
def test_unknown_columns_and_bad_values_are_refused(bad: str) -> None:
    with pytest.raises(ProblemError) as caught:
        filters_sql(COLUMNS, [bad], {})
    assert (caught.value.status, caught.value.code) == (422, "FILTER_INVALID")


def test_sorting_keeps_the_default_order_as_tie_break() -> None:
    assert order_sql(COLUMNS, None, "r.created_at DESC") == "r.created_at DESC"
    assert order_sql(COLUMNS, "-qty", "r.id") == "r.quantity DESC NULLS LAST, r.id"
    assert order_sql(COLUMNS, "number", "r.id") == "r.number ASC NULLS LAST, r.id"
    for bad in ("notes", "secret"):
        with pytest.raises(ProblemError) as caught:
            order_sql(COLUMNS, bad, "r.id")
        assert caught.value.code == "SORT_INVALID"
