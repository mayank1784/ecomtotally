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

from core.geo import STATE_CODE_TO_NAME, canonical_state, home_state_from_gstin
from core.model import to_decimal
from core.parsers.common import gstin_matches

AggMap = dict[tuple[str, Decimal], Decimal]


def _add(out: AggMap, state: str, rate: Decimal, val: Decimal) -> None:
    if state and val != 0:
        out[(state, rate)] = out.get((state, rate), Decimal("0")) + val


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


# ---- raw marketplace GSTR-1 reports (auto-build the reference, B2C only) ------

def _read_headered(path: str, sheet: str, anchor: str) -> pd.DataFrame:
    """Read a GSTR sheet whose real header sits below title/summary rows: find the
    row containing ``anchor`` and use it as the header."""
    probe = pd.read_excel(path, sheet_name=sheet, header=None, nrows=12)
    hdr = 0
    for i, row in probe.iterrows():
        if any(str(c).strip() == anchor for c in row.tolist()):
            hdr = i
            break
    return pd.read_excel(path, sheet_name=sheet, header=hdr)


def parse_amazon_gstr1(path: str) -> AggMap:
    """Amazon GSTR-1 workbook -> {(state, rate): taxable}, B2C only (B2C Small +
    B2C Large). One workbook is one seller GSTIN, so no GSTIN filter needed."""
    out: AggMap = {}
    xl = pd.ExcelFile(path)
    for sheet in ("B2C Small", "B2C Large"):
        if sheet not in xl.sheet_names:
            continue
        df = _read_headered(path, sheet, "Place Of Supply")
        if "Place Of Supply" not in df.columns or "Taxable Value" not in df.columns:
            continue
        for _, row in df.iterrows():
            _add(out, _state_from_amazon(row["Place Of Supply"]),
                 _rate_pct(row["Rate"]), _clean_value(row["Taxable Value"]))
    return out


def parse_flipkart_gstr(path: str, gstin: Optional[str] = None) -> AggMap:
    """Flipkart GSTR report -> {(state, rate): taxable}, B2C only. Section 7(A)(2)
    is intra-state (state = the GSTIN's home state; rate = CGST%+SGST%); 7(B)(2)
    and 5B are inter-state (state = Delivered PoS; rate = IGST%). 'Aggregate
    Taxable Value' is already net of returns."""
    out: AggMap = {}
    xl = pd.ExcelFile(path)
    S7A = next((s for s in xl.sheet_names if "7(A)(2)" in s), None)
    S7B = next((s for s in xl.sheet_names if "7(B)(2)" in s), None)
    S5B = next((s for s in xl.sheet_names if s.strip().startswith("Section 5B")), None)

    def rows(sheet):
        df = xl.parse(sheet)
        for _, r in df.iterrows():
            if gstin and not gstin_matches(str(r.get("GSTIN", "")), gstin):
                continue
            yield r

    if S7A:                                    # intra-state: home state, CGST+SGST
        for r in rows(S7A):
            st = home_state_from_gstin(str(r["GSTIN"]))
            rate = _rate_pct(r["CGST %"]) + _rate_pct(r["SGST/UT %"])
            _add(out, st, rate, _clean_value(r["Aggregate Taxable Value Rs."]))
    if S7B:                                    # inter-state: PoS state, IGST
        for r in rows(S7B):
            _add(out, canonical_state(r["Delivered State (PoS)"]),
                 _rate_pct(r["IGST %"]), _clean_value(r["Aggregate Taxable Value Rs."]))
    if S5B:                                    # B2C Large (usually empty)
        df = xl.parse(S5B)
        tv = "Taxable Value Rs." if "Taxable Value Rs." in df.columns else None
        if tv:
            for _, r in df.iterrows():
                if gstin and not gstin_matches(str(r.get("GSTIN", "")), gstin):
                    continue
                _add(out, canonical_state(r.get("Delivered State (PoS)")),
                     _rate_pct(r.get("IGST %")), _clean_value(r.get(tv)))
    return out


def meesho_agg_from_lines(lines) -> AggMap:
    """Meesho's raw report IS the invoice file — aggregate the parsed Meesho lines
    by (state, rate), net of returns (taxable is already signed)."""
    out: AggMap = {}
    for ln in lines:
        if ln.channel != "meesho":
            continue
        _add(out, canonical_state(ln.place_of_supply), Decimal(ln.gst_rate), ln.taxable)
    return out


# ---- format detection: raw GSTR report vs hand-built (state,rate) CSV ---------

def is_gstr_report(channel: str, path: str) -> bool:
    """True if the file is a raw marketplace GSTR report (vs a manual aggregate
    CSV) — detected by sheet names."""
    if str(path).lower().endswith(".csv"):
        return False
    try:
        names = pd.ExcelFile(path).sheet_names
    except Exception:  # noqa: BLE001
        return False
    if channel == "amazon":
        return "B2C Small" in names
    if channel == "flipkart":
        return any("7(A)(2)" in s or "7(B)(2)" in s for s in names)
    if channel == "meesho":
        return False        # Meesho reference is auto-built from the invoice lines
    return False


def build_reference(channel: str, path: str, gstin: Optional[str] = None) -> AggMap:
    """Parse an uploaded aggregate source into {(state, rate): taxable}, choosing
    the raw-GSTR parser or the manual-CSV parser automatically."""
    if is_gstr_report(channel, path):
        if channel == "amazon":
            return parse_amazon_gstr1(path)
        if channel == "flipkart":
            return parse_flipkart_gstr(path, gstin)
    return parse_aggregate(channel, path, gstin)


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
