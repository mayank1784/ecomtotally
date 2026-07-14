"""Post-build validation & reconciliation (§7.3 invariants + §8 panel)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from core.transform.voucher_builder import Voucher

TOL = Decimal("0.02")


@dataclass
class Issue:
    vch_number: str
    vch_type: str
    kind: str
    detail: str


def check_invariants(vouchers: Iterable[Voucher]) -> list[Issue]:
    """Per-voucher §7.3 checks. Returns a list of violations (empty = clean)."""
    issues: list[Issue] = []
    # Tally allows the same number across different voucher types (an order sold
    # and later returned shares its number on a Sales and a Return voucher);
    # duplicates are only illegal *within* one voucher type.
    seen: Counter = Counter()
    for v in vouchers:
        seen[(v.vch_type, v.vch_number)] += 1
        bal = v.taxable + v.cgst + v.sgst + v.igst + v.roundoff - v.invoice_total
        if abs(bal) > TOL:
            issues.append(Issue(v.vch_number, v.vch_type, "imbalance", f"off by {bal}"))
        if v.gst_mode == "local" and abs(v.igst) > TOL:
            issues.append(Issue(v.vch_number, v.vch_type, "local_with_igst", f"igst={v.igst}"))
        if v.gst_mode == "interstate" and (abs(v.cgst) > TOL or abs(v.sgst) > TOL):
            issues.append(Issue(v.vch_number, v.vch_type, "interstate_with_cgst_sgst",
                                f"cgst={v.cgst} sgst={v.sgst}"))
        # taxable but ~no tax: flag only when the *expected* tax is materially
        # non-zero (guards against tiny lines whose GST rounds to a paisa).
        expected_tax = sum((abs(l.taxable) * l.rate / 100 for l in v.inventory_lines + v.cashback_lines), Decimal("0"))
        if expected_tax > Decimal("0.50") and abs(v.cgst + v.sgst + v.igst) <= TOL:
            issues.append(Issue(v.vch_number, v.vch_type, "taxable_no_tax", "taxable but no GST"))
    for (vt, num), n in seen.items():
        if n > 1:
            issues.append(Issue(num, vt, "duplicate_number", f"{n} {vt} vouchers share this number"))
    return issues


def summarize(vouchers: list[Voucher]) -> dict:
    by_type = Counter(v.vch_type for v in vouchers)
    by_mode = Counter(v.gst_mode for v in vouchers)
    taxable = sum((v.taxable for v in vouchers), Decimal("0"))
    return {
        "count": len(vouchers),
        "by_type": dict(by_type),
        "by_mode": dict(by_mode),
        "taxable_total": taxable,
    }
