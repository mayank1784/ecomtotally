"""Consolidated-CSV reconciliation for the aggregated-voucher branch.

The user supplies a month's consolidated report as a CSV whose rows are keyed by
(state, HSN) with a taxable value and quantity (and optionally tax). We roll our
own aggregated rows up to the same (state, HSN) grain — across all channels —
and diff, so any discrepancy between what we computed from the raw marketplace
files and the consolidated source is surfaced before XML is generated.

The column names in the consolidated file aren't fixed, so the loader matches
columns by fuzzy header (state / hsn / taxable-value / qty / tax). Adjust
``_COLUMN_HINTS`` once a real sample lands if a header isn't recognised.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from core.geo import canonical_state, state_code
from core.model import normalize_hsn, to_decimal
from core.transform.aggregate import AggRow

VALUE_TOL = Decimal("1.00")     # rupee tolerance on taxable value
QTY_TOL = Decimal("0.001")

# Header substrings (lower-cased, spaces/underscores stripped) -> logical column.
_COLUMN_HINTS: dict[str, tuple[str, ...]] = {
    "state": ("state", "placeofsupply", "pos"),
    "hsn": ("hsn", "hsncode", "hsnsac"),
    "value": ("taxablevalue", "taxable", "value", "netvalue", "amount", "assessablevalue"),
    "qty": ("qty", "quantity", "netqty", "units"),
    "tax": ("tax", "gst", "totaltax", "taxamount"),
}


def _canon_header(h: str) -> str:
    return "".join(str(h).lower().split()).replace("_", "").replace("-", "")


def _match_columns(headers: list[str]) -> dict[str, str]:
    """Map logical name -> actual header, best-effort by substring."""
    canon = {h: _canon_header(h) for h in headers}
    out: dict[str, str] = {}
    for logical, hints in _COLUMN_HINTS.items():
        for h, ch in canon.items():
            if any(hint in ch for hint in hints):
                out[logical] = h
                break
    return out


@dataclass(slots=True)
class ReconRow:
    state: str
    hsn: str
    ours_value: Decimal
    ref_value: Optional[Decimal]
    ours_qty: Decimal
    ref_qty: Optional[Decimal]

    @property
    def value_diff(self) -> Optional[Decimal]:
        return None if self.ref_value is None else (self.ours_value - self.ref_value)

    @property
    def qty_diff(self) -> Optional[Decimal]:
        return None if self.ref_qty is None else (self.ours_qty - self.ref_qty)

    @property
    def status(self) -> str:
        ours_empty = self.ours_value == 0 and self.ours_qty == 0
        ref_empty = (self.ref_value is None or self.ref_value == 0) and (
            self.ref_qty is None or self.ref_qty == 0)
        if ours_empty and ref_empty:
            return "ok"                    # fully netted on both sides — nothing to file
        if self.ref_value is None:
            return "missing_in_ref"        # we have it; consolidated CSV doesn't
        if ours_empty:
            return "missing_in_ours"       # CSV has it; we produced nothing
        vd = abs(self.value_diff or 0)
        qd = abs(self.ours_qty - (self.ref_qty or 0))
        if vd <= VALUE_TOL and qd <= QTY_TOL:
            return "ok"
        return "mismatch"


def rollup_state_hsn(rows: list[AggRow]) -> dict[tuple[str, str], tuple[Decimal, Decimal]]:
    """Our aggregated rows summed across channels -> {(state, hsn): (value, qty)}."""
    out: dict[tuple[str, str], list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0")])
    for r in rows:
        k = (canonical_state(r.state), normalize_hsn(r.hsn))
        out[k][0] += r.taxable
        out[k][1] += r.qty
    return {k: (v[0], v[1]) for k, v in out.items()}


def load_consolidated(path: str) -> dict[tuple[str, str], tuple[Decimal, Optional[Decimal]]]:
    """Parse the consolidated CSV -> {(state, hsn): (value, qty)}.

    Tolerant to header naming and to .csv/.xlsx. Raises ValueError only if the
    state/HSN/value columns can't be located at all."""
    import pandas as pd

    df = pd.read_excel(path) if str(path).lower().endswith((".xlsx", ".xls")) else pd.read_csv(path)
    cols = _match_columns(list(df.columns))
    missing = [k for k in ("state", "hsn", "value") if k not in cols]
    if missing:
        raise ValueError(
            f"Consolidated file missing recognizable column(s): {missing}. "
            f"Found headers: {list(df.columns)}"
        )
    out: dict[tuple[str, str], list] = defaultdict(lambda: [Decimal("0"), None])
    for _, row in df.iterrows():
        k = (canonical_state(row[cols["state"]]), normalize_hsn(row[cols["hsn"]]))
        out[k][0] += to_decimal(row[cols["value"]])
        if "qty" in cols:
            q = to_decimal(row[cols["qty"]])
            out[k][1] = (out[k][1] or Decimal("0")) + q
    return {k: (v[0], v[1]) for k, v in out.items()}


def reconcile(rows: list[AggRow], consolidated_path: str) -> list[ReconRow]:
    """Diff our aggregated (state, HSN) totals against the consolidated CSV.
    Returns every key present on either side, most-divergent first."""
    ours = rollup_state_hsn(rows)
    ref = load_consolidated(consolidated_path)
    keys = set(ours) | set(ref)
    result: list[ReconRow] = []
    for k in keys:
        ov, oq = ours.get(k, (Decimal("0"), Decimal("0")))
        rv, rq = ref.get(k, (None, None))
        row = ReconRow(state=k[0], hsn=k[1], ours_value=ov, ref_value=rv,
                       ours_qty=oq, ref_qty=rq)
        # drop keys that are zero on both sides (a fully-netted HSN listed as 0 in
        # the consolidated file) — they carry no filing signal.
        if ov == 0 and oq == 0 and (rv in (None, 0)) and (rq in (None, 0)):
            continue
        result.append(row)
    result.sort(key=lambda r: (r.status == "ok", state_code(r.state), r.hsn))
    return result
