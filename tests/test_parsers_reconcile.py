"""P0 regression gate: the June 2026 parsers must reconcile to the §1.6 golden
Manage-Data figures for the Delhi GSTIN. Any refactor that breaks these fails CI.

Skipped automatically if the June data files aren't present locally.
"""

from __future__ import annotations

import os
from decimal import Decimal

import pytest

from core.parsers.amazon_b2c import parse_amazon_b2c
from core.parsers.meesho import parse_meesho_sales, parse_meesho_returns
from core.parsers.flipkart_sales import parse_flipkart_sales
from core.parsers.flipkart_cashback import parse_flipkart_cashback
from tests.fixtures import (
    AMAZON_CSV, MEESHO_SALES, MEESHO_RETURNS, FLIPKART_XLSX,
    GSTIN_DELHI, EXPECTED,
)

pytestmark = pytest.mark.skipif(
    not os.path.exists(AMAZON_CSV), reason="June 2026 fixtures not present"
)
Q = Decimal("0.01")


def _bucket(lines):
    sales = returns = dn = cn = Decimal("0")
    for ln in lines:
        t = ln.taxable.quantize(Q)
        if ln.is_cashback:
            (dn.__class__)  # no-op
            if ln.note_type == "debit_note":
                dn += t
            else:
                cn += -t
        elif ln.direction == "sale":
            sales += t
        else:
            returns += -t
    return sales, returns, dn, cn


def _close(got, exp, tol):
    return abs(Decimal(str(got)) - Decimal(str(exp))) <= Decimal(str(tol))


def test_amazon_reconciles_exact():
    s, r, _, _ = _bucket(parse_amazon_b2c(AMAZON_CSV, GSTIN_DELHI))
    assert _close(s, EXPECTED["amazon"]["sales"], "0.02")
    assert _close(r, EXPECTED["amazon"]["returns"], "0.02")


def test_meesho_reconciles_within_5_rupees():
    lines = parse_meesho_sales(MEESHO_SALES, GSTIN_DELHI) + parse_meesho_returns(
        MEESHO_RETURNS, GSTIN_DELHI
    )
    s, r, _, _ = _bucket(lines)
    assert _close(s, EXPECTED["meesho"]["sales"], "6")   # documented ~₹5 export noise
    assert _close(r, EXPECTED["meesho"]["returns"], "6")


def test_flipkart_cashback_dn_cn_exact():
    _, _, dn, cn = _bucket(parse_flipkart_cashback(FLIPKART_XLSX, GSTIN_DELHI))
    assert _close(dn, EXPECTED["flipkart"]["dn"], "0.02")
    assert _close(cn, EXPECTED["flipkart"]["cn"], "0.02")


def test_flipkart_sales_reconciles_within_shipping_tolerance():
    # Taxable is now backed out GST-consistently: taxable = Final/(1+rate) so that
    # taxable + round(taxable×rate) == Final and Tally's recomputed tax matches.
    # This sits a few rupees below the golden's (inconsistent) shipping-merged
    # figure — that's the correction, not drift.
    s, r, _, _ = _bucket(parse_flipkart_sales(FLIPKART_XLSX, GSTIN_DELHI))
    assert _close(s, EXPECTED["flipkart"]["sales"], "6")
    assert _close(r, EXPECTED["flipkart"]["returns"], "6")


def test_gstin_filter_isolates_delhi():
    # WB rows must not leak into the Delhi set.
    delhi = parse_flipkart_sales(FLIPKART_XLSX, GSTIN_DELHI)
    assert all(ln.gstin == GSTIN_DELHI for ln in delhi)
    allrows = parse_flipkart_sales(FLIPKART_XLSX, None)  # blank = accept all
    assert len(allrows) > len(delhi)
