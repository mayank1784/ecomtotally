"""Canonical internal data model (§3 of the project doc).

Every source report is normalized into ``NormalizedLine`` before any Tally logic
runs. This decouples "report formats" from "accounting rules".

Money is carried as :class:`decimal.Decimal` so the pipeline can reconcile to the
paisa. Parsers are responsible for producing clean Decimals; downstream code
(voucher_builder) does the rounding/quantization.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

Channel = Literal["amazon", "meesho", "flipkart"]
Direction = Literal["sale", "return"]

# Cashback notes are financial adjustments (ledger-based), not goods movements.
# They carry a note-type instead of a plain direction.
NoteType = Literal["debit_note", "credit_note"]

TWO_PLACES = Decimal("0.01")


def to_decimal(value) -> Decimal:
    """Coerce a spreadsheet/CSV cell to Decimal, tolerating floats, blanks, NaN.

    Floats are routed through ``repr`` -> ``str`` first so we don't inherit binary
    float noise (e.g. 192.2190476190476) verbatim into the Decimal.
    """
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        # NaN / inf guard
        if value != value or value in (float("inf"), float("-inf")):
            return Decimal("0")
        return Decimal(repr(value))
    if isinstance(value, int):
        return Decimal(value)
    s = str(value).strip().replace(",", "")
    if s == "" or s.lower() in ("nan", "none", "null"):
        return Decimal("0")
    return Decimal(s)


def normalize_hsn(value) -> str:
    """HSN codes arrive as int, float ('392410.0'), or str. Return clean digits."""
    if value is None:
        return ""
    if isinstance(value, float):
        if value != value:  # NaN
            return ""
        value = int(value)
    s = str(value).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s


@dataclass(slots=True)
class NormalizedLine:
    """One row from a source report, pre-merge (§3.1).

    Multiple lines sharing ``source_voucher_no`` merge into one Tally voucher.
    """

    company_id: str                 # resolved from Seller GSTIN
    gstin: str                      # Seller GSTIN — the filter key
    channel: Channel
    direction: Direction            # flipkart sales: derived from sign(taxable)
    source_voucher_no: str          # groups lines into vouchers
    line_date: date
    place_of_supply: str            # delivery / ship-to state (normalized upper)

    hsn: str
    gst_rate: Decimal               # percent, e.g. Decimal("18")
    qty: Decimal
    taxable: Decimal                # signed for flipkart; positive for others

    # item identity (None for meesho — no SKU in source)
    sku_raw: Optional[str] = None
    item_description: Optional[str] = None
    asin: Optional[str] = None

    # reported tax: trusted for amazon & flipkart; None for meesho (recompute)
    reported_cgst: Optional[Decimal] = None
    reported_sgst: Optional[Decimal] = None
    reported_igst: Optional[Decimal] = None
    # Amazon: the per-head Cgst/Sgst columns are inflated by item promo, but
    # Total Tax Amount is reliable — split it by mode instead (verified vs golden).
    reported_tax_total: Optional[Decimal] = None
    reported_invoice: Optional[Decimal] = None

    tcs_deducted: Decimal = Decimal("0")  # carried for TCS reconciliation only

    # cashback notes only (ledger-based, not inventory)
    is_cashback: bool = False
    note_type: Optional[NoteType] = None   # AFTER inversion (§1.3)

    # references for the Tally bill allocation / credit-note linkage
    order_id: Optional[str] = None          # BILLALLOCATIONS NAME (order ref)
    orig_ref: Optional[str] = None          # original invoice no (returns/CNs)

    raw_row_ref: Optional[int] = None       # source row index, for audit/edit

    @property
    def reported_tax_total(self) -> Optional[Decimal]:
        parts = [self.reported_cgst, self.reported_sgst, self.reported_igst]
        if all(p is None for p in parts):
            return None
        return sum((p for p in parts if p is not None), Decimal("0"))
