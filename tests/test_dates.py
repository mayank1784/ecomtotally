"""parse_date must handle the varying marketplace date formats (they differ by
month / export). Indian dates are day-first."""

from datetime import date

import pytest

from core.parsers.common import parse_date


@pytest.mark.parametrize("value,expected", [
    ("2026-06-01 00:33:50", date(2026, 6, 1)),   # Amazon June (YYYY, with time)
    ("01/04/26 9:29", date(2026, 4, 1)),         # Amazon April (DD/MM/YY, single-digit hour)
    ("02/04/26 9:06", date(2026, 4, 2)),         # the value that crashed processing
    ("31/12/26 23:59", date(2026, 12, 31)),      # day-first, not month-first
    ("2026-04-04", date(2026, 4, 4)),            # Meesho (date only)
    ("2026-04-07 00:00:00.0", date(2026, 4, 7)), # Flipkart (trailing .0)
    ("15-08-2026", date(2026, 8, 15)),           # day-first, 4-digit
])
def test_parse_date_formats(value, expected):
    assert parse_date(value) == expected


@pytest.mark.parametrize("blank", ["", "  ", "nan", "NaT", None])
def test_parse_date_blanks(blank):
    assert parse_date(blank) is None


def test_unparseable_raises():
    with pytest.raises(ValueError):
        parse_date("not-a-date")
