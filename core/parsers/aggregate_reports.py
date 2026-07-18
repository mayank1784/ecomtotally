"""Parsers for the three platform *aggregate* GST reports — the consolidated
per-(state, rate) taxable-value summaries used to reconcile our own aggregation.

Each marketplace ships a different template, all keyed by (state, GST-rate):

  * Flipkart : long  — GSTIN | Aggregate Taxable Value Rs. | IGST % |
               Delivered State (PoS) | Delivered State Code. Carries BOTH GSTINs,
               so rows are filtered to the company's own GSTIN.
  * Amazon   : long  — Place Of Supply ("21-Odisha") | Rate (fraction, 0.18) |
               Taxable Value. Single company per file (no GSTIN column).
  * Meesho   : wide  — State | <rate> | <rate> ... | Total, one taxable column
               per GST rate. Single company per file.

All three normalize to the same shape: ``{(canonical_state, Decimal_rate_pct):
Decimal_taxable}`` so the reconciler can treat them uniformly.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

import pandas as pd

from core.geo import STATE_CODE_TO_NAME, canonical_state
from core.model import to_decimal
from core.parsers.common import gstin_matches

AggMap = dict[tuple[str, Decimal], Decimal]


def _rate_pct(value) -> Decimal:
    """Normalize a rate cell to whole-percent Decimal: 0.18 -> 18, '18%' -> 18,
    18 -> 18. Fractions (<= 1) are read as proportions and scaled ×100."""
    s = str(value).strip().replace("%", "")
    if s == "" or s.lower() in ("nan", "none"):
        return Decimal("0")
    d = Decimal(s)
    return (d * 100) if d != 0 and abs(d) < 1 else d


def _clean_value(value) -> Decimal:
    """Taxable value, treating float noise like 3.55E-15 as a true zero."""
    d = to_decimal(value)
    return Decimal("0") if abs(d) < Decimal("0.005") else d


def _state_from_amazon(pos: str) -> str:
    """'21-Odisha' -> 'Odisha' (via the leading GST state code, most reliable)."""
    s = str(pos).strip()
    code = s.split("-", 1)[0].strip()
    if code in STATE_CODE_TO_NAME:
        return STATE_CODE_TO_NAME[code]
    # no numeric prefix — fall back to the name part
    name = s.split("-", 1)[1] if "-" in s else s
    return canonical_state(name)


def parse_amazon_aggregate(path: str) -> AggMap:
    df = pd.read_csv(path) if str(path).lower().endswith(".csv") else pd.read_excel(path)
    out: AggMap = {}
    for _, row in df.iterrows():
        state = _state_from_amazon(row["Place Of Supply"])
        rate = _rate_pct(row["Rate"])
        val = _clean_value(row["Taxable Value"])
        out[(state, rate)] = out.get((state, rate), Decimal("0")) + val
    return out


def parse_flipkart_aggregate(path: str, gstin: Optional[str] = None) -> AggMap:
    df = pd.read_csv(path) if str(path).lower().endswith(".csv") else pd.read_excel(path)
    out: AggMap = {}
    for _, row in df.iterrows():
        if gstin and not gstin_matches(str(row.get("GSTIN", "")), gstin):
            continue
        state = canonical_state(row["Delivered State (PoS)"])
        rate = _rate_pct(row["IGST %"])
        val = _clean_value(row["Aggregate Taxable Value Rs."])
        out[(state, rate)] = out.get((state, rate), Decimal("0")) + val
    return out


def parse_meesho_aggregate(path: str) -> AggMap:
    df = pd.read_csv(path) if str(path).lower().endswith(".csv") else pd.read_excel(path)
    # every column that isn't State / Total is a GST-rate taxable column.
    rate_cols = [c for c in df.columns
                 if str(c).strip().lower() not in ("state", "total")]
    out: AggMap = {}
    for _, row in df.iterrows():
        state = canonical_state(row["State"])
        for c in rate_cols:
            rate = _rate_pct(c)
            val = _clean_value(row[c])
            if val != 0:
                out[(state, rate)] = out.get((state, rate), Decimal("0")) + val
    return out


# channel -> parser. Flipkart's takes an optional GSTIN filter (bound at call).
PARSERS = {
    "amazon": parse_amazon_aggregate,
    "meesho": parse_meesho_aggregate,
    "flipkart": parse_flipkart_aggregate,
}


def parse_aggregate(channel: str, path: str, gstin: Optional[str] = None) -> AggMap:
    if channel == "flipkart":
        return parse_flipkart_aggregate(path, gstin)
    return PARSERS[channel](path)
