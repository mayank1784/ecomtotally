"""GST split logic (§1.2, §6.3).

Place-of-Supply vs company home state decides intra- (CGST+SGST) vs inter-state
(IGST). Amazon & Flipkart carry reliable reported tax; Meesho tax is recomputed
from taxable × rate (its ``tax_amount`` is garbage, §2.1).
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from core.geo import canonical_state

GstMode = Literal["local", "interstate"]
Q = Decimal("0.01")


def q2(x: Decimal) -> Decimal:
    """Quantize to paisa, round-half-up, sign-preserving."""
    return Decimal(x).quantize(Q, rounding=ROUND_HALF_UP)


def gst_mode(place_of_supply: str, home_state: str) -> GstMode:
    """local when POS == company home state, else interstate."""
    if not home_state:
        # blank-GSTIN company: caller must pass a concrete home state per row.
        raise ValueError("home_state required to resolve GST mode")
    return "local" if canonical_state(place_of_supply) == canonical_state(home_state) else "interstate"


def split_reported(cgst: Decimal, sgst: Decimal, igst: Decimal, mode: GstMode) -> tuple[Decimal, Decimal, Decimal]:
    """Amazon/Flipkart: trust reported amounts, quantized. Mode only picks which
    ledgers a downstream voucher uses; the reported split already respects POS."""
    return q2(cgst), q2(sgst), q2(igst)


def split_total_tax(total: Decimal, mode: GstMode) -> tuple[Decimal, Decimal, Decimal]:
    """Split a reliable *total* GST amount by mode (Amazon). CGST/SGST split evenly
    with the odd paisa going to CGST so the two halves sum back to the total."""
    total = q2(total)
    if mode == "local":
        cgst = q2(total / 2)
        sgst = q2(total - cgst)
        return cgst, sgst, Decimal("0.00")
    return Decimal("0.00"), Decimal("0.00"), total


def compute_meesho_tax(taxable: Decimal, rate: Decimal, mode: GstMode) -> tuple[Decimal, Decimal, Decimal]:
    """Recompute Meesho tax from taxable × rate. Per-line rounding (§11 #6).

    ``taxable`` is signed (negative for returns); the sign flows into the tax.
    """
    if mode == "local":
        half = q2(taxable * rate / 2 / 100)
        return half, half, Decimal("0.00")
    igst = q2(taxable * rate / 100)
    return Decimal("0.00"), Decimal("0.00"), igst
