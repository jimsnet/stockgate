from __future__ import annotations

from datetime import date

import pytest

from wms_common.errors import ProblemError
from wms_common.periods import MAX_PERIODS, periods


def test_periods_cover_the_range_and_start_where_postgres_truncates() -> None:
    weeks = periods(date(2026, 9, 30), date(2026, 10, 14), "week")
    assert weeks.starts == (date(2026, 9, 28), date(2026, 10, 5), date(2026, 10, 12))
    assert weeks.days == 15
    months = periods(date(2025, 12, 15), date(2026, 2, 1), "month")
    assert months.starts == (date(2025, 12, 1), date(2026, 1, 1), date(2026, 2, 1))
    days = periods(None, None, "day", today=date(2026, 10, 8))
    assert (days.first, days.last, len(days.starts)) == (date(2026, 7, 11), date(2026, 10, 8), 90)


def test_series_fill_gaps_and_running_levels_add_up() -> None:
    p = periods(date(2026, 10, 1), date(2026, 10, 3), "day")
    assert p.series({date(2026, 10, 2): 4}, 0) == [0, 4, 0]
    assert p.running(10, {date(2026, 10, 1): -3, date(2026, 10, 3): 5}) == [7, 7, 12]
    params: dict[str, object] = {}
    p.params(params)
    assert (params["_bucket"], str(params["_start"]), str(params["_end"])) == (
        "day",
        "2026-10-01 00:00:00+00:00",
        "2026-10-04 00:00:00+00:00",
    )


def test_ranges_are_checked() -> None:
    with pytest.raises(ProblemError) as backwards:
        periods(date(2026, 10, 2), date(2026, 10, 1), "day")
    assert backwards.value.code == "RANGE_INVALID"
    with pytest.raises(ProblemError) as long:
        periods(date(2020, 1, 1), date(2026, 1, 1), "day")
    assert (long.value.code, long.value.extras) == ("RANGE_TOO_LONG", {"max": MAX_PERIODS})
