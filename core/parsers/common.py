"""Shared parser utilities: date coercion + Seller-GSTIN filtering."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional


def parse_date(value) -> Optional[date]:
    """Coerce Excel/CSV date cells (datetime, date, or string) to a ``date``.

    Handles the formats seen across the three channels (they vary by month/export):
      - Amazon:   '2026-06-01 00:33:50' (YYYY) OR '01/04/26 9:29' (DD/MM/YY)
      - Meesho:   '2026-06-20'
      - Flipkart: real datetime objects, or 'YYYY-MM-DD'/'DD-MM-YYYY' strings
    Indian marketplace dates are day-first, so DD/MM is tried before MM/DD.
    Returns None for blanks/NaN.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    if s == "" or s.lower() in ("nan", "none", "null", "nat"):
        return None
    # take the date portion if a time is attached
    s = s.split(" ")[0].split("T")[0]
    for fmt in (
        "%Y-%m-%d", "%Y/%m/%d",
        "%d-%m-%Y", "%d/%m/%Y",          # day-first, 4-digit year
        "%d-%m-%y", "%d/%m/%y",          # day-first, 2-digit year (Amazon April)
        "%m/%d/%Y", "%m/%d/%y",          # month-first fallbacks
    ):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date value: {value!r}")


def clean_str(value) -> Optional[str]:
    """Trim a cell to a clean string, or None for blank/NaN."""
    if value is None:
        return None
    if isinstance(value, float) and value != value:  # NaN
        return None
    s = str(value).strip()
    if s == "" or s.lower() in ("nan", "none", "null"):
        return None
    return s


def gstin_matches(row_gstin, selected_gstin: Optional[str]) -> bool:
    """True if the row belongs to the selected GSTIN.

    ``selected_gstin`` None or "" means "accept all GSTINs" (blank-GSTIN company).
    """
    if not selected_gstin:
        return True
    rg = clean_str(row_gstin)
    return rg == selected_gstin
